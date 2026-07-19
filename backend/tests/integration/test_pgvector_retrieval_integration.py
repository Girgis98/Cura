"""Opt-in Testcontainers coverage for PostgreSQL full-text and vector primitives.

Run locally or in CI with ``CURA_RUN_TESTCONTAINERS=1``.  The default unit test
suite deliberately skips it so a developer does not need Docker merely to run
pure-module checks.
"""

from __future__ import annotations

import asyncio
import os
import shutil
from collections.abc import Generator
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from app.conversations.service import ConversationAccessError, get_patient_conversation
from app.core.security import create_access_token
from app.db.base import Base
from app.db.session import get_db
from app.handoff.service import (
    HandoffConflictError,
    claim_conversation,
    create_agent_message,
    request_handoff,
    return_to_ai,
)
from app.ingestion.service import create_pending_review_document, queue_reindex
from app.ingestion.storage import DocumentStorage, ValidatedUpload
from app.ingestion.types import DocumentFormat
from app.knowledge_bases.service import (
    accessible_spaces,
    approve_request,
    begin_review,
    create_request,
    finalize_request_processing,
    grant_membership,
    purge_expired_pending_review_documents,
    reject_request,
    remove_request_document,
    retry_request_processing,
    revoke_membership,
    submit_request,
)
from app.main import app
from app.models.domain import (
    ChunkEmbedding,
    Conversation,
    Document,
    DocumentChunk,
    EmbeddingIndex,
    HandoffEvent,
    IngestionJob,
    KnowledgeBase,
    KnowledgeBaseMembership,
    Message,
)
from app.models.enums import (
    ConversationState,
    DocumentStatus,
    EmbeddingIndexStatus,
    IngestionJobStatus,
    KnowledgeBaseRequestState,
    KnowledgeBaseStatus,
    KnowledgeBaseVisibility,
    MessageVisibility,
    SenderType,
)
from app.models.user import User, UserRole
from app.rag.retrieval import dense_retrieve, hybrid_retrieve, lexical_retrieve
from app.rag.types import RetrievalScope
from app.rag.workflow import stream_conversation_response
from app.schemas.knowledge_bases import KnowledgeBaseRequestCreate
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker
from testcontainers.postgres import PostgresContainer

if os.environ.get("CURA_RUN_TESTCONTAINERS") != "1" or shutil.which("docker") is None:
    pytest.skip(
        "set CURA_RUN_TESTCONTAINERS=1 with Docker available to run pgvector integration coverage",
        allow_module_level=True,
    )


def test_pgvector_and_postgresql_fts_support_hybrid_retrieval_primitives() -> None:
    with PostgresContainer("pgvector/pgvector:pg16") as postgres:
        connection_url = postgres.get_connection_url().replace(
            "postgresql+psycopg2", "postgresql+psycopg"
        )
        engine = create_engine(connection_url)
        try:
            with engine.begin() as connection:
                connection.execute(text("CREATE EXTENSION IF NOT EXISTS vector"))
                connection.execute(
                    text(
                        """
                        CREATE TABLE evaluation_documents (
                            id integer PRIMARY KEY,
                            content text NOT NULL,
                            embedding vector(3) NOT NULL,
                            search_vector tsvector GENERATED ALWAYS AS
                                (to_tsvector('english', content)) STORED
                        )
                        """
                    )
                )
                connection.execute(
                    text(
                        "CREATE INDEX evaluation_documents_search_idx "
                        "ON evaluation_documents USING gin (search_vector)"
                    )
                )
                connection.execute(
                    text(
                        """
                        INSERT INTO evaluation_documents (id, content, embedding)
                        VALUES
                            (1, 'beta blocker education', '[1, 0, 0]'),
                            (2, 'privacy contact details', '[0, 1, 0]')
                        """
                    )
                )

                dense_id = connection.scalar(
                    text(
                        "SELECT id FROM evaluation_documents "
                        "ORDER BY embedding <=> CAST('[1, 0, 0]' AS vector) LIMIT 1"
                    )
                )
                lexical_ids = connection.scalars(
                    text(
                        """
                        SELECT id
                        FROM evaluation_documents
                        WHERE search_vector @@ websearch_to_tsquery('english', 'beta blocker')
                        ORDER BY ts_rank_cd(
                            search_vector,
                            websearch_to_tsquery('english', 'beta blocker')
                        ) DESC
                        """
                    )
                ).all()
        finally:
            engine.dispose()

    assert dense_id == 1
    assert lexical_ids == [1]


