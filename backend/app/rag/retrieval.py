from __future__ import annotations

import re
from collections import defaultdict
from collections.abc import Mapping
from dataclasses import dataclass, replace
from typing import Any, cast

from sqlalchemy import bindparam, select, text
from sqlalchemy.orm import Session
from sqlalchemy.sql.elements import BindParameter, TextClause

from app.models.domain import EmbeddingIndex
from app.models.enums import DocumentStatus, EmbeddingIndexStatus
from app.observability import application_stage_span
from app.rag.fusion import deduplicate_candidates, reciprocal_rank_fusion
from app.rag.types import RetrievalScope, RetrievedChunk

_LEXICAL_FILLER_WORDS = frozenset(
    {
        "a",
        "an",
        "and",
        "are",
        "can",
        "do",
        "does",
        "for",
        "how",
        "i",
        "is",
        "it",
        "me",
        "of",
        "should",
        "the",
        "to",
        "what",
        "with",
    }
)


@dataclass(frozen=True, slots=True)
class HybridRetrievalDiagnostics:
    """Candidate lists at each deterministic retrieval stage."""

    dense: list[RetrievedChunk]
    lexical: list[RetrievedChunk]
    fused: list[RetrievedChunk]


def merge_hybrid_results(
    result_sets: list[list[RetrievedChunk]],
    *,
    limit: int = 15,
    rrf_k: int = 60,
) -> list[RetrievedChunk]:
    """Merge per-query hybrid results by summed RRF score.

    Each list is already the dense/lexical fusion for one independently
    planned query. A chunk supported by several query formulations therefore
    accumulates evidence instead of being counted only once. Exact and near
    duplicates are removed after scoring so the final context remains diverse.
    """

    if limit < 1 or rrf_k < 1:
        return []
    candidates: dict[str, RetrievedChunk] = {}
    scores: defaultdict[str, float] = defaultdict(float)
    for results in result_sets:
        for rank, candidate in enumerate(results, start=1):
            candidates.setdefault(candidate.chunk_id, candidate)
            contribution = candidate.rrf_score or (1 / (rrf_k + rank))
            scores[candidate.chunk_id] += contribution
    ranked = sorted(
        (
            replace(candidate, rrf_score=scores[chunk_id])
            for chunk_id, candidate in candidates.items()
        ),
        key=lambda candidate: (-candidate.rrf_score, candidate.chunk_id),
    )
    return deduplicate_candidates(ranked, limit=limit)


def get_active_embedding_index(session: Session) -> EmbeddingIndex | None:
    return session.scalar(
        select(EmbeddingIndex).where(EmbeddingIndex.status == EmbeddingIndexStatus.ACTIVE)
    )


def _candidate_from_row(
    mapping: Mapping[str, Any],
    *,
    dense_score: float | None = None,
    lexical_score: float | None = None,
) -> RetrievedChunk:
    return RetrievedChunk(
        chunk_id=str(mapping["chunk_id"]),
        document_id=str(mapping["document_id"]),
        document_title=str(mapping["document_title"]),
        document_version=int(mapping["document_version"]),
        content=str(mapping["content"]),
        content_checksum=str(mapping["content_checksum"]),
        page_number=mapping["page_number"],
        page_end=mapping["page_end"],
        section_title=mapping["section_title"],
        dense_score=dense_score,
        lexical_score=lexical_score,
    )


def _scoped_statement(
    sql_template: str,
    scope: RetrievalScope | None,
) -> tuple[TextClause, dict[str, object]]:
    """Apply only fixed, parameterized scope clauses to a SQL template.

    ``sql_template`` owns the ``/* retrieval_scope */`` marker.  Values from a
    scope are never interpolated into SQL; SQLAlchemy expands each bounded
    allow-list into individually bound parameters.
    """

    effective_scope = scope or RetrievalScope()
    clauses: list[str] = []
    parameters: dict[str, object] = {}
    bindings: list[BindParameter[Any]] = []

    if effective_scope.denies_all:
        clauses.append("AND FALSE")
    else:
        dimensions: tuple[tuple[str, str, tuple[str | int, ...] | None], ...] = (
            (
                "scope_collections",
                "d.collection",
                _scope_values(effective_scope.collections),
            ),
            (
                "scope_knowledge_base_ids",
                "dka_scope.knowledge_base_id",
                _scope_values(effective_scope.knowledge_base_ids),
            ),
            (
                "scope_languages",
                "d.language",
                _scope_values(effective_scope.languages),
            ),
            (
                "scope_access_policies",
                "d.access_policy",
                _scope_values(effective_scope.access_policies),
            ),
            (
                "scope_document_versions",
                "d.version",
                _scope_values(effective_scope.document_versions),
            ),
        )
        for parameter_name, column_name, values in dimensions:
            if values is None:
                continue
            if parameter_name == "scope_knowledge_base_ids":
                clauses.append(
                    "AND ("
                    f"d.knowledge_base_id IN :{parameter_name} "
                    "OR EXISTS ("
                    "SELECT 1 FROM document_knowledge_base_assignments AS dka_scope "
                    "WHERE dka_scope.document_id = d.id "
                    f"AND {column_name} IN :{parameter_name}"
                    ")"
                    ")"
                )
            else:
                clauses.append(f"AND {column_name} IN :{parameter_name}")
            parameters[parameter_name] = values
            bindings.append(bindparam(parameter_name, expanding=True))

    scoped_sql = sql_template.replace("/* retrieval_scope */", "\n          ".join(clauses))
    statement = text(scoped_sql)
    if bindings:
        statement = statement.bindparams(*bindings)
    return statement, parameters


