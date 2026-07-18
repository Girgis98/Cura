"""Successful document-processing use case for a claimed ingestion job."""

from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy.orm import Session

from app.audit.service import record_audit_event
from app.core.config import Settings
from app.ingestion.document_preparation import prepare_document
from app.ingestion.storage import DocumentStorage
from app.knowledge_bases.service import finalize_request_processing
from app.models.domain import Document, IngestionJob
from app.models.enums import DocumentStatus, EmbeddingIndexStatus, IngestionJobStatus
from app.observability import application_stage_span
from app.providers.embedding_indexes import (
    embed_document_chunks,
    mark_embedding_index_ready_if_complete,
    target_embedding_index,
)


def process_document(
    session: Session,
    *,
    job: IngestionJob,
    document: Document,
    settings: Settings,
) -> None:
    """Prepare, embed, and record a successful document processing outcome."""

    prepared = prepare_document(
        session,
        document=document,
        storage=DocumentStorage(settings.document_storage_path),
    )
    embedding_index = target_embedding_index(session)
    if embedding_index is not None:
        with application_stage_span(
            "ingestion.embed",
            attributes={
                "cura.chunk_count": len(prepared.chunks),
                "cura.embedding_index_version": embedding_index.version,
            },
        ) as embedding_span:
            embed_document_chunks(
                session,
                index=embedding_index,
                chunks=prepared.chunks,
                settings=settings,
            )
            embedding_span.set_outcome("success")
        if embedding_index.status == EmbeddingIndexStatus.ACTIVE:
            document.active_embedding_index_version = embedding_index.version

    document.status = DocumentStatus.READY
    document.parser_name = prepared.parser_name
    document.parser_version = prepared.parser_version
    document.page_count = prepared.page_count
    document.chunk_count = len(prepared.chunks)
    document.injection_risk_score = prepared.injection_score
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
            "chunk_count": len(prepared.chunks),
            "page_count": prepared.page_count,
            "injection_risk_score": prepared.injection_score,
            "normalization_removed_edge_lines": prepared.removed_repeated_edge_lines,
        },
    )
    session.flush()
    if document.knowledge_base_request_id:
        finalize_request_processing(session, request_id=document.knowledge_base_request_id)
    session.flush()
