"""Versioned embedding-index lifecycle and controlled reindexing."""

from __future__ import annotations

import asyncio
import hashlib
import json
from datetime import UTC, datetime

from sqlalchemy import delete, func, select, text, update
from sqlalchemy.orm import Session

from app.audit.service import record_audit_event
from app.core.config import Settings, get_settings
from app.models.domain import (
    ChunkEmbedding,
    Document,
    DocumentChunk,
    EmbeddingIndex,
    IngestionJob,
    ModelProfile,
    ProviderConnection,
    ProviderModel,
)
from app.models.enums import (
    DocumentStatus,
    EmbeddingIndexStatus,
    IngestionJobStatus,
    ModelProfileRole,
)
from app.models.user import User
from app.providers.base import EmbeddingSettings, ProviderError, ProviderErrorCode
from app.providers.service import (
    ProviderConfigurationError,
    adapter_for_connection,
)


def start_embedding_rebuild(
    session: Session,
    *,
    embedding_profile_id: str,
    dimensions: int | None,
    actor: User,
) -> EmbeddingIndex:
    """Create an inactive index version and enqueue every active source document."""

    existing_build = session.scalar(
        select(EmbeddingIndex).where(EmbeddingIndex.status == EmbeddingIndexStatus.BUILDING)
    )
    if existing_build is not None:
        raise ProviderConfigurationError("An embedding migration is already in progress")
    profile = session.get(ModelProfile, embedding_profile_id)
    if profile is None or not profile.is_enabled or profile.role != ModelProfileRole.EMBEDDINGS:
        raise ProviderConfigurationError("A validated embedding profile is required")
    connection = session.get(ProviderConnection, profile.provider_connection_id)
    if connection is None:
        raise ProviderConfigurationError("The embedding provider connection is unavailable")
    metadata = session.scalar(
        select(ProviderModel).where(
            ProviderModel.provider_connection_id == connection.id,
            ProviderModel.provider_model_id == profile.provider_model_id,
        )
    )
    if metadata is not None and metadata.embedding_dimensions is not None:
        dimensions = metadata.embedding_dimensions
    if dimensions is None:
        raise ProviderConfigurationError(
            "Validate the embedding model first so its vector dimensions are known"
        )
    if dimensions < 1 or dimensions > 16_384:
        raise ProviderConfigurationError("Embedding dimensions are invalid")
    configuration_hash = hashlib.sha256(
        json.dumps(
            {
                "provider": connection.provider_type,
                "model": profile.provider_model_id,
                "settings": profile.settings_json,
                "dimensions": dimensions,
            },
            sort_keys=True,
            separators=(",", ":"),
        ).encode("utf-8")
    ).hexdigest()
    next_version = (session.scalar(select(func.max(EmbeddingIndex.version))) or 0) + 1
    index = EmbeddingIndex(
        version=next_version,
        provider=connection.provider_type,
        model=profile.provider_model_id,
        dimensions=dimensions,
        normalization=bool(profile.settings_json.get("normalization", True)),
        query_prefix=_optional_string(profile.settings_json.get("query_prefix")),
        document_prefix=_optional_string(profile.settings_json.get("document_prefix")),
        configuration_hash=configuration_hash,
        status=EmbeddingIndexStatus.BUILDING,
    )
    session.add(index)
    session.flush()
    documents = list(
        session.scalars(select(Document).where(Document.status == DocumentStatus.READY))
    )
    for document in documents:
        job = session.scalar(select(IngestionJob).where(IngestionJob.document_id == document.id))
        if job is None:
            session.add(IngestionJob(document_id=document.id, status=IngestionJobStatus.QUEUED))
        else:
            job.status = IngestionJobStatus.QUEUED
            job.leased_until = None
            job.last_error_code = None
            job.last_error_detail = None
        document.status = DocumentStatus.QUEUED
    record_audit_event(
        session,
        action="embedding_index.rebuild_started",
        resource_type="embedding_index",
        resource_id=index.id,
        actor_id=actor.id,
        metadata={"version": index.version, "document_count": len(documents)},
    )
    session.flush()
    return index