@pytest.fixture()
def handoff_session_factory() -> sessionmaker[Session]:
    """Create the real PostgreSQL schema needed by raw SQL handoff transitions."""

    with PostgresContainer("pgvector/pgvector:pg16") as postgres:
        connection_url = postgres.get_connection_url().replace(
            "postgresql+psycopg2", "postgresql+psycopg"
        )
        engine = create_engine(connection_url)
        with engine.begin() as connection:
            connection.execute(text("CREATE EXTENSION IF NOT EXISTS vector"))
        Base.metadata.create_all(engine)
        # ``search_vector`` is a PostgreSQL generated column created by the
        # Alembic migration.  The integration fixture deliberately uses ORM
        # metadata for speed, so add the migration-owned column explicitly.
        with engine.begin() as connection:
            connection.execute(
                text(
                    "ALTER TABLE document_chunks ADD COLUMN search_vector tsvector "
                    "GENERATED ALWAYS AS (to_tsvector('simple', content)) STORED"
                )
            )
        factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
        try:
            yield factory
        finally:
            Base.metadata.drop_all(engine)
            engine.dispose()


def _user(session: Session, *, email: str, role: UserRole) -> User:
    user = User(
        email=email,
        display_name=email.split("@", maxsplit=1)[0],
        password_hash="test-only-not-a-real-password",
        role=role,
    )
    session.add(user)
    session.flush()
    return user


def test_postgresql_rejects_duplicate_active_document_checksum(
    handoff_session_factory: sessionmaker[Session],
) -> None:
    with handoff_session_factory() as session:
        owner = _user(session, email="checksum-owner@example.test", role=UserRole.ADMIN)
        first = Document(
            title="First source",
            filename="source.txt",
            checksum="same-content-checksum",
            status=DocumentStatus.READY,
            mime_type="text/plain",
            storage_path="/tmp/source.txt",
            created_by=owner.id,
        )
        session.add(first)
        session.commit()

        session.add(
            Document(
                title="Duplicate source",
                filename="duplicate.txt",
                checksum="same-content-checksum",
                status=DocumentStatus.QUEUED,
                mime_type="text/plain",
                storage_path="/tmp/duplicate.txt",
                created_by=owner.id,
            )
        )
        with pytest.raises(IntegrityError):
            session.commit()
        session.rollback()
        assert (
            len(
                session.scalars(
                    select(Document).where(Document.checksum == "same-content-checksum")
                ).all()
            )
            == 1
        )


def _scoped_document(
    session: Session,
    *,
    owner: User,
    knowledge_base_id: str,
    title: str,
    collection: str,
    language: str,
    access_policy: str,
    version: int,
    embedding_index_id: str,
    vector: list[float],
) -> DocumentChunk:
    document = Document(
        title=title,
        filename=f"{title.casefold().replace(' ', '-')}.md",
        checksum=f"checksum-{title.casefold().replace(' ', '-')}",
        version=version,
        status=DocumentStatus.READY,
        mime_type="text/markdown",
        storage_path=f"/tmp/{title.casefold().replace(' ', '-')}.md",
        knowledge_base_id=knowledge_base_id,
        collection=collection,
        language=language,
        access_policy=access_policy,
        created_by=owner.id,
    )
    session.add(document)
    session.flush()
    chunk = DocumentChunk(
        document_id=document.id,
        content=f"Metoprolol evidence from {title}.",
        page_number=1,
        page_end=1,
        section_title="Medication",
        chunk_index=0,
        token_count=6,
        content_checksum=f"chunk-{title.casefold().replace(' ', '-')}",
        parser_name="test",
    )
    session.add(chunk)
    session.flush()
    session.add(
        ChunkEmbedding(
            chunk_id=chunk.id,
            embedding_index_id=embedding_index_id,
            embedding=vector,
        )
    )
    return chunk


