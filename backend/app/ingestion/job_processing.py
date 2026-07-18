"""Single-job ingestion application service.

This is the narrow error boundary between durable job lifecycle state and the
document-processing use case. The long-running worker loop stays separate so
it can be started, stopped, and tested without reimplementing job behavior.
"""

from __future__ import annotations

import time
from collections.abc import Callable

import structlog
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.ingestion.document_processing import process_document
from app.ingestion.job_lifecycle import claim_next_job, complete_skipped_job, fail_job
from app.ingestion.parsers import DocumentParseError
from app.knowledge_bases.service import finalize_request_processing
from app.models.domain import Document, IngestionJob
from app.models.enums import DocumentStatus
from app.observability.metrics import record_ingestion
from app.providers.base import ProviderError
from app.providers.service import ProviderConfigurationError

logger = structlog.get_logger()

_EXPECTED_PROCESSING_ERRORS = (
    DocumentParseError,
    FileNotFoundError,
    ProviderConfigurationError,
    ProviderError,
    ValueError,
)


def process_one_job(
    session: Session,
    *,
    settings: Settings,
    claim_job: Callable[[Session], IngestionJob | None] = claim_next_job,
) -> bool:
    """Process one claimed ingestion job and persist either terminal outcome."""

    job = claim_job(session)
    if job is None:
        return False
    document = session.get(Document, job.document_id)
    if document is None or document.status == DocumentStatus.DELETED:
        complete_skipped_job(session, job=job)
        return True

    started_at = time.perf_counter()
    try:
        process_document(session, job=job, document=document, settings=settings)
        _finalize_request_if_needed(session, document=document)
        record_ingestion(
            document_format=document.mime_type,
            outcome="success",
            duration_seconds=time.perf_counter() - started_at,
        )
        return True
    except _EXPECTED_PROCESSING_ERRORS as error:
        fail_job(session, job=job, document=document, error=error)
        _finalize_request_if_needed(session, document=document)
        record_ingestion(
            document_format=document.mime_type,
            outcome="failure",
            duration_seconds=time.perf_counter() - started_at,
            error_code=type(error).__name__,
        )
        return True
    except Exception as error:  # pragma: no cover - defensive worker boundary
        logger.exception("ingestion.unexpected_failure", error_type=type(error).__name__)
        fail_job(session, job=job, document=document, error=error)
        _finalize_request_if_needed(session, document=document)
        record_ingestion(
            document_format=document.mime_type,
            outcome="failure",
            duration_seconds=time.perf_counter() - started_at,
            error_code=type(error).__name__,
        )
        return True


def _finalize_request_if_needed(session: Session, *, document: Document) -> None:
    if document.knowledge_base_request_id:
        finalize_request_processing(session, request_id=document.knowledge_base_request_id)
    session.flush()