def embedding_index_build_progress(session: Session, index: EmbeddingIndex) -> dict[str, int | None]:
    """Return coarse document/chunk progress for administrator progress UI."""

    evaluation = index.evaluation_json if isinstance(index.evaluation_json, dict) else {}
    chunks_embedded = (
        session.scalar(
            select(func.count())
            .select_from(ChunkEmbedding)
            .where(ChunkEmbedding.embedding_index_id == index.id)
        )
        or 0
    )
    chunks_expected = evaluation.get("source_chunk_count")
    if not isinstance(chunks_expected, int):
        chunks_expected = (
            session.scalar(
                select(func.count())
                .select_from(DocumentChunk)
                .join(Document, Document.id == DocumentChunk.document_id)
                .where(Document.status == DocumentStatus.READY)
            )
            if index.status != EmbeddingIndexStatus.BUILDING
            else None
        )

    job_total = (
        session.scalar(
            select(func.count())
            .select_from(IngestionJob)
            .join(Document, Document.id == IngestionJob.document_id)
            .where(Document.status != DocumentStatus.DELETED)
        )
        or 0
    )
    job_completed = (
        session.scalar(
            select(func.count())
            .select_from(IngestionJob)
            .join(Document, Document.id == IngestionJob.document_id)
            .where(
                Document.status != DocumentStatus.DELETED,
                IngestionJob.status == IngestionJobStatus.SUCCEEDED,
            )
        )
        or 0
    )

    if index.status in {EmbeddingIndexStatus.READY, EmbeddingIndexStatus.ACTIVE}:
        progress_percent = 100
        if chunks_expected is None:
            chunks_expected = chunks_embedded
        documents_total = job_total or job_completed
        documents_completed = documents_total
    elif index.status == EmbeddingIndexStatus.FAILED:
        progress_percent = (
            int(round((100 * job_completed) / job_total)) if job_total else 0
        )
        documents_total = job_total
        documents_completed = job_completed
    elif job_total > 0:
        progress_percent = int(round((100 * job_completed) / job_total))
        documents_total = job_total
        documents_completed = job_completed
    elif isinstance(chunks_expected, int) and chunks_expected > 0:
        progress_percent = min(99, int(round((100 * chunks_embedded) / chunks_expected)))
        documents_total = None
        documents_completed = None
    else:
        progress_percent = 0
        documents_total = job_total or None
        documents_completed = job_completed or None

    return {
        "documents_total": documents_total,
        "documents_completed": documents_completed,
        "chunks_expected": chunks_expected if isinstance(chunks_expected, int) else None,
        "chunks_embedded": chunks_embedded,
        "progress_percent": progress_percent,
    }

def target_embedding_index(session: Session) -> EmbeddingIndex | None:
    """A building index takes precedence so it can be populated without activation."""

    building = session.scalar(
        select(EmbeddingIndex)
        .where(EmbeddingIndex.status == EmbeddingIndexStatus.BUILDING)
        .order_by(EmbeddingIndex.version.desc())
    )
    if building is not None:
        return building
    return session.scalar(
        select(EmbeddingIndex).where(EmbeddingIndex.status == EmbeddingIndexStatus.ACTIVE)
    )


