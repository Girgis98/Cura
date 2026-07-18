"""Stable HTTP schemas for published spaces and review-gated user requests."""

from __future__ import annotations

from datetime import datetime
from typing import Annotated

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator, model_validator

from app.models.enums import (
    DocumentStatus,
    KnowledgeBaseRequestState,
    KnowledgeBaseStatus,
    KnowledgeBaseVisibility,
)


class SpaceIngestionSettings(BaseModel):
    model_config = ConfigDict(extra="forbid")

    chunk_size_tokens: int = Field(default=400, ge=100, le=1_600)
    chunk_overlap_tokens: int = Field(default=60, ge=0, le=400)
    minimum_chunk_tokens: int = Field(default=40, ge=20, le=400)

    @field_validator("chunk_overlap_tokens")
    @classmethod
    def overlap_must_be_smaller_than_chunk(cls, value: int, info: object) -> int:
        data = getattr(info, "data", {})
        chunk_size = data.get("chunk_size_tokens", 400)
        if isinstance(chunk_size, int) and value >= chunk_size:
            raise ValueError("chunk_overlap_tokens must be smaller than chunk_size_tokens")
        return value


class SpaceRetrievalSettings(BaseModel):
    model_config = ConfigDict(extra="forbid")

    dense_top_k: int = Field(default=20, ge=1, le=50)
    lexical_top_k: int = Field(default=20, ge=1, le=50)
    result_limit: int = Field(default=6, ge=1, le=12)


class KnowledgeBaseCreate(BaseModel):
    name: Annotated[str, Field(min_length=1, max_length=200)]
    description: Annotated[str, Field(max_length=4_000)] = ""
    visibility: KnowledgeBaseVisibility = KnowledgeBaseVisibility.RESTRICTED
    access_rules: dict[str, object] = Field(default_factory=dict)
    ingestion_settings: SpaceIngestionSettings = Field(default_factory=SpaceIngestionSettings)
    retrieval_settings: SpaceRetrievalSettings = Field(default_factory=SpaceRetrievalSettings)

    @field_validator("name", "description")
    @classmethod
    def normalize_text(cls, value: str) -> str:
        return " ".join(value.split())


class KnowledgeBasePatch(BaseModel):
    name: Annotated[str | None, Field(min_length=1, max_length=200)] = None
    description: Annotated[str | None, Field(max_length=4_000)] = None
    visibility: KnowledgeBaseVisibility | None = None
    access_rules: dict[str, object] | None = None
    ingestion_settings: SpaceIngestionSettings | None = None
    retrieval_settings: SpaceRetrievalSettings | None = None

    @field_validator("name", "description")
    @classmethod
    def normalize_optional_text(cls, value: str | None) -> str | None:
        return " ".join(value.split()) if value is not None else None


class KnowledgeBaseMembershipInput(BaseModel):
    user_id: Annotated[str | None, Field(min_length=1, max_length=36)] = None
    email: EmailStr | None = None

    @model_validator(mode="after")
    def require_one_user_reference(self) -> KnowledgeBaseMembershipInput:
        if bool(self.user_id) == bool(self.email):
            raise ValueError("Provide exactly one of user_id or email")
        return self


class KnowledgeBaseMembershipPublic(BaseModel):
    id: str
    user_id: str
    email: EmailStr
    display_name: str
    created_by: str | None = None
    created_at: datetime


class KnowledgeBaseMembershipListResponse(BaseModel):
    items: list[KnowledgeBaseMembershipPublic]


class KnowledgeBasePublic(BaseModel):
    id: str
    name: str
    description: str
    visibility: KnowledgeBaseVisibility
    status: KnowledgeBaseStatus
    owner_id: str | None = None
    ingestion_settings: SpaceIngestionSettings
    retrieval_settings: SpaceRetrievalSettings
    published_at: datetime | None = None
    created_at: datetime
    updated_at: datetime


class KnowledgeBaseResponse(BaseModel):
    knowledge_base: KnowledgeBasePublic


