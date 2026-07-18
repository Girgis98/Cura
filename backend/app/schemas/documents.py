from __future__ import annotations

from datetime import datetime
from typing import Annotated

from pydantic import BaseModel, Field, field_validator


class DocumentPublic(BaseModel):
    id: str
    # Deprecated scalar retained for older clients; use knowledge_base_ids.
    knowledge_base_id: str | None = None
    knowledge_base_ids: list[str] = Field(default_factory=list)
    title: str
    filename: str
    version: int
    checksum: str
    status: str
    mime_type: str
    page_count: int | None = None
    chunk_count: int | None = None
    parser_name: str | None = None
    embedding_index_version: int | None = None
    indexed_at: datetime | None = None
    failure_reason: str | None = None
    created_at: datetime


class DocumentResponse(BaseModel):
    document: DocumentPublic


class DocumentAssignmentRequest(BaseModel):
    knowledge_base_id: Annotated[str, Field(min_length=1, max_length=36)]


class DocumentListResponse(BaseModel):
    items: list[DocumentPublic]
    next_cursor: str | None = None


class DocumentChunkPreview(BaseModel):
    id: str
    page_number: int | None = None
    page_end: int | None = None
    section_title: str | None = None
    chunk_index: int
    content: str
    token_count: int


class DocumentPreviewResponse(BaseModel):
    document: DocumentPublic
    extracted_text: str
    chunks: list[DocumentChunkPreview]


class RetrievalTestRequest(BaseModel):
    knowledge_base_id: Annotated[str, Field(min_length=1, max_length=36)]
    query: Annotated[str, Field(min_length=1, max_length=4_000)]
    index_version: Annotated[int | None, Field(ge=1)] = None
    top_k: Annotated[int, Field(default=5, ge=1, le=20)] = 5

    @field_validator("query")
    @classmethod
    def normalize_query(cls, value: str) -> str:
        normalized = " ".join(value.split())
        if not normalized:
            raise ValueError("Query is required")
        return normalized


class RetrievalTestResult(BaseModel):
    chunk_id: str
    rank: int
    document_title: str
    document_version: int
    page_number: int | None = None
    section_title: str | None = None
    excerpt: str
    dense_rank: int | None = None
    lexical_rank: int | None = None
    reranker_rank: int | None = None
    dense_score: float | None = None
    lexical_score: float | None = None
    fusion_score: float | None = None
    reranker_score: float | None = None


class RetrievalStageDiagnostics(BaseModel):
    enabled: bool
    candidate_count: int
    returned_count: int
    top_k: int | None = None
    index_version: int | None = None
    provider: str | None = None
    model: str | None = None
    skipped_reason: str | None = None


class RetrievalTestResponse(BaseModel):
    items: list[RetrievalTestResult]
    index_version: int | None = None
    dense: RetrievalStageDiagnostics
    lexical: RetrievalStageDiagnostics
    fusion: RetrievalStageDiagnostics
    reranking: RetrievalStageDiagnostics