def embed_document_chunks(
    session: Session,
    *,
    index: EmbeddingIndex,
    chunks: list[DocumentChunk],
    settings: Settings | None = None,
) -> None:
    """Embed one document into exactly one index version, preserving old vectors."""

    if not chunks:
        return
    profile, connection = _profile_for_index(session, index)
    adapter = adapter_for_connection(connection, settings=settings or get_settings())
    texts = [f"{index.document_prefix or ''}{chunk.content}" for chunk in chunks]
    try:
        vectors = asyncio.run(
            adapter.embed(
                model_id=profile.provider_model_id,
                texts=texts,
                settings=EmbeddingSettings(
                    batch_size=_positive_int(profile.settings_json.get("batch_size"), 32),
                    max_input_length=_embedding_input_limit(profile.settings_json, settings),
                    normalize=index.normalization,
                    document_prefix=index.document_prefix or "",
                    query_prefix=index.query_prefix or "",
                    input_type="document",
                ),
            )
        )
    except ProviderError:
        raise
    except RuntimeError as error:
        raise ProviderConfigurationError(
            "The embedding worker could not invoke the provider"
        ) from error
    if len(vectors) != len(chunks) or any(len(vector) != index.dimensions for vector in vectors):
        raise ProviderError(
            ProviderErrorCode.EMBEDDING_DIMENSION_MISMATCH,
            "Embedding dimensions do not match the pending index",
        )
    for chunk, vector in zip(chunks, vectors, strict=True):
        session.execute(
            delete(ChunkEmbedding).where(
                ChunkEmbedding.chunk_id == chunk.id,
                ChunkEmbedding.embedding_index_id == index.id,
            )
        )
        session.add(
            ChunkEmbedding(chunk_id=chunk.id, embedding_index_id=index.id, embedding=vector)
        )
    session.flush()


def activate_embedding_index(session: Session, *, version: int, actor: User) -> EmbeddingIndex:
    """Activate only after the candidate index is complete and dimension-checked."""

    index = session.scalar(select(EmbeddingIndex).where(EmbeddingIndex.version == version))
    if index is None:
        raise ProviderConfigurationError("Embedding index version not found")
    if index.status != EmbeddingIndexStatus.READY:
        raise ProviderConfigurationError("This embedding index cannot be activated")
    expected = (
        session.scalar(
            select(func.count())
            .select_from(DocumentChunk)
            .join(Document, Document.id == DocumentChunk.document_id)
            .where(Document.status == DocumentStatus.READY)
        )
        or 0
    )
    actual = (
        session.scalar(
            select(func.count())
            .select_from(ChunkEmbedding)
            .where(ChunkEmbedding.embedding_index_id == index.id)
        )
        or 0
    )
    if actual != expected:
        raise ProviderConfigurationError("Embedding migration is incomplete")
    dimensions = (
        session.execute(
            text(
                "SELECT DISTINCT vector_dims(embedding) FROM chunk_embeddings "
                "WHERE embedding_index_id = :index_id"
            ),
            {"index_id": index.id},
        )
        .scalars()
        .all()
    )
    if expected and dimensions != [index.dimensions]:
        raise ProviderConfigurationError("Embedding dimensions do not match the pending index")
    prior = session.scalar(
        select(EmbeddingIndex).where(EmbeddingIndex.status == EmbeddingIndexStatus.ACTIVE)
    )
    if prior is not None:
        prior.status = EmbeddingIndexStatus.RETIRED
        prior.retired_at = datetime.now(UTC)
    index.status = EmbeddingIndexStatus.ACTIVE
    index.activated_at = datetime.now(UTC)
    index.evaluation_json = {
        "passed": True,
        "source_chunk_count": expected,
        "embedding_count": actual,
        "validated_at": index.activated_at.isoformat(),
    }
    session.execute(
        update(Document)
        .where(Document.status == DocumentStatus.READY)
        .values(active_embedding_index_version=index.version)
    )
    record_audit_event(
        session,
        action="embedding_index.activated",
        resource_type="embedding_index",
        resource_id=index.id,
        actor_id=actor.id,
        metadata={"version": index.version, "chunk_count": expected},
    )
    session.flush()
    return index