def _published_space(session: Session, *, owner: User, name: str = "Test space") -> KnowledgeBase:
    space = KnowledgeBase(
        name=name,
        visibility=KnowledgeBaseVisibility.PRIVATE,
        status=KnowledgeBaseStatus.PUBLISHED,
        owner_id=owner.id,
        created_by=owner.id,
    )
    session.add(space)
    session.flush()
    return space


def test_accessible_spaces_uses_postgresql_safe_membership_filtering(
    handoff_session_factory: sessionmaker[Session],
) -> None:
    """JSON-backed spaces remain selectable without DISTINCT-on-JSON failures.

    PostgreSQL has no equality operator for ``json``.  This test also proves
    public spaces with multiple grants are returned exactly once, while a
    restricted space is visible only through an explicit grant.
    """

    with handoff_session_factory() as session:
        owner = _user(session, email="space-owner@example.test", role=UserRole.PATIENT)
        member = _user(session, email="space-member@example.test", role=UserRole.PATIENT)
        other_member = _user(
            session, email="space-other-member@example.test", role=UserRole.PATIENT
        )
        outsider = _user(session, email="space-outsider@example.test", role=UserRole.PATIENT)

        public_space = KnowledgeBase(
            name="Public education",
            visibility=KnowledgeBaseVisibility.PUBLIC,
            status=KnowledgeBaseStatus.PUBLISHED,
            created_by=owner.id,
            access_rules_json={"audience": "all"},
        )
        restricted_space = KnowledgeBase(
            name="Restricted education",
            visibility=KnowledgeBaseVisibility.RESTRICTED,
            status=KnowledgeBaseStatus.PUBLISHED,
            created_by=owner.id,
            access_rules_json={"audience": "members"},
        )
        _published_space(session, owner=member, name="Owned education")
        hidden_space = KnowledgeBase(
            name="Hidden education",
            visibility=KnowledgeBaseVisibility.RESTRICTED,
            status=KnowledgeBaseStatus.PUBLISHED,
            created_by=owner.id,
        )
        session.add_all([public_space, restricted_space, hidden_space])
        session.flush()
        session.add_all(
            [
                KnowledgeBaseMembership(
                    knowledge_base_id=public_space.id,
                    user_id=member.id,
                    created_by=owner.id,
                ),
                KnowledgeBaseMembership(
                    knowledge_base_id=public_space.id,
                    user_id=other_member.id,
                    created_by=owner.id,
                ),
                KnowledgeBaseMembership(
                    knowledge_base_id=restricted_space.id,
                    user_id=member.id,
                    created_by=owner.id,
                ),
            ]
        )
        session.commit()

        assert [space.name for space in accessible_spaces(session, user=member)] == [
            "Owned education",
            "Public education",
            "Restricted education",
        ]
        assert [space.name for space in accessible_spaces(session, user=outsider)] == [
            "Public education"
        ]


def test_staff_can_grant_and_revoke_restricted_space_membership(
    handoff_session_factory: sessionmaker[Session],
) -> None:
    with handoff_session_factory() as session:
        admin = _user(session, email="membership-admin@example.test", role=UserRole.ADMIN)
        patient = _user(session, email="membership-patient@example.test", role=UserRole.PATIENT)
        space = KnowledgeBase(
            name="Restricted membership space",
            visibility=KnowledgeBaseVisibility.RESTRICTED,
            status=KnowledgeBaseStatus.PUBLISHED,
            created_by=admin.id,
        )
        session.add(space)
        session.flush()

        membership = grant_membership(session, space=space, user_id=patient.id, actor=admin)
        assert [item.id for item in accessible_spaces(session, user=patient)] == [space.id]
        revoke_membership(session, space=space, membership=membership, actor=admin)
        assert accessible_spaces(session, user=patient) == []


