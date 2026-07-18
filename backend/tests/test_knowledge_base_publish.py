from __future__ import annotations

from collections.abc import Generator

import pytest
from app.knowledge_bases.service import publish_space
from app.models.domain import (
    AuditEvent,
    Document,
    DocumentKnowledgeBaseAssignment,
    KnowledgeBase,
)
from app.models.enums import KnowledgeBaseStatus, KnowledgeBaseVisibility
from app.models.user import User, UserRole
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
