"""Durable worker loop and backwards-compatible ingestion entry points.

The loop owns process lifetime and maintenance scheduling only.  Job leasing,
document processing, and terminal state transitions belong to dedicated
application modules so they can be characterized and tested independently.
"""

from __future__ import annotations

import time

import structlog
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.db.session import SessionLocal
from app.ingestion.job_lifecycle import claim_next_job as _claim_next_job
from app.ingestion.job_processing import process_one_job as _process_one_job
from app.ingestion.storage import DocumentStorage
from app.knowledge_bases.service import purge_expired_pending_review_documents
from app.models.domain import IngestionJob
from app.observability.tracing import configure_tracing, flush_tracing
from app.providers.embedding_indexes import finalize_completed_embedding_indexes

logger = structlog.get_logger()


def claim_next_job(session: Session, *, lease_seconds: int = 120) -> IngestionJob | None:
    """Compatibility entry point for callers that imported the worker helper."""

    return _claim_next_job(session, lease_seconds=lease_seconds)


def process_one_job(session: Session, *, settings: Settings) -> bool:
    """Compatibility entry point for processing one durable ingestion job."""

    # Passing the public wrapper preserves the original patch seam for callers
    # and tests that replace ``worker.claim_next_job``.
    return _process_one_job(session, settings=settings, claim_job=claim_next_job)


def run_worker(*, settings: Settings | None = None, idle_seconds: float = 1.0) -> None:
    """Run the simple durable worker loop used by the Compose MVP."""

    active_settings = settings or get_settings()
    configure_tracing(active_settings)
    next_pending_cleanup_at = 0.0
    try:
        while True:
            with SessionLocal.begin() as session:
                now = time.monotonic()
                if now >= next_pending_cleanup_at:
                    purged = purge_expired_pending_review_documents(
                        session,
                        storage=DocumentStorage(active_settings.document_storage_path),
                        retention_days=active_settings.pending_review_retention_days,
                    )
                    if purged:
                        logger.info("knowledge_base_request.pending_files_purged", count=purged)
                    next_pending_cleanup_at = now + 3_600
                processed = process_one_job(session, settings=active_settings)
                finalized_indexes = finalize_completed_embedding_indexes(session)
                if finalized_indexes:
                    logger.info(
                        "embedding_index.reconciled",
                        count=finalized_indexes,
                    )
            if not processed:
                time.sleep(idle_seconds)
    finally:
        flush_tracing()