def test_conversations_are_durable_per_patient_and_knowledge_base(
    handoff_session_factory: sessionmaker[Session],
) -> None:
    """A historic conversation cannot cross a patient or selected-space boundary."""

    with handoff_session_factory() as session:
        first_patient = _user(session, email="first-patient@example.test", role=UserRole.PATIENT)
        second_patient = _user(session, email="second-patient@example.test", role=UserRole.PATIENT)
        first_space = _published_space(session, owner=first_patient, name="First patient space")
        second_space = _published_space(session, owner=second_patient, name="Second patient space")
        first_conversation = Conversation(
            user_id=first_patient.id,
            knowledge_base_id=first_space.id,
        )
        second_conversation = Conversation(
            user_id=second_patient.id,
            knowledge_base_id=second_space.id,
        )
        follow_up_conversation = Conversation(
            user_id=first_patient.id,
            knowledge_base_id=first_space.id,
        )
        session.add_all([first_conversation, second_conversation, follow_up_conversation])
        session.flush()
        session.add(
            Message(
                conversation_id=first_conversation.id,
                sender_type=SenderType.PATIENT,
                sender_id=first_patient.id,
                visibility=MessageVisibility.PATIENT,
                content="First patient history remains in this conversation only.",
            )
        )
        session.commit()

        assert first_conversation.id != follow_up_conversation.id
        assert first_conversation.knowledge_base_id == follow_up_conversation.knowledge_base_id
        assert (
            get_patient_conversation(
                session,
                conversation_id=first_conversation.id,
                user_id=first_patient.id,
            ).knowledge_base_id
            == first_space.id
        )
        with pytest.raises(ConversationAccessError):
            get_patient_conversation(
                session,
                conversation_id=first_conversation.id,
                user_id=second_patient.id,
            )
        assert (
            get_patient_conversation(
                session,
                conversation_id=second_conversation.id,
                user_id=second_patient.id,
            ).knowledge_base_id
            == second_space.id
        )


def test_revoked_space_access_blocks_patient_history_but_retains_the_record(
    handoff_session_factory: sessionmaker[Session],
) -> None:
    """A durable transcript cannot become a bypass for a revoked membership."""

    with handoff_session_factory() as session:
        admin = _user(session, email="conversation-admin@example.test", role=UserRole.ADMIN)
        patient = _user(session, email="conversation-member@example.test", role=UserRole.PATIENT)
        space = KnowledgeBase(
            name="Revocable education",
            visibility=KnowledgeBaseVisibility.RESTRICTED,
            status=KnowledgeBaseStatus.PUBLISHED,
            created_by=admin.id,
        )
        session.add(space)
        session.flush()
        membership = grant_membership(session, space=space, user_id=patient.id, actor=admin)
        conversation = Conversation(user_id=patient.id, knowledge_base_id=space.id)
        session.add(conversation)
        session.flush()
        message = Message(
            conversation_id=conversation.id,
            sender_type=SenderType.ASSISTANT,
            content="This historic answer must not be exposed after revocation.",
        )
        session.add(message)
        session.commit()

        def override_get_db() -> Generator[Session, None, None]:
            database_session = handoff_session_factory()
            try:
                yield database_session
            finally:
                database_session.close()

        app.dependency_overrides[get_db] = override_get_db
        headers = {"Authorization": f"Bearer {create_access_token(user_id=patient.id)}"}
        try:
            with TestClient(app, raise_server_exceptions=False) as client:
                assert (
                    client.get(
                        f"/api/v1/conversations/{conversation.id}", headers=headers
                    ).status_code
                    == 200
                )
                readable = client.get(
                    f"/api/v1/conversations/{conversation.id}/messages", headers=headers
                )
                assert readable.status_code == 200
                assert readable.json()["items"][0]["content"] == message.content

                revoke_membership(session, space=space, membership=membership, actor=admin)
                session.commit()

                # A list can retain safe conversation metadata so the UI can explain
                # the loss of access, but every transcript-bearing or mutating route
                # rechecks the selected space.
                history = client.get("/api/v1/conversations", headers=headers)
                assert history.status_code == 200
                assert [item["id"] for item in history.json()["items"]] == [conversation.id]

                denied_responses = [
                    client.get(f"/api/v1/conversations/{conversation.id}", headers=headers),
                    client.get(
                        f"/api/v1/conversations/{conversation.id}/messages", headers=headers
                    ),
                    client.post(
                        f"/api/v1/conversations/{conversation.id}/messages",
                        headers=headers,
                        json={"content": "Can I still access the old space?"},
                    ),
                    client.post(
                        f"/api/v1/conversations/{conversation.id}/stop",
                        headers=headers,
                        json={"assistant_message_id": "not-streaming"},
                    ),
                    client.post(
                        f"/api/v1/conversations/{conversation.id}/handoff/request",
                        headers=headers,
                        json={},
                    ),
                ]
                assert all(response.status_code == 403 for response in denied_responses)
                assert all(message.content not in response.text for response in denied_responses)

                # The conversation/message rows remain for retention and become
                # readable again only if the administrator grants access again.
                assert session.get(Conversation, conversation.id) is not None
                assert session.get(Message, message.id) is not None
                grant_membership(session, space=space, user_id=patient.id, actor=admin)
                session.commit()
                restored = client.get(
                    f"/api/v1/conversations/{conversation.id}/messages", headers=headers
                )
                assert restored.status_code == 200
                assert restored.json()["items"][0]["content"] == message.content
        finally:
            app.dependency_overrides.pop(get_db, None)