def _scope_values(values: frozenset[str] | frozenset[int] | None) -> tuple[str | int, ...] | None:
    """Return deterministic bind values without permitting empty ``IN`` lists."""

    if values is None:
        return None
    return tuple(sorted(values))


def lexical_retrieve(
    session: Session,
    query: str,
    *,
    top_k: int = 20,
    scope: RetrievalScope | None = None,
) -> list[RetrievedChunk]:
    """PostgreSQL FTS over active, ready knowledge-base documents."""

    statement, scope_parameters = _scoped_statement(
        """
        SELECT c.id AS chunk_id, c.document_id, d.title AS document_title,
               d.version AS document_version, c.content, c.content_checksum,
               c.page_number, c.page_end, c.section_title,
               ts_rank_cd(c.search_vector, websearch_to_tsquery('simple', :query)) AS score
        FROM document_chunks AS c
        JOIN documents AS d ON d.id = c.document_id
        WHERE d.status = 'ready'
          AND (
                EXISTS (
                    SELECT 1
                    FROM document_knowledge_base_assignments AS dka
                    JOIN knowledge_bases AS kb ON kb.id = dka.knowledge_base_id
                    WHERE dka.document_id = d.id
                      AND kb.status = 'published'
                )
                OR (
                    d.knowledge_base_id IS NOT NULL
                    AND EXISTS (
                        SELECT 1 FROM knowledge_bases AS kb_legacy
                        WHERE kb_legacy.id = d.knowledge_base_id
                          AND kb_legacy.status = 'published'
                    )
                )
          )
          AND c.search_vector @@ websearch_to_tsquery('simple', :query)
          /* retrieval_scope */
        ORDER BY score DESC, c.id
        LIMIT :top_k
        """,
        scope,
    )
    with application_stage_span("retrieval.lexical") as span:
        lexical_query = _lexical_query(query)
        parameters = {"query": lexical_query, "top_k": top_k, **scope_parameters}
        rows = session.execute(statement, parameters).all()
        if not rows:
            # Natural-language questions often contain several words that are
            # absent from the source chunk (for example, "meets" or
            # "according to"). PostgreSQL's default web-search semantics are
            # conjunctive, so retry once with a bounded disjunction rather than
            # returning an empty lexical result and discarding useful evidence.
            fallback_query = _lexical_or_query(lexical_query)
            if fallback_query and fallback_query != lexical_query:
                parameters["query"] = fallback_query
                rows = session.execute(statement, parameters).all()
        candidates = [
            _candidate_from_row(
                cast(Mapping[str, Any], row._mapping),
                lexical_score=float(row._mapping["score"]),
            )
            for row in rows
        ]
        span.set_attributes({"cura.candidate_count": len(candidates)})
        span.set_outcome("success")
        return candidates


