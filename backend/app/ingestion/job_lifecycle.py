"""Durable state transitions for ingestion jobs.

This module owns the database-visible lifecycle of an ingestion job: claiming
work under a lease and recording terminal failure/skip outcomes.  It does not
parse files or invoke embedding providers; those responsibilities live in the
document preparation and processing use cases.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.audit.service import record_audit_event
from app.ingestion.parsers import DocumentParseError
from app.knowledge_bases.service import finalize_request_processing
from app.models.domain import Document, DocumentChunk, IngestionJob
from app.models.enums import DocumentStatus, EmbeddingIndexStatus, IngestionJobStatus
from app.providers.embedding_indexes import mark_embedding_index_failed, target_embedding_index


def claim_next_job(session: Session, *, lease_seconds: int = 120) -> IngestionJob | None:
    """Claim one queued or expired job using PostgreSQL row locks.

    The caller owns the surrounding transaction.  ``skip_locked`` prevents two
    worker processes from processing the same durable job at the same time,
    while the lease permits recovery after an interrupted worker.
    """

    now = datetime.now(UTC)
    statement = (
        select(IngestionJob)
        .where(
            (IngestionJob.status == IngestionJobStatus.QUEUED)
            | (
                (IngestionJob.status == IngestionJobStatus.RUNNING)
                & (IngestionJob.leased_until.is_not(None))
                & (IngestionJob.leased_until < now)
            )
        )
        .order_by(IngestionJob.created_at)
        .with_for_update(skip_locked=True)
        .limit(1)
    )
    job = session.scalar(statement)
    if job is None:
        return None
    job.status = IngestionJobStatus.RUNNING
    job.attempts += 1
    job.leased_until = now + timedelta(seconds=lease_seconds)
    job.started_at = now
    document = session.get(Document, job.document_id)
    if document is not None and document.status != DocumentStatus.DELETED:
        document.status = DocumentStatus.PROCESSING
    session.flush()
    return job


def complete_skipped_job(session: Session, *, job: IngestionJob) -> None:
    """Finish a claimed job whose document was removed before processing."""

    job.status = IngestionJobStatus.SUCCEEDED
    job.completed_at = datetime.now(UTC)
    job.leased_until = None
    session.flush()


def fail_job(
    session: Session,
    *,
    job: IngestionJob,
    document: Document,
    error: Exception,
) -> None:
    """Persist a safe failure outcome without invalidating an older live index."""

    safe_code = "PARSE_FAILED" if isinstance(error, DocumentParseError) else "INGESTION_FAILED"
    job.status = IngestionJobStatus.FAILED
    job.leased_until = None
    job.last_error_code = safe_code
    job.last_error_detail = "The document could not be processed."
    job.completed_at = datetime.now(UTC)
    existing_chunks = session.scalar(
        select(DocumentChunk.id).where(DocumentChunk.document_id == document.id).limit(1)
    )
    active_index = target_embedding_index(session)
    # During a replacement-index build, a failed re-embedding must not hide a
    # document from the current active index. New/unparsed uploads still fail
    # visibly and are never exposed for retrieval.
    if existing_chunks is not None and document.indexed_at is not None and active_index is not None:
        document.status = DocumentStatus.READY
        document.failure_code = safe_code
        document.failure_detail = (
            "A reindex attempt failed; the previous active index remains in use."
        )
    else:
        document.status = DocumentStatus.FAILED
        document.failure_code = safe_code
        document.failure_detail = "The document could not be processed."
    if active_index is not None and active_index.status == EmbeddingIndexStatus.BUILDING:
        mark_embedding_index_failed(
            session,
            index=active_index,
            reason=type(error).__name__,
        )
    record_audit_event(
        session,
        action="document.ingestion_failed",
        resource_type="document",
        resource_id=document.id,
        metadata={"error_type": type(error).__name__, "error_code": safe_code},
    )
    session.flush()
    if document.knowledge_base_request_id:
        finalize_request_processing(session, request_id=document.knowledge_base_request_id)
    session.flush()