class KnowledgeBaseListResponse(BaseModel):
    items: list[KnowledgeBasePublic]


class PendingRequestDocumentPublic(BaseModel):
    id: str
    title: str
    filename: str
    mime_type: str
    checksum: str
    status: DocumentStatus
    injection_risk_score: int
    failure_reason: str | None = None
    created_at: datetime


class PendingRequestDocumentPreview(BaseModel):
    """Bounded, parsed review material for a pending request attachment."""

    document: PendingRequestDocumentPublic
    extracted_text: str
    page_count: int
    parser_name: str
    parser_version: str | None = None


class KnowledgeBaseRequestCreate(BaseModel):
    name: Annotated[str, Field(min_length=1, max_length=200)]
    description: Annotated[str, Field(max_length=4_000)] = ""
    requested_visibility: KnowledgeBaseVisibility = KnowledgeBaseVisibility.PRIVATE
    access_preferences: dict[str, object] = Field(default_factory=dict)

    @field_validator("name", "description")
    @classmethod
    def normalize_text(cls, value: str) -> str:
        return " ".join(value.split())

    @field_validator("requested_visibility")
    @classmethod
    def personal_requests_cannot_be_public(
        cls, value: KnowledgeBaseVisibility
    ) -> KnowledgeBaseVisibility:
        if value == KnowledgeBaseVisibility.PUBLIC:
            raise ValueError("Personal knowledge-base requests must be private or restricted")
        return value


class KnowledgeBaseRequestPatch(BaseModel):
    name: Annotated[str | None, Field(min_length=1, max_length=200)] = None
    description: Annotated[str | None, Field(max_length=4_000)] = None
    requested_visibility: KnowledgeBaseVisibility | None = None
    access_preferences: dict[str, object] | None = None

    @field_validator("name", "description")
    @classmethod
    def normalize_optional_text(cls, value: str | None) -> str | None:
        return " ".join(value.split()) if value is not None else None

    @field_validator("requested_visibility")
    @classmethod
    def personal_request_patch_cannot_be_public(
        cls, value: KnowledgeBaseVisibility | None
    ) -> KnowledgeBaseVisibility | None:
        if value == KnowledgeBaseVisibility.PUBLIC:
            raise ValueError("Personal knowledge-base requests must be private or restricted")
        return value


class KnowledgeBaseRequestAction(BaseModel):
    reason: Annotated[str | None, Field(max_length=2_000)] = None

    @field_validator("reason")
    @classmethod
    def normalize_reason(cls, value: str | None) -> str | None:
        return " ".join(value.split()) if value else None


class KnowledgeBaseRequestEventPublic(BaseModel):
    id: str
    previous_state: KnowledgeBaseRequestState | None = None
    new_state: KnowledgeBaseRequestState
    actor_type: str
    reason: str | None = None
    created_at: datetime


class KnowledgeBaseRequestPublic(BaseModel):
    id: str
    name: str
    description: str
    requested_visibility: KnowledgeBaseVisibility
    state: KnowledgeBaseRequestState
    requester_id: str
    reviewer_id: str | None = None
    review_reason: str | None = None
    knowledge_base_id: str | None = None
    validation: dict[str, object] = Field(default_factory=dict)
    submitted_at: datetime | None = None
    reviewed_at: datetime | None = None
    created_at: datetime
    updated_at: datetime


class KnowledgeBaseRequestDetail(KnowledgeBaseRequestPublic):
    documents: list[PendingRequestDocumentPublic] = Field(default_factory=list)
    events: list[KnowledgeBaseRequestEventPublic] = Field(default_factory=list)


class KnowledgeBaseRequestResponse(BaseModel):
    request: KnowledgeBaseRequestDetail


class KnowledgeBaseRequestListResponse(BaseModel):
    items: list[KnowledgeBaseRequestPublic]


class KnowledgeBaseReviewCapabilities(BaseModel):
    """Review actions the authenticated principal may perform in this deployment."""

    can_approve: bool
    can_retry_processing: bool
