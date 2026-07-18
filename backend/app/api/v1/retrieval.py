from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.api.dependencies import require_roles
from app.db.session import get_db
from app.knowledge_bases.service import KnowledgeBaseAccessError, ensure_space_access
from app.models.user import User, UserRole
from app.rag.retrieval import hybrid_retrieve
from app.rag.types import RetrievalScope
from app.schemas.documents import RetrievalTestRequest, RetrievalTestResponse, RetrievalTestResult

router = APIRouter(prefix="/retrieval", tags=["retrieval"])
_staff_only = require_roles(UserRole.ADMIN, UserRole.MODERATOR)
StaffOnly = Annotated[User, Depends(_staff_only)]
DbSession = Annotated[Session, Depends(get_db)]


@router.post("/test", response_model=RetrievalTestResponse)
def retrieval_test(
    payload: RetrievalTestRequest,
    current_user: StaffOnly,
    session: DbSession,
) -> RetrievalTestResponse:
    try:
        ensure_space_access(
            session,
            knowledge_base_id=payload.knowledge_base_id,
            user=current_user,
            require_published=False,
        )
    except (KnowledgeBaseAccessError, LookupError) as error:
        raise HTTPException(status_code=403, detail="Knowledge base is not available") from error
    # The baseline remains useful before an embedding provider is configured:
    # lexical FTS runs, while dense retrieval is enabled only with a validated
    # active embedding index and matching query embedding.
    results = hybrid_retrieve(
        session,
        payload.query,
        query_embedding=None,
        embedding_index_id=None,
        result_limit=payload.top_k,
        scope=RetrievalScope(knowledge_base_ids=frozenset({payload.knowledge_base_id})),
    )
    return RetrievalTestResponse(
        index_version=payload.index_version,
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
            )
            for position, result in enumerate(results, start=1)
        ],
    )