def test_private_request_is_not_indexed_until_approved_and_ready(
    handoff_session_factory: sessionmaker[Session], tmp_path: Path
) -> None:
    """Exercise the review boundary with PostgreSQL-backed durable records."""

    with handoff_session_factory() as session:
        patient = _user(session, email="requester@example.test", role=UserRole.PATIENT)
        moderator = _user(session, email="reviewer@example.test", role=UserRole.MODERATOR)
        request = create_request(
            session,
            payload=KnowledgeBaseRequestCreate(
                name="Personal education", description="Synthetic education materials"
            ),
            requester=patient,
        )
        attachment = create_pending_review_document(
            session,
            upload=ValidatedUpload(
                filename="guide.txt",
                media_type="text/plain",
                document_format=DocumentFormat.TEXT,
                checksum="a" * 64,
                content=b"This is a synthetic education guide about safe medicine storage.",
            ),
            title="Guide",
            created_by=patient,
            knowledge_base_request_id=request.id,
            storage=DocumentStorage(tmp_path),
        )

        assert attachment.knowledge_base_id is None
        assert attachment.status is DocumentStatus.PENDING_REVIEW
        assert (
            session.scalar(select(IngestionJob).where(IngestionJob.document_id == attachment.id))
            is None
        )

        submit_request(session, request=request, requester=patient)
        begin_review(
            session,
            request=request,
            reviewer=moderator,
            storage=DocumentStorage(tmp_path),
        )
        assert request.validation_json["valid"] is True

        approve_request(
            session,
            request=request,
            reviewer=moderator,
            allow_review_agent_approval=False,
        )
        created_space = session.get(KnowledgeBase, request.knowledge_base_id)
        assert created_space is not None
        assert created_space.status is KnowledgeBaseStatus.PROCESSING
        assert attachment.knowledge_base_id == created_space.id
        assert attachment.status is DocumentStatus.QUEUED
        assert session.scalar(select(IngestionJob).where(IngestionJob.document_id == attachment.id))

        # Retrying approval uses the persisted processing result rather than
        # creating another space or a second ingestion job.
        assert (
            approve_request(
                session,
                request=request,
                reviewer=moderator,
                allow_review_agent_approval=False,
            )
            is request
        )

        attachment.status = DocumentStatus.READY
        finalize_request_processing(session, request_id=request.id)
        assert request.state.value == "ready"
        assert created_space.status is KnowledgeBaseStatus.PUBLISHED