def mark_embedding_index_ready_if_complete(session: Session, *, index: EmbeddingIndex) -> bool:
    """Publish a completed build as ready only after every queued source finished.

    A build is intentionally separate from activation: administrators must still
    inspect/evaluate the immutable candidate before it replaces the active
    retrieval index.
    """

    if index.status != EmbeddingIndexStatus.BUILDING:
        return index.status == EmbeddingIndexStatus.READY
    failed_jobs = session.scalar(
        select(func.count())
        .select_from(IngestionJob)
        .join(Document, Document.id == IngestionJob.document_id)
        .where(
            Document.status != DocumentStatus.DELETED,
            Document.status != DocumentStatus.FAILED,
            IngestionJob.status == IngestionJobStatus.FAILED,
        )
    )
    if failed_jobs:
        index.status = EmbeddingIndexStatus.FAILED
        index.evaluation_json = {
            "passed": False,
            "reason": "one_or_more_ingestion_jobs_failed",
        }
        session.flush()
        return False
    outstanding = session.scalar(
        select(func.count())
        .select_from(IngestionJob)
        .join(Document, Document.id == IngestionJob.document_id)
        .where(
            Document.status != DocumentStatus.DELETED,
            IngestionJob.status.in_({IngestionJobStatus.QUEUED, IngestionJobStatus.RUNNING}),
        )
    )
    if outstanding:
        return False
    expected = (
        session.scalar(
            select(func.count())
            .select_from(DocumentChunk)
            .join(Document, Document.id == DocumentChunk.document_id)
            .where(Document.status == DocumentStatus.READY)
        )
        or 0
    )
    actual = (
        session.scalar(
            select(func.count())
            .select_from(ChunkEmbedding)
            .where(ChunkEmbedding.embedding_index_id == index.id)
        )
        or 0
    )
    if actual != expected:
        index.status = EmbeddingIndexStatus.FAILED
        index.evaluation_json = {
            "passed": False,
            "reason": "embedding_count_mismatch",
            "source_chunk_count": expected,
            "embedding_count": actual,
        }
        session.flush()
        return False
    index.status = EmbeddingIndexStatus.READY
    index.evaluation_json = {
        "passed": True,
        "kind": "index_integrity",
        "source_chunk_count": expected,
        "embedding_count": actual,
        "ready_at": datetime.now(UTC).isoformat(),
    }
    session.flush()
    return True


def finalize_completed_embedding_indexes(session: Session) -> int:
    """Reconcile candidate indexes after durable ingestion commits.

    Ingestion normally finalizes the candidate index inline.  The worker also
    runs this small idempotent sweep so a process restart or transaction
    boundary cannot leave an otherwise complete migration stuck in
    ``building`` forever.
    """

    indexes = list(
        session.scalars(
            select(EmbeddingIndex).where(EmbeddingIndex.status == EmbeddingIndexStatus.BUILDING)
        )
    )
    finalized = 0
    for index in indexes:
        if mark_embedding_index_ready_if_complete(session, index=index):
            finalized += 1
    return finalized


def mark_embedding_index_failed(session: Session, *, index: EmbeddingIndex, reason: str) -> None:
    """Keep an older active index intact when its replacement build fails."""

    if index.status != EmbeddingIndexStatus.BUILDING:
        return
    index.status = EmbeddingIndexStatus.FAILED
    index.evaluation_json = {"passed": False, "reason": reason[:120]}
    session.flush()


def _profile_for_index(
    session: Session, index: EmbeddingIndex
) -> tuple[ModelProfile, ProviderConnection]:
    rows = session.execute(
        select(ModelProfile, ProviderConnection)
        .join(ProviderConnection, ProviderConnection.id == ModelProfile.provider_connection_id)
        .where(
            ModelProfile.role == ModelProfileRole.EMBEDDINGS,
            ModelProfile.provider_model_id == index.model,
            ModelProfile.is_enabled.is_(True),
            ProviderConnection.provider_type == index.provider,
        )
    ).first()
    if rows is None:
        raise ProviderConfigurationError("No enabled embedding profile matches the pending index")
    return rows[0], rows[1]


def _optional_string(value: object) -> str | None:
    return value if isinstance(value, str) and value.strip() else None


def _positive_int(value: object, default: int) -> int:
    return (
        value if isinstance(value, int) and not isinstance(value, bool) and value > 0 else default
    )


def _embedding_input_limit(profile_settings: dict[str, object], settings: Settings | None) -> int:
    """Bound input to the configured model window without trusting profile JSON."""

    active_settings = settings or get_settings()
    configured = _positive_int(
        profile_settings.get("max_input_length"), active_settings.local_embedding_max_input_tokens
    )
    return min(configured, 32_768)
