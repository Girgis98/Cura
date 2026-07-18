from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.dependencies import require_roles
from app.db.session import get_db
from app.knowledge_bases.service import KnowledgeBaseAccessError, ensure_space_access
from app.knowledge_bases.settings import retrieval_settings
from app.models.domain import EmbeddingIndex, ModelProfile, ProviderConnection
from app.models.user import User, UserRole
from app.providers.service import current_runtime_configuration
from app.rag.retrieval import (
    embedding_index_is_ready,
    get_active_embedding_index,
    hybrid_retrieve_with_diagnostics,
)
from app.rag.types import RetrievalScope
from app.schemas.documents import (
    RetrievalStageDiagnostics,
    RetrievalTestRequest,
    RetrievalTestResponse,
    RetrievalTestResult,
)

router = APIRouter(prefix="/retrieval", tags=["retrieval"])
_staff_only = require_roles(UserRole.ADMIN, UserRole.MODERATOR)
StaffOnly = Annotated[User, Depends(_staff_only)]
DbSession = Annotated[Session, Depends(get_db)]


@router.post("/test", response_model=RetrievalTestResponse)
async def retrieval_test(
    payload: RetrievalTestRequest,
    current_user: StaffOnly,
    session: DbSession,
) -> RetrievalTestResponse:
    try:
        space = ensure_space_access(
            session,
            knowledge_base_id=payload.knowledge_base_id,
            user=current_user,
            require_published=False,
        )
    except (KnowledgeBaseAccessError, LookupError) as error:
        raise HTTPException(status_code=403, detail="Knowledge base is not available") from error
    space_retrieval_settings = retrieval_settings(space)
    selected_index = (
        get_active_embedding_index(session)
        if payload.index_version is None
        else session.scalar(
            select(EmbeddingIndex).where(EmbeddingIndex.version == payload.index_version)
        )
    )
    if payload.index_version is not None and selected_index is None:
        raise HTTPException(status_code=404, detail="Embedding index version not found")
    if selected_index is not None and not embedding_index_is_ready(selected_index):
        raise HTTPException(status_code=409, detail="Embedding index is not ready for retrieval")

    runtime = current_runtime_configuration(session)
    query_embedding: list[float] | None = None
    embedding_index_id: str | None = None
    if runtime is not None and selected_index is not None:
        # Keep provider resolution and query-prefix handling identical to the
        # patient RAG path; this endpoint only adds operator diagnostics.
        from app.rag.workflow import _embed_query

        query_embedding, _, embedding_index_id = await _embed_query(
            session=session,
            query=payload.query,
            runtime=runtime,
            embedding_index=selected_index,
        )

    diagnostics = hybrid_retrieve_with_diagnostics(
        session,
        payload.query,
        query_embedding=query_embedding,
        embedding_index_id=embedding_index_id,
        dense_top_k=space_retrieval_settings.dense_top_k,
        lexical_top_k=space_retrieval_settings.lexical_top_k,
        result_limit=payload.top_k,
        scope=RetrievalScope(knowledge_base_ids=frozenset({payload.knowledge_base_id})),
    )

    embedding_profile = (
        session.get(ModelProfile, runtime.embedding_profile_id)
        if runtime is not None and runtime.embedding_profile_id is not None
        else None
    )
    embedding_connection = (
        session.get(ProviderConnection, embedding_profile.provider_connection_id)
        if embedding_profile is not None
        else None
    )
    dense_skip_reason: str | None = None
    if selected_index is None:
        dense_skip_reason = "no_embedding_index"
    elif runtime is None:
        dense_skip_reason = "no_active_runtime_configuration"
    elif runtime.embedding_profile_id is None:
        dense_skip_reason = "no_embedding_profile"
    elif query_embedding is None:
        dense_skip_reason = "embedding_provider_unavailable_or_mismatched"

    reranked = diagnostics.fused
    reranking_skipped = True
    reranker_profile = None
    reranker_connection = None
    if runtime is not None and diagnostics.fused:
        reranker_profile = (
            session.get(ModelProfile, runtime.reranking_profile_id)
            if runtime.reranking_profile_id is not None
            else None
        )
        reranker_connection = (
            session.get(ProviderConnection, reranker_profile.provider_connection_id)
            if reranker_profile is not None
            else None
        )
        from app.rag.workflow import _rerank_candidates

        reranked, reranking_skipped = await _rerank_candidates(
            session=session,
            runtime=runtime,
            query=payload.query,
            candidates=diagnostics.fused,
        )

    reranking_reason = None
    if reranking_skipped:
        if runtime is None or runtime.reranking_profile_id is None:
            reranking_reason = "not_configured"
        elif reranker_profile is None:
            reranking_reason = "profile_missing"
        elif not reranker_profile.is_enabled:
            reranking_reason = "disabled_by_administrator"
        else:
            reranking_reason = "provider_unavailable_or_unsupported"
    index_version = selected_index.version if selected_index is not None else None
    return RetrievalTestResponse(
        index_version=index_version,
        items=[
            RetrievalTestResult(
                chunk_id=result.chunk_id,
                rank=position,
                document_title=result.document_title,
                document_version=result.document_version,
                page_number=result.page_number,
                section_title=result.section_title,
                excerpt=" ".join(result.content.split())[:900],
                dense_rank=result.dense_rank,
                lexical_rank=result.lexical_rank,
                reranker_rank=result.reranker_rank,
                dense_score=result.dense_score,
                lexical_score=result.lexical_score,
                fusion_score=result.rrf_score,
                reranker_score=result.reranker_score,
            )
            for position, result in enumerate(reranked, start=1)
        ],
        dense=RetrievalStageDiagnostics(
            enabled=query_embedding is not None,
            candidate_count=len(diagnostics.dense),
            returned_count=len(diagnostics.dense),
            top_k=space_retrieval_settings.dense_top_k,
            index_version=index_version,
            provider=embedding_connection.provider_type if embedding_connection else None,
            model=embedding_profile.provider_model_id if embedding_profile else None,
            skipped_reason=dense_skip_reason,
        ),
        lexical=RetrievalStageDiagnostics(
            enabled=True,
            candidate_count=len(diagnostics.lexical),
            returned_count=len(diagnostics.lexical),
            top_k=space_retrieval_settings.lexical_top_k,
        ),
        fusion=RetrievalStageDiagnostics(
            enabled=True,
            candidate_count=len(diagnostics.dense) + len(diagnostics.lexical),
            returned_count=len(diagnostics.fused),
            top_k=payload.top_k,
        ),
        reranking=RetrievalStageDiagnostics(
            enabled=not reranking_skipped,
            candidate_count=len(diagnostics.fused),
            returned_count=len(reranked),
            top_k=len(reranked),
            provider=reranker_connection.provider_type if reranker_connection else None,
            model=reranker_profile.provider_model_id if reranker_profile else None,
            skipped_reason=reranking_reason,
        ),
    )
