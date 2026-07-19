from __future__ import annotations

from collections.abc import Generator
from pathlib import Path

import pytest
from app.ingestion.service import (
    DuplicateDocumentError,
    create_pending_review_document,
    create_queued_document,
)
from app.ingestion.storage import DocumentStorage, ValidatedUpload
from app.ingestion.types import DocumentFormat
from app.models.domain import AuditEvent, Document, IngestionJob
from app.models.enums import DocumentStatus
from app.models.user import User, UserRole
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool


@pytest.fixture()
def dedup_session() -> Generator[Session, None, None]:
    engine = create_engine(
        "sqlite+pysqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    for table in (User.__table__, Document.__table__, IngestionJob.__table__, AuditEvent.__table__):
        table.create(engine)
    session = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)()
    try:
        yield session
    finally:
        session.close()
        for table in (
            AuditEvent.__table__,
            IngestionJob.__table__,
            Document.__table__,
            User.__table__,
        ):
            table.drop(engine)
        engine.dispose()


def _upload(checksum: str = "a" * 64) -> ValidatedUpload:
    return ValidatedUpload(
        filename="same-source.txt",
        media_type="text/plain",
        document_format=DocumentFormat.TEXT,
        checksum=checksum,
        content=b"The same complete source content.",
    )


def _actor(session: Session) -> User:
    actor = User(
        email="dedup-admin@example.com",
        display_name="Dedup admin",
        password_hash="test-only",
        role=UserRole.ADMIN,
    )
    session.add(actor)
    session.flush()
    return actor


def test_active_library_checksum_blocks_second_ingestion(
    dedup_session: Session, tmp_path: Path
) -> None:
    actor = _actor(dedup_session)
    storage = DocumentStorage(tmp_path)
    create_queued_document(
        dedup_session,
        upload=_upload(),
        title="First source",
        created_by=actor,
        storage=storage,
        knowledge_base_id=None,
    )

    with pytest.raises(DuplicateDocumentError, match="already present"):
        create_queued_document(
            dedup_session,
            upload=_upload(),
            title="Duplicate source",
            created_by=actor,
            storage=storage,
            knowledge_base_id=None,
        )

    assert dedup_session.query(Document).count() == 1
    assert dedup_session.query(IngestionJob).count() == 1


def test_pending_review_checksum_also_blocks_library_ingestion(
    dedup_session: Session, tmp_path: Path
) -> None:
    actor = _actor(dedup_session)
    storage = DocumentStorage(tmp_path)
    pending = create_pending_review_document(
        dedup_session,
        upload=_upload("b" * 64),
        title="Pending source",
        created_by=actor,
        knowledge_base_request_id="request-1",
        storage=storage,
    )
    assert pending.status is DocumentStatus.PENDING_REVIEW

    with pytest.raises(DuplicateDocumentError, match="already present"):
        create_queued_document(
            dedup_session,
            upload=_upload("b" * 64),
            title="Duplicate source",
            created_by=actor,
            storage=storage,
            knowledge_base_id=None,
        )

    assert dedup_session.query(Document).count() == 1
    assert dedup_session.query(IngestionJob).count() == 0