def test_pending_request_files_can_be_replaced_and_failed_processing_can_retry(
    handoff_session_factory: sessionmaker[Session], tmp_path: Path
) -> None:
    """Exercise the editable attachment and recovery branches of the request state machine."""

    with handoff_session_factory() as session:
        patient = _user(session, email="retry-requester@example.test", role=UserRole.PATIENT)
        moderator = _user(session, email="retry-reviewer@example.test", role=UserRole.MODERATOR)
        storage = DocumentStorage(tmp_path)
        request = create_request(
            session,
            payload=KnowledgeBaseRequestCreate(name="Retryable personal education"),
            requester=patient,
        )
        first_attachment = create_pending_review_document(
            session,
            upload=ValidatedUpload(
                filename="replace-me.txt",
                media_type="text/plain",
                document_format=DocumentFormat.TEXT,
                checksum="c" * 64,
                content=b"Synthetic first attachment.",
            ),
            title="First attachment",
            created_by=patient,
            knowledge_base_request_id=request.id,
            storage=storage,
        )
        with pytest.raises(ValueError, match="cannot be indexed before approval"):
            queue_reindex(session, document=first_attachment, actor=moderator)
        first_path = tmp_path / first_attachment.storage_path
        remove_request_document(
            session,
            request=request,
            document=first_attachment,
            requester=patient,
            storage=storage,
        )
        assert first_attachment.status is DocumentStatus.DELETED
        assert not first_path.exists()

        replacement = create_pending_review_document(
            session,
            upload=ValidatedUpload(
                filename="replacement.txt",
                media_type="text/plain",
                document_format=DocumentFormat.TEXT,
                checksum="d" * 64,
                content=b"Synthetic replacement attachment for retry coverage.",
            ),
            title="Replacement attachment",
            created_by=patient,
            knowledge_base_request_id=request.id,
            storage=storage,
        )
        submit_request(session, request=request, requester=patient)
        begin_review(session, request=request, reviewer=moderator, storage=storage)
        approve_request(
            session,
            request=request,
            reviewer=moderator,
            allow_review_agent_approval=False,
        )
        space = session.get(KnowledgeBase, request.knowledge_base_id)
        assert space is not None
        replacement.status = DocumentStatus.FAILED
        finalize_request_processing(session, request_id=request.id)
        assert request.state is KnowledgeBaseRequestState.PROCESSING_FAILED
        assert space.status is KnowledgeBaseStatus.ARCHIVED

        retry_request_processing(session, request=request, actor=moderator)
        assert request.state is KnowledgeBaseRequestState.PROCESSING
        assert space.status is KnowledgeBaseStatus.PROCESSING
        assert replacement.status is DocumentStatus.QUEUED
        job = session.scalar(select(IngestionJob).where(IngestionJob.document_id == replacement.id))
        assert job is not None and job.status is IngestionJobStatus.QUEUED

        replacement.status = DocumentStatus.READY
        finalize_request_processing(session, request_id=request.id)
        assert request.state is KnowledgeBaseRequestState.READY
        assert space.status is KnowledgeBaseStatus.PUBLISHED


def test_rejected_pending_attachment_is_purged_only_after_retention(
    handoff_session_factory: sessionmaker[Session], tmp_path: Path
) -> None:
    with handoff_session_factory() as session:
        patient = _user(session, email="retention-requester@example.test", role=UserRole.PATIENT)
        moderator = _user(session, email="retention-reviewer@example.test", role=UserRole.MODERATOR)
        storage = DocumentStorage(tmp_path)
        request = create_request(
            session,
            payload=KnowledgeBaseRequestCreate(name="Retention verification"),
            requester=patient,
        )
        attachment = create_pending_review_document(
            session,
            upload=ValidatedUpload(
                filename="retention.txt",
                media_type="text/plain",
                document_format=DocumentFormat.TEXT,
                checksum="b" * 64,
                content=b"Synthetic attachment retained only for review testing.",
            ),
            title="Retention attachment",
            created_by=patient,
            knowledge_base_request_id=request.id,
            storage=storage,
        )
        stored_path = tmp_path / attachment.storage_path
        submit_request(session, request=request, requester=patient)
        begin_review(session, request=request, reviewer=moderator, storage=storage)
        reject_request(session, request=request, reviewer=moderator, reason="Synthetic rejection")
        request.updated_at = datetime.now(UTC) - timedelta(days=31)
        session.flush()

        assert (
            purge_expired_pending_review_documents(session, storage=storage, retention_days=30) == 1
        )
        assert attachment.status is DocumentStatus.DELETED
        assert not stored_path.exists()


