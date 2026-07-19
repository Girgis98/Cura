from __future__ import annotations

from collections.abc import Generator

import pytest
from app.ingestion.service import (
    DocumentAssignmentError,
    assign_document_to_space,
    unassign_document_from_space,
)
from app.models.domain import (
    AuditEvent,
    Document,
    DocumentKnowledgeBaseAssignment,
    KnowledgeBase,
)
from app.models.enums import DocumentStatus, KnowledgeBaseStatus, KnowledgeBaseVisibility
from app.models.user import User, UserRole
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool


@pytest.fixture()
def assignment_session() -> Generator[Session, None, None]:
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


def _fixture(session: Session) -> tuple[User, KnowledgeBase, Document]:
    actor = User(
        email="assignment-admin@example.com",
        display_name="Assignment admin",
        password_hash="test-only",
        role=UserRole.ADMIN,
    )
    session.add(actor)
    session.flush()
    space = KnowledgeBase(
        name="Source space",
        description="",
        visibility=KnowledgeBaseVisibility.PUBLIC,
        status=KnowledgeBaseStatus.PUBLISHED,
        created_by=actor.id,
    )
    document = Document(
        title="Library source",
        filename="source.md",
        checksum="a" * 64,
        status=DocumentStatus.READY,
        mime_type="text/markdown",
        storage_path="source.md",
        created_by=actor.id,
    )
    session.add_all((space, document))
    session.flush()
    return actor, space, document


def test_ready_library_document_can_be_assigned_and_unassigned(assignment_session: Session) -> None:
    actor, space, document = _fixture(assignment_session)

    assign_document_to_space(assignment_session, document=document, space=space, actor=actor)
    assert document.knowledge_base_id == space.id
    assert (
        assignment_session.scalar(
            select(AuditEvent).where(AuditEvent.action == "document.assigned_to_knowledge_base")
        )
        is not None
    )

    unassign_document_from_space(assignment_session, document=document, space=space, actor=actor)
    assert document.knowledge_base_id is None
    assert (
        assignment_session.scalar(
            select(AuditEvent).where(AuditEvent.action == "document.unassigned_from_knowledge_base")
        )
        is not None
    )


@pytest.mark.parametrize(
    "document_status", [DocumentStatus.QUEUED, DocumentStatus.PROCESSING, DocumentStatus.FAILED]
)
def test_only_ready_documents_can_be_assigned(
    assignment_session: Session, document_status: DocumentStatus
) -> None:
    actor, space, document = _fixture(assignment_session)
    document.status = document_status

    with pytest.raises(DocumentAssignmentError, match="Only ready"):
        assign_document_to_space(assignment_session, document=document, space=space, actor=actor)


def test_document_can_belong_to_multiple_spaces_and_be_removed_independently(
    assignment_session: Session,
) -> None:
    actor, space, document = _fixture(assignment_session)
    other_space = KnowledgeBase(
        name="Other space",
        description="",
        visibility=KnowledgeBaseVisibility.PUBLIC,
        status=KnowledgeBaseStatus.PUBLISHED,
        created_by=actor.id,
    )
    assignment_session.add(other_space)
    assignment_session.flush()
    assign_document_to_space(assignment_session, document=document, space=space, actor=actor)
    assign_document_to_space(assignment_session, document=document, space=other_space, actor=actor)

    memberships = assignment_session.scalars(
        select(DocumentKnowledgeBaseAssignment).where(
            DocumentKnowledgeBaseAssignment.document_id == document.id
        )
    ).all()
    assert {membership.knowledge_base_id for membership in memberships} == {
        space.id,
        other_space.id,
    }

    unassign_document_from_space(assignment_session, document=document, space=space, actor=actor)
    assert document.knowledge_base_id == other_space.id
    assert assignment_session.get(DocumentKnowledgeBaseAssignment, (document.id, space.id)) is None

    unassign_document_from_space(
        assignment_session, document=document, space=other_space, actor=actor
    )
    assert document.knowledge_base_id is None


def test_duplicate_assignment_is_idempotent_and_missing_unassignment_is_rejected(
    assignment_session: Session,
) -> None:
    actor, space, document = _fixture(assignment_session)

    assign_document_to_space(assignment_session, document=document, space=space, actor=actor)
    assign_document_to_space(assignment_session, document=document, space=space, actor=actor)
    memberships = assignment_session.scalars(
        select(DocumentKnowledgeBaseAssignment).where(
            DocumentKnowledgeBaseAssignment.document_id == document.id,
            DocumentKnowledgeBaseAssignment.knowledge_base_id == space.id,
        )
    ).all()
    assert len(memberships) == 1

    other_space = KnowledgeBase(
        name="Unassigned space",
        description="",
        visibility=KnowledgeBaseVisibility.PUBLIC,
        status=KnowledgeBaseStatus.PUBLISHED,
        created_by=actor.id,
    )
    assignment_session.add(other_space)
    assignment_session.flush()
    with pytest.raises(DocumentAssignmentError, match="not assigned"):
        unassign_document_from_space(
            assignment_session, document=document, space=other_space, actor=actor
        )


def test_archived_space_rejects_ready_document_assignment(
    assignment_session: Session,
) -> None:
    actor, space, document = _fixture(assignment_session)
    space.status = KnowledgeBaseStatus.ARCHIVED

    with pytest.raises(DocumentAssignmentError, match="Archived"):
        assign_document_to_space(assignment_session, document=document, space=space, actor=actor)
