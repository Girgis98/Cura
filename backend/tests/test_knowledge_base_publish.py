from __future__ import annotations

from collections.abc import Generator

import pytest
from app.knowledge_bases.service import (
    KnowledgeBaseRequestTransitionError,
    publish_space,
    update_space,
)
from app.models.domain import (
    AuditEvent,
    Document,
    DocumentKnowledgeBaseAssignment,
    KnowledgeBase,
)
from app.models.enums import DocumentStatus, KnowledgeBaseStatus, KnowledgeBaseVisibility
from app.models.user import User, UserRole
from app.schemas.knowledge_bases import KnowledgeBasePatch
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool


@pytest.fixture()
def publish_session() -> Generator[Session, None, None]:
    engine = create_engine(
        "sqlite+pysqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    for table in (
        User.__table__,
        KnowledgeBase.__table__,
        Document.__table__,
        DocumentKnowledgeBaseAssignment.__table__,
        AuditEvent.__table__,
    ):
        table.create(engine)
    session = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)()
    try:
        yield session
    finally:
        session.close()
        for table in (
            AuditEvent.__table__,
            DocumentKnowledgeBaseAssignment.__table__,
            Document.__table__,
            KnowledgeBase.__table__,
            User.__table__,
        ):
            table.drop(engine)
        engine.dispose()


def test_empty_space_can_be_published(publish_session: Session) -> None:
    actor = User(
        email="publish-admin@example.com",
        display_name="Publish admin",
        password_hash="test-only",
        role=UserRole.ADMIN,
    )
    space = KnowledgeBase(
        name="Empty conversational space",
        description="",
        visibility=KnowledgeBaseVisibility.PUBLIC,
        status=KnowledgeBaseStatus.DRAFT,
        created_by=actor.id,
    )
    publish_session.add_all((actor, space))
    publish_session.flush()

    publish_space(publish_session, space=space, actor=actor)

    assert space.status is KnowledgeBaseStatus.PUBLISHED


@pytest.mark.parametrize(
    "document_status", [DocumentStatus.QUEUED, DocumentStatus.PROCESSING, DocumentStatus.FAILED]
)
def test_publish_rejects_any_non_ready_assigned_document(
    publish_session: Session, document_status: DocumentStatus
) -> None:
    actor = User(
        email=f"publish-{document_status.value}@example.com",
        display_name="Publish admin",
        password_hash="test-only",
        role=UserRole.ADMIN,
    )
    space = KnowledgeBase(
        name="Incomplete space",
        description="",
        visibility=KnowledgeBaseVisibility.PUBLIC,
        status=KnowledgeBaseStatus.DRAFT,
        created_by=actor.id,
    )
    publish_session.add_all((actor, space))
    publish_session.flush()
    document = Document(
        title="Incomplete source",
        filename="source.md",
        checksum=f"{document_status.value:0<64}"[:64],
        status=document_status,
        mime_type="text/markdown",
        storage_path="source.md",
        created_by=actor.id,
    )
    publish_session.add(document)
    publish_session.flush()
    publish_session.add(
        DocumentKnowledgeBaseAssignment(document_id=document.id, knowledge_base_id=space.id)
    )
    publish_session.flush()

    with pytest.raises(KnowledgeBaseRequestTransitionError, match="must be ready"):
        publish_space(publish_session, space=space, actor=actor)


def test_archived_space_rejects_metadata_changes(publish_session: Session) -> None:
    actor = User(
        email="archive-edit@example.com",
        display_name="Archive admin",
        password_hash="test-only",
        role=UserRole.ADMIN,
    )
    space = KnowledgeBase(
        name="Archived space",
        description="before",
        visibility=KnowledgeBaseVisibility.PUBLIC,
        status=KnowledgeBaseStatus.ARCHIVED,
        created_by=actor.id,
    )
    publish_session.add_all((actor, space))
    publish_session.flush()

    with pytest.raises(KnowledgeBaseRequestTransitionError, match="Archived"):
        update_space(
            publish_session,
            space=space,
            payload=KnowledgeBasePatch(description="after"),
            actor=actor,
        )