def test_retrieval_scope_filters_dense_lexical_and_hybrid_candidates(
    handoff_session_factory: sessionmaker[Session],
) -> None:
    with handoff_session_factory() as session:
        admin = _user(session, email="retrieval-admin@example.test", role=UserRole.ADMIN)
        index = EmbeddingIndex(
            version=1,
            provider="test",
            model="test-embedding",
            dimensions=3,
            configuration_hash="a" * 64,
            status=EmbeddingIndexStatus.ACTIVE,
        )
        session.add(index)
        session.flush()
        space = _published_space(session, owner=admin)

        allowed = _scoped_document(
            session,
            owner=admin,
            knowledge_base_id=space.id,
            title="Patient English Version One",
            collection="patient-faq",
            language="en",
            access_policy="patient",
            version=1,
            embedding_index_id=index.id,
            vector=[1.0, 0.0, 0.0],
        )
        _scoped_document(
            session,
            owner=admin,
            knowledge_base_id=space.id,
            title="Staff Collection",
            collection="staff-clinical",
            language="en",
            access_policy="patient",
            version=1,
            embedding_index_id=index.id,
            vector=[0.999, 0.01, 0.0],
        )
        _scoped_document(
            session,
            owner=admin,
            knowledge_base_id=space.id,
            title="Arabic Document",
            collection="patient-faq",
            language="ar",
            access_policy="patient",
            version=1,
            embedding_index_id=index.id,
            vector=[0.998, 0.01, 0.0],
        )
        _scoped_document(
            session,
            owner=admin,
            knowledge_base_id=space.id,
            title="Clinical Policy",
            collection="patient-faq",
            language="en",
            access_policy="clinical-team",
            version=1,
            embedding_index_id=index.id,
            vector=[0.997, 0.01, 0.0],
        )
        _scoped_document(
            session,
            owner=admin,
            knowledge_base_id=space.id,
            title="Patient English Version Two",
            collection="patient-faq",
            language="en",
            access_policy="patient",
            version=2,
            embedding_index_id=index.id,
            vector=[0.996, 0.01, 0.0],
        )
        session.commit()

        scope = RetrievalScope(
            knowledge_base_ids=frozenset({space.id}),
            collections=frozenset({"patient-faq"}),
            languages=frozenset({"en"}),
            access_policies=frozenset({"patient"}),
            document_versions=frozenset({1}),
        )

        lexical = lexical_retrieve(session, "metoprolol", scope=scope)
        dense = dense_retrieve(
            session,
            [1.0, 0.0, 0.0],
            embedding_index_id=index.id,
            scope=scope,
        )
        hybrid = hybrid_retrieve(
            session,
            "metoprolol",
            query_embedding=[1.0, 0.0, 0.0],
            embedding_index_id=index.id,
            scope=scope,
        )

        assert [candidate.chunk_id for candidate in lexical] == [allowed.id]
        assert [candidate.chunk_id for candidate in dense] == [allowed.id]
        assert [candidate.chunk_id for candidate in hybrid] == [allowed.id]

        # The malicious-looking value is a bound literal, not SQL syntax.
        assert (
            lexical_retrieve(
                session,
                "metoprolol",
                scope=RetrievalScope(
                    knowledge_base_ids=frozenset({space.id}),
                    collections=frozenset({"patient-faq' OR 1=1 --"}),
                ),
            )
            == []
        )


