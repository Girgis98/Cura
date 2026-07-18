from __future__ import annotations

import time
from datetime import UTC, datetime, timedelta

import structlog
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.audit.service import record_audit_event
from app.core.config import Settings, get_settings
from app.db.session import SessionLocal
from app.ingestion.chunking import chunk_document
from app.ingestion.normalization import normalize_document
from app.ingestion.parsers import DocumentParseError, parse_document
from app.ingestion.scanner import scan_document
from app.ingestion.storage import DocumentStorage
from app.knowledge_bases.service import (
    finalize_request_processing,
    ingestion_settings,
    purge_expired_pending_review_documents,
)
from app.models.domain import Document, DocumentChunk, IngestionJob, KnowledgeBase
from app.models.enums import DocumentStatus, EmbeddingIndexStatus, IngestionJobStatus
from app.observability import application_stage_span
from app.observability.metrics import record_ingestion, record_prompt_injection
from app.observability.tracing import configure_tracing, flush_tracing
from app.providers.base import ProviderError
from app.providers.embedding_indexes import (
    embed_document_chunks,
    mark_embedding_index_failed,
    mark_embedding_index_ready_if_complete,
    target_embedding_index,
)
from app.providers.service import ProviderConfigurationError

logger = structlog.get_logger()


def claim_next_job(session: Session, *, lease_seconds: int = 120) -> IngestionJob | None:
    """Claim one job using PostgreSQL row locks so workers cannot double-index it."""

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


def process_one_job(session: Session, *, settings: Settings) -> bool:
    job = claim_next_job(session)
    if job is None:
        return False
    document = session.get(Document, job.document_id)
    if document is None or document.status == DocumentStatus.DELETED:
        job.status = IngestionJobStatus.SUCCEEDED
        job.completed_at = datetime.now(UTC)
        job.leased_until = None
        session.flush()
        return True
    storage = DocumentStorage(settings.document_storage_path)
    started_at = time.perf_counter()
    try:
        chunks = list(
            session.scalars(
                select(DocumentChunk)
                .where(DocumentChunk.document_id == document.id)
                .order_by(DocumentChunk.chunk_index)
            )
        )
        if chunks:
            parser_name = document.parser_name or "existing"
            parser_version = document.parser_version
            page_count = document.page_count
            injection_score = document.injection_risk_score
            removed_edge_lines = 0
        else:
            with application_stage_span(
                "ingestion.parse",
                attributes={"cura.document_format": document.mime_type},
            ) as parse_span:
                parsed = parse_document(
                    storage.path_for(document.storage_path), media_type=document.mime_type
                )
                normalized = normalize_document(parsed)
                injection = scan_document(normalized.document)
                parse_span.set_outcome("success")
            with application_stage_span(
                "ingestion.chunk",
                attributes={"cura.document_format": document.mime_type},
            ) as chunk_span:
                # A space may use narrower settings, but never controls parser
                # behavior or whether a pending request becomes indexable.
                space = (
                    session.get(KnowledgeBase, document.knowledge_base_id)
                    if document.knowledge_base_id
                    else None
                )
                configured_chunking = ingestion_settings(space)
                parsed_chunks = chunk_document(
                    normalized.document,
                    chunk_size_tokens=configured_chunking.chunk_size_tokens,
                    chunk_overlap_tokens=configured_chunking.chunk_overlap_tokens,
                    minimum_chunk_tokens=configured_chunking.minimum_chunk_tokens,
                )
                chunk_span.set_attributes({"cura.chunk_count": len(parsed_chunks)})
                chunk_span.set_outcome("success")
            for chunk in parsed_chunks:
                session.add(
                    DocumentChunk(
                        document_id=document.id,
                        content=chunk.content,
                        page_number=chunk.page_number,
                        page_end=chunk.page_end,
                        section_title=chunk.section_title,
                        chunk_index=chunk.chunk_index,
                        chunk_type=chunk.chunk_type,
                        token_count=chunk.token_count,
                        content_checksum=chunk.content_checksum,
                        parser_name=normalized.document.parser_name,
                        parser_version=normalized.document.parser_version,
                        metadata_json=dict(chunk.metadata),
                    )
                )
            session.flush()
            chunks = list(
                session.scalars(
                    select(DocumentChunk)
                    .where(DocumentChunk.document_id == document.id)
                    .order_by(DocumentChunk.chunk_index)
                )
            )
            parser_name = normalized.document.parser_name
            parser_version = normalized.document.parser_version
            page_count = len(normalized.document.pages)
            injection_score = injection.score
            if injection.score:
                record_prompt_injection(source="document", risk=injection.risk.value)
            removed_edge_lines = normalized.report.removed_repeated_edge_lines
        embedding_index = target_embedding_index(session)
        if embedding_index is not None:
            with application_stage_span(
                "ingestion.embed",
                attributes={
                    "cura.chunk_count": len(chunks),
                    "cura.embedding_index_version": embedding_index.version,
                },
            ) as embedding_span:
                embed_document_chunks(
                    session, index=embedding_index, chunks=chunks, settings=settings
                )
                embedding_span.set_outcome("success")
            if embedding_index.status == EmbeddingIndexStatus.ACTIVE:
                document.active_embedding_index_version = embedding_index.version
        document.status = DocumentStatus.READY
        document.parser_name = parser_name
        document.parser_version = parser_version
        document.page_count = page_count
        document.chunk_count = len(chunks)
        document.injection_risk_score = injection_score
        document.failure_code = None
        document.failure_detail = None
        document.indexed_at = datetime.now(UTC)
        job.status = IngestionJobStatus.SUCCEEDED
        job.completed_at = datetime.now(UTC)
        job.leased_until = None
        if embedding_index is not None:
            mark_embedding_index_ready_if_complete(session, index=embedding_index)
        record_audit_event(
            session,
            action="document.ingested",
            resource_type="document",
            resource_id=document.id,
            metadata={
                "chunk_count": len(chunks),
                "page_count": page_count,
                "injection_risk_score": injection_score,
                "normalization_removed_edge_lines": removed_edge_lines,
            },
        )
        session.flush()
        if document.knowledge_base_request_id:
            finalize_request_processing(session, request_id=document.knowledge_base_request_id)
        session.flush()
        record_ingestion(
            document_format=document.mime_type,
            outcome="success",
            duration_seconds=time.perf_counter() - started_at,
        )
        return True
    except (
        DocumentParseError,
        FileNotFoundError,
        ProviderConfigurationError,
        ProviderError,
        ValueError,
    ) as error:
        _fail_job(session, job=job, document=document, error=error)
        record_ingestion(
            document_format=document.mime_type,
            outcome="failure",
            duration_seconds=time.perf_counter() - started_at,
            error_code=type(error).__name__,
        )
        return True
    except Exception as error:  # pragma: no cover - defensive worker boundary
        logger.exception("ingestion.unexpected_failure", error_type=type(error).__name__)
        _fail_job(session, job=job, document=document, error=error)
        record_ingestion(
            document_format=document.mime_type,
            outcome="failure",
            duration_seconds=time.perf_counter() - started_at,
            error_code=type(error).__name__,
        )
        return True


def _fail_job(session: Session, *, job: IngestionJob, document: Document, error: Exception) -> None:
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
    # document from the current active index.  New/unparsed uploads still fail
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
            if not processed:
                time.sleep(idle_seconds)
    finally:
        flush_tracing()
