"""Characterization coverage for the durable ingestion worker contract."""

from __future__ import annotations

from collections.abc import Generator
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from app.core.config import Settings
from app.ingestion import job_processing, worker
from app.ingestion.parsers import DocumentParseError
from app.ingestion.storage import DocumentStorage
from app.ingestion.worker import claim_next_job, process_one_job
from app.models.domain import AuditEvent, Document, DocumentChunk, EmbeddingIndex, IngestionJob
from app.models.enums import DocumentStatus, IngestionJobStatus
from app.models.user import User, UserRole
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool


@pytest.fixture()
def worker_session() -> Generator[Session, None, None]:
    """Use only the small persistence slice exercised by worker state changes."""

    engine = create_engine(
        "sqlite+pysqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    tables = (
        User.__table__,
        Document.__table__,
        DocumentChunk.__table__,
        IngestionJob.__table__,
        EmbeddingIndex.__table__,
        AuditEvent.__table__,
    )
    for table in tables:
        table.create(engine)
    factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    session = factory()
    try:
        yield session
    finally:
        session.close()
        for table in reversed(tables):
            table.drop(engine)
        engine.dispose()


def _document_with_job(
    session: Session,
    *,
    document_status: DocumentStatus = DocumentStatus.QUEUED,
    job_status: IngestionJobStatus = IngestionJobStatus.QUEUED,
    storage_path: str = "source.md",
) -> tuple[Document, IngestionJob]:
    owner = User(
        email="worker-owner@cura.example.com",
        display_name="Worker owner",
        password_hash="test-only-not-a-real-password",
        role=UserRole.ADMIN,
    )
    session.add(owner)
    session.flush()
    document = Document(
        title="Worker source",
        filename="source.md",
        checksum="a" * 64,
        status=document_status,
        mime_type="text/markdown",
        storage_path=storage_path,
        created_by=owner.id,
    )
    session.add(document)
    session.flush()
    job = IngestionJob(document_id=document.id, status=job_status)
    session.add(job)
    session.flush()
    return document, job


def _settings(storage_root: Path) -> Settings:
    return Settings(_env_file=None, document_storage_path=str(storage_root))


def test_claim_next_job_claims_queued_work_and_records_a_lease(worker_session: Session) -> None:
    document, job = _document_with_job(worker_session)
    before = datetime.now(UTC)

    claimed = claim_next_job(worker_session, lease_seconds=30)

    assert claimed is job
    assert job.status is IngestionJobStatus.RUNNING
    assert job.attempts == 1
    assert job.started_at is not None
    assert job.leased_until is not None
    assert job.leased_until.timestamp() >= before.timestamp() + 29
    assert document.status is DocumentStatus.PROCESSING


def test_claim_next_job_reclaims_an_expired_lease(worker_session: Session) -> None:
    document, job = _document_with_job(
        worker_session,
        document_status=DocumentStatus.PROCESSING,
        job_status=IngestionJobStatus.RUNNING,
    )
    job.attempts = 2
    job.leased_until = datetime.now(UTC) - timedelta(seconds=1)
    worker_session.flush()

    claimed = claim_next_job(worker_session, lease_seconds=45)

    assert claimed is job
    assert job.status is IngestionJobStatus.RUNNING
    assert job.attempts == 3
    assert job.leased_until is not None
    assert job.leased_until > datetime.now(UTC)
    assert document.status is DocumentStatus.PROCESSING


def test_public_process_wrapper_keeps_the_claim_patch_seam(
    worker_session: Session,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def no_job(session: Session, *, lease_seconds: int = 120) -> None:
        del session, lease_seconds
        return None

    monkeypatch.setattr(worker, "claim_next_job", no_job)

    assert worker.process_one_job(worker_session, settings=_settings(tmp_path)) is False


def test_process_one_job_parses_and_completes_a_document(
    worker_session: Session,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    document, job = _document_with_job(worker_session)
    document.knowledge_base_request_id = "request-success"
    storage = DocumentStorage(tmp_path)
    document.storage_path = storage.write(
        document_id=document.id,
        checksum=document.checksum,
        suffix=".md",
        content=b"# Patient guidance\n\nThis source contains general health information.",
    )
    worker_session.flush()

    finalized_request_ids: list[str] = []

    def capture_finalization(session: Session, *, request_id: str) -> None:
        assert session is worker_session
        assert job.status is IngestionJobStatus.SUCCEEDED
        assert document.status is DocumentStatus.READY
        finalized_request_ids.append(request_id)

    monkeypatch.setattr(job_processing, "finalize_request_processing", capture_finalization)

    assert process_one_job(worker_session, settings=_settings(tmp_path)) is True

    chunks = worker_session.scalars(
        select(DocumentChunk).where(DocumentChunk.document_id == document.id)
    ).all()
    audit_event = worker_session.scalar(
        select(AuditEvent).where(AuditEvent.action == "document.ingested")
    )
    assert job.status is IngestionJobStatus.SUCCEEDED
    assert job.leased_until is None
    assert document.status is DocumentStatus.READY
    assert document.parser_name == "markdown-it-py"
    assert document.page_count == 1
    assert document.chunk_count == 1
    assert len(chunks) == 1
    assert audit_event is not None
    assert finalized_request_ids == ["request-success"]


def test_process_one_job_skips_a_deleted_document(worker_session: Session, tmp_path: Path) -> None:
    document, job = _document_with_job(worker_session, document_status=DocumentStatus.DELETED)

    assert process_one_job(worker_session, settings=_settings(tmp_path)) is True

    assert job.status is IngestionJobStatus.SUCCEEDED
    assert job.leased_until is None
    assert document.status is DocumentStatus.DELETED


def test_process_one_job_records_safe_parse_failure(
    worker_session: Session,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    document, job = _document_with_job(worker_session)
    document.knowledge_base_request_id = "request-failure"

    def raise_parse_error(*args: object, **kwargs: object) -> None:
        del args, kwargs
        raise DocumentParseError("source is malformed")

    finalized_request_ids: list[str] = []

    def capture_finalization(session: Session, *, request_id: str) -> None:
        assert session is worker_session
        assert job.status is IngestionJobStatus.FAILED
        assert document.status is DocumentStatus.FAILED
        finalized_request_ids.append(request_id)

    monkeypatch.setattr(job_processing, "process_document", raise_parse_error)
    monkeypatch.setattr(job_processing, "finalize_request_processing", capture_finalization)

    assert process_one_job(worker_session, settings=_settings(tmp_path)) is True

    audit_event = worker_session.scalar(
        select(AuditEvent).where(AuditEvent.action == "document.ingestion_failed")
    )
    assert job.status is IngestionJobStatus.FAILED
    assert job.leased_until is None
    assert job.last_error_code == "PARSE_FAILED"
    assert job.last_error_detail == "The document could not be processed."
    assert document.status is DocumentStatus.FAILED
    assert document.failure_code == "PARSE_FAILED"
    assert document.failure_detail == "The document could not be processed."
    assert audit_event is not None
    assert audit_event.metadata_json == {
        "error_type": "DocumentParseError",
        "error_code": "PARSE_FAILED",
    }
    assert finalized_request_ids == ["request-failure"]
