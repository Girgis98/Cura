"""Successful document-processing use case for a claimed ingestion job."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.audit.service import record_audit_event
from app.core.config import Settings
from app.ingestion.chunking import chunk_document
from app.ingestion.normalization import normalize_document
from app.ingestion.parsers import parse_document
from app.ingestion.scanner import scan_document
from app.ingestion.storage import DocumentStorage
from app.knowledge_bases.settings import ingestion_settings
from app.models.domain import Document, DocumentChunk, IngestionJob, KnowledgeBase
from app.models.enums import DocumentStatus, EmbeddingIndexStatus, IngestionJobStatus
from app.observability import application_stage_span
from app.observability.metrics import record_prompt_injection
from app.providers.embedding_indexes import (
    embed_document_chunks,
    mark_embedding_index_ready_if_complete,
    target_embedding_index,
)


@dataclass(frozen=True, slots=True)
class _PreparedDocument:
    """Persisted chunks and safe provenance needed to finish one job."""

    chunks: list[DocumentChunk]
    parser_name: str
    parser_version: str | None
    page_count: int | None
    injection_score: int
    removed_repeated_edge_lines: int


def process_document(
    session: Session,
    *,
    job: IngestionJob,
    document: Document,
    settings: Settings,
) -> None:
    """Prepare, embed, and record a successful document processing outcome."""

    prepared = _prepare_document(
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


def _prepare_document(
    session: Session,
    *,
    document: Document,
    storage: DocumentStorage,
) -> _PreparedDocument:
    """Reuse durable chunks or create them from the document source exactly once."""

    chunks = _existing_chunks(session, document_id=document.id)
    if chunks:
        return _PreparedDocument(
            chunks=chunks,
            parser_name=document.parser_name or "existing",
            parser_version=document.parser_version,
            page_count=document.page_count,
            injection_score=document.injection_risk_score,
            removed_repeated_edge_lines=0,
        )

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
        # A space may use narrower settings, but never controls parser behavior
        # or whether a pending request becomes indexable.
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
    chunks = _existing_chunks(session, document_id=document.id)
    if injection.score:
        record_prompt_injection(source="document", risk=injection.risk.value)
    return _PreparedDocument(
        chunks=chunks,
        parser_name=normalized.document.parser_name,
        parser_version=normalized.document.parser_version,
        page_count=len(normalized.document.pages),
        injection_score=injection.score,
        removed_repeated_edge_lines=normalized.report.removed_repeated_edge_lines,
    )


def _existing_chunks(session: Session, *, document_id: str) -> list[DocumentChunk]:
    return list(
        session.scalars(
            select(DocumentChunk)
            .where(DocumentChunk.document_id == document_id)
            .order_by(DocumentChunk.chunk_index)
        )
    )