def dense_retrieve(
    session: Session,
    embedding: list[float],
    *,
    embedding_index_id: str,
    top_k: int = 20,
    scope: RetrievalScope | None = None,
) -> list[RetrievedChunk]:
    """Exact pgvector cosine retrieval scoped to one immutable index version."""

    vector_literal = "[" + ",".join(format(value, ".12g") for value in embedding) + "]"
    statement, scope_parameters = _scoped_statement(
        """
        SELECT c.id AS chunk_id, c.document_id, d.title AS document_title,
               d.version AS document_version, c.content, c.content_checksum,
               c.page_number, c.page_end, c.section_title,
               (1 - (e.embedding <=> CAST(:embedding AS vector))) AS score
        FROM chunk_embeddings AS e
        JOIN document_chunks AS c ON c.id = e.chunk_id
        JOIN documents AS d ON d.id = c.document_id
        WHERE e.embedding_index_id = :embedding_index_id
          AND d.status = 'ready'
          AND (
                EXISTS (
                    SELECT 1
                    FROM document_knowledge_base_assignments AS dka
                    JOIN knowledge_bases AS kb ON kb.id = dka.knowledge_base_id
                    WHERE dka.document_id = d.id
                      AND kb.status = 'published'
                )
                OR (
                    d.knowledge_base_id IS NOT NULL
                    AND EXISTS (
                        SELECT 1 FROM knowledge_bases AS kb_legacy
                        WHERE kb_legacy.id = d.knowledge_base_id
                          AND kb_legacy.status = 'published'
                    )
                )
          )
          /* retrieval_scope */
        ORDER BY e.embedding <=> CAST(:embedding AS vector), c.id
        LIMIT :top_k
        """,
        scope,
    )
    with application_stage_span(
        "retrieval.dense", attributes={"cura.selected_chunk_count": top_k}
    ) as span:
        rows = session.execute(
            statement,
            {
                "embedding": vector_literal,
                "embedding_index_id": embedding_index_id,
                "top_k": top_k,
                **scope_parameters,
            },
        ).all()
        candidates = [
            _candidate_from_row(
                cast(Mapping[str, Any], row._mapping),
                dense_score=float(row._mapping["score"]),
            )
            for row in rows
        ]
        span.set_attributes({"cura.candidate_count": len(candidates)})
        span.set_outcome("success")
        return candidates


def hybrid_retrieve(
    session: Session,
    query: str,
    *,
    query_embedding: list[float] | None,
    embedding_index_id: str | None,
    dense_top_k: int = 20,
    lexical_top_k: int = 20,
    result_limit: int = 6,
    scope: RetrievalScope | None = None,
) -> list[RetrievedChunk]:
    """Dense + lexical retrieval, RRF, and bounded source-aware deduplication."""

    return hybrid_retrieve_with_diagnostics(
        session,
        query,
        query_embedding=query_embedding,
        embedding_index_id=embedding_index_id,
        dense_top_k=dense_top_k,
        lexical_top_k=lexical_top_k,
        result_limit=result_limit,
        scope=scope,
    ).fused


def hybrid_retrieve_with_diagnostics(
    session: Session,
    query: str,
    *,
    query_embedding: list[float] | None,
    embedding_index_id: str | None,
    dense_top_k: int = 20,
    lexical_top_k: int = 20,
    result_limit: int = 6,
    scope: RetrievalScope | None = None,
) -> HybridRetrievalDiagnostics:
    """Run hybrid retrieval while retaining each stage for operator inspection."""

    lexical = lexical_retrieve(session, query, top_k=lexical_top_k, scope=scope)
    dense = (
        dense_retrieve(
            session,
            query_embedding,
            embedding_index_id=embedding_index_id,
            top_k=dense_top_k,
            scope=scope,
        )
        if query_embedding is not None and embedding_index_id is not None
        else []
    )
    with application_stage_span(
        "retrieval.fusion",
        attributes={"cura.candidate_count": len(dense) + len(lexical)},
    ) as span:
        fused = deduplicate_candidates(
            reciprocal_rank_fusion(dense, lexical),
            limit=result_limit,
        )
        span.set_attributes({"cura.selected_chunk_count": len(fused)})
        span.set_outcome("success")
        return HybridRetrievalDiagnostics(dense=dense, lexical=lexical, fused=fused)


def embedding_index_is_ready(index: EmbeddingIndex) -> bool:
    return index.status in {EmbeddingIndexStatus.READY, EmbeddingIndexStatus.ACTIVE}


def document_is_retrievable(status: DocumentStatus) -> bool:
    return status == DocumentStatus.READY


def _lexical_query(query: str) -> str:
    """Remove conversational filler before PostgreSQL's exact lexical match.

    The source index uses the `simple` configuration to retain abbreviations and
    medical terminology, so it does not remove ordinary English stop words for
    us. Query rewrite is deliberately small and deterministic.
    """

    words = [
        word
        for word in query.replace("?", " ").split()
        if word.casefold() not in _LEXICAL_FILLER_WORDS
    ]
    return " ".join(words[:20]) or query


def _lexical_or_query(query: str) -> str:
    """Build a safe, bounded OR fallback for conversational lexical queries."""

    words = re.findall(r"[^\W_]+(?:[-'][^\W_]+)*", query, flags=re.UNICODE)
    if not words:
        return ""
    return " OR ".join(f'"{word}"' for word in words[:20])
