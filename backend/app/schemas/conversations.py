from __future__ import annotations

from datetime import datetime
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, field_validator

NonEmptyContent = Annotated[str, Field(min_length=1, max_length=12_000)]


class ConversationCreateRequest(BaseModel):
    """A new conversation is always bound to one server-authorized space."""

    knowledge_base_id: Annotated[str, Field(min_length=1, max_length=36)]


class ConversationAgentPublic(BaseModel):
    id: str
    display_name: str


class ConversationPublic(BaseModel):
    id: str
    knowledge_base_id: str
    state: str
    assigned_agent: ConversationAgentPublic | None = None
    handoff_reason: str | None = None
    safety_level: str | None = None
    runtime_configuration_version: int | None = None
    version: int
    created_at: datetime
    updated_at: datetime
    closed_at: datetime | None = None


class SafetyOutcomePublic(BaseModel):
    category: str | None = None
    urgency: str = "none"
    escalation_recommended: bool = False
    user_message: str | None = None


class CitationPublic(BaseModel):
    id: str
    chunk_id: str
    document_id: str
    document_title: str
    document_version: int
    page_number: int | None = None
    page_end: int | None = None
    section_title: str | None = None
    excerpt: str


class MessagePublic(BaseModel):
    id: str
    conversation_id: str
    sender_type: str
    sender_name: str | None = None
    content: str
    status: str
    citations: list[CitationPublic] = Field(default_factory=list)
    evidence_label: str | None = None
    response_kind: str | None = None
    insufficient_evidence: bool = False
    safety: SafetyOutcomePublic | None = None
    provider: str | None = None
    requested_model: str | None = None
    actual_model: str | None = None
    runtime_configuration_version: int | None = None
    retrieval_index_version: int | None = None
    trace_id: str | None = None
    created_at: datetime


class ConversationCreateResponse(BaseModel):
    conversation: ConversationPublic


class ConversationListResponse(BaseModel):
    items: list[ConversationPublic]


class ConversationDetailResponse(BaseModel):
    conversation: ConversationPublic


class ConversationMessagesResponse(BaseModel):
    conversation: ConversationPublic
    items: list[MessagePublic]
    next_cursor: str | None = None


class MessageCreateRequest(BaseModel):
    content: NonEmptyContent

    @field_validator("content")
    @classmethod
    def normalize_content(cls, value: str) -> str:
        normalized = " ".join(value.split())
        if not normalized:
            raise ValueError("Message content is required")
        return normalized


class StopGenerationRequest(BaseModel):
    assistant_message_id: str


class StopGenerationResponse(BaseModel):
    assistant_message_id: str
    status: str = "cancellation_requested"


class HandoffRequest(BaseModel):
    reason: Annotated[str | None, Field(max_length=500)] = None

    @field_validator("reason")
    @classmethod
    def normalize_reason(cls, value: str | None) -> str | None:
        return " ".join(value.split()) if value else None


class HandoffEventPublic(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    conversation_id: str
    previous_state: str | None = None
    new_state: str
    actor_id: str | None = None
    actor_type: str
    reason: str | None = None
    version: int
    created_at: datetime


class HandoffResponse(BaseModel):
    conversation: ConversationPublic
    handoff_event: HandoffEventPublic


class AgentClaimRequest(BaseModel):
    expected_version: Annotated[int, Field(ge=1)]


class AgentMessageCreateRequest(BaseModel):
    content: NonEmptyContent

    @field_validator("content")
    @classmethod
    def normalize_content(cls, value: str) -> str:
        normalized = " ".join(value.split())
        if not normalized:
            raise ValueError("Message content is required")
        return normalized


class InternalNoteCreateRequest(AgentMessageCreateRequest):
    pass


class StateTransitionRequest(BaseModel):
    expected_version: Annotated[int, Field(ge=1)]


class ConversationWithEventResponse(BaseModel):
    conversation: ConversationPublic
    handoff_event: HandoffEventPublic


class QueueItemPublic(BaseModel):
    conversation: ConversationPublic
    user_display_name: str
    waiting_since: datetime
    last_message_preview: str | None = None
    risk_category: str | None = None


class AgentQueueResponse(BaseModel):
    items: list[QueueItemPublic]
    next_cursor: str | None = None