def test_handoff_claim_is_atomic_and_ai_ownership_returns_explicitly(
    handoff_session_factory: sessionmaker[Session],
) -> None:
    with handoff_session_factory() as session:
        patient = _user(session, email="patient@example.test", role=UserRole.PATIENT)
        primary_agent = _user(session, email="primary@example.test", role=UserRole.AGENT)
        competing_agent = _user(session, email="competing@example.test", role=UserRole.AGENT)
        space = _published_space(session, owner=patient, name="Patient conversation space")
        conversation = Conversation(user_id=patient.id, knowledge_base_id=space.id)
        session.add(conversation)
        session.flush()
        session.add(
            Message(
                conversation_id=conversation.id,
                sender_type=SenderType.PATIENT,
                sender_id=patient.id,
                visibility=MessageVisibility.PATIENT,
                content="I need help with a support question.",
            )
        )
        session.flush()

        queued_event = request_handoff(
            session,
            conversation=conversation,
            actor=patient,
            reason="patient_requested_human",
            request_id="request-1",
            trace_id="trace-1",
        )
        session.commit()

        assert conversation.state is ConversationState.HUMAN_QUEUED
        assert queued_event.new_state is ConversationState.HUMAN_QUEUED
        queued_version = conversation.version
        claimed, claim_event = claim_conversation(
            session,
            conversation_id=conversation.id,
            agent=primary_agent,
            expected_version=queued_version,
            request_id="request-2",
            trace_id="trace-2",
        )
        session.commit()

        assert claimed.state is ConversationState.HUMAN_ACTIVE
        assert claimed.assigned_agent_id == primary_agent.id
        assert claim_event.previous_state is ConversationState.HUMAN_QUEUED
        assert claim_event.new_state is ConversationState.HUMAN_ACTIVE
        with pytest.raises(HandoffConflictError):
            claim_conversation(
                session,
                conversation_id=conversation.id,
                agent=competing_agent,
                expected_version=queued_version,
            )

        async def _events_during_human_ownership() -> list[str]:
            return [
                event.event
                async for event in stream_conversation_response(
                    session,
                    conversation=claimed,
                    user=patient,
                    content="Can the AI answer while an agent owns this?",
                )
            ]

        assert asyncio.run(_events_during_human_ownership()) == [
            "message.accepted",
            "human.awaiting_reply",
        ]
        assert (
            session.query(Message)
            .filter(
                Message.conversation_id == conversation.id,
                Message.sender_type == SenderType.ASSISTANT,
            )
            .count()
            == 0
        )

        patient_visible = create_agent_message(
            session,
            conversation=claimed,
            agent=primary_agent,
            content="A representative is reviewing your request.",
        )
        internal_note = create_agent_message(
            session,
            conversation=claimed,
            agent=primary_agent,
            content="Internal routing note.",
            internal=True,
        )
        session.flush()
        assert patient_visible.visibility is MessageVisibility.PATIENT
        assert internal_note.visibility is MessageVisibility.INTERNAL

        resumed, resumed_event = return_to_ai(
            session,
            conversation=claimed,
            agent=primary_agent,
            expected_version=claimed.version,
            request_id="request-3",
            trace_id="trace-3",
        )
        session.commit()

        assert resumed.state is ConversationState.AI_ACTIVE
        assert resumed.assigned_agent_id is None
        assert resumed_event.new_state is ConversationState.AI_ACTIVE
        assert resumed.summary_json["last_active_owner"] == "ai"
        events = list(
            session.query(HandoffEvent)
            .filter(HandoffEvent.conversation_id == conversation.id)
            .order_by(HandoffEvent.version)
        )
        assert [event.new_state for event in events] == [
            ConversationState.ESCALATION_REQUESTED,
            ConversationState.HUMAN_QUEUED,
            ConversationState.HUMAN_ACTIVE,
            ConversationState.RETURN_TO_AI_REQUESTED,
            ConversationState.AI_ACTIVE,
        ]
