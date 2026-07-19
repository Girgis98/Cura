"""Admin LLM playground request/response schemas."""

from __future__ import annotations

from typing import Annotated

from pydantic import BaseModel, Field


class PlaygroundConversationCreateRequest(BaseModel):
    system_prompt: Annotated[str, Field(default="", max_length=100_000)] = ""
    provider_connection_id: Annotated[str | None, Field(default=None, max_length=36)] = None
    provider_model_id: Annotated[str | None, Field(default=None, max_length=255)] = None


class PlaygroundConversationUpdateRequest(BaseModel):
    system_prompt: Annotated[str | None, Field(default=None, max_length=100_000)] = None
    provider_connection_id: Annotated[str | None, Field(default=None, max_length=36)] = None
    provider_model_id: Annotated[str | None, Field(default=None, max_length=255)] = None


class PlaygroundMessageCreateRequest(BaseModel):
    content: Annotated[str, Field(min_length=1, max_length=100_000)]
    continue_conversation: bool = True


class PlaygroundPreviewRequest(BaseModel):
    content: Annotated[str, Field(min_length=1, max_length=100_000)]


class PlaygroundRequestContextPublic(BaseModel):
    messages: list[dict[str, str]]
    estimated_input_tokens: int
    context_window_tokens: int
    reserved_output_tokens: int
    summarization_performed: bool
    summarized_message_count: int
    conversation_summary: str | None = None
    tokens_are_estimated: bool
    context_utilization: float
    summary_version: int
    included_message_count: int
    raw_message_count: int
    context_window_source: str


class PlaygroundConversationPublic(BaseModel):
    id: str
    conversation_type: str
    state: str
    system_prompt: str | None = None
    memory_summary: str | None = None
    memory_summary_version: int = 0
    memory_summarized_through_message_id: str | None = None
    provider_connection_id: str | None = None
    provider_model_id: str | None = None
    version: int
    created_at: str | None = None
    updated_at: str | None = None


class PlaygroundMessagePublic(BaseModel):
    id: str
    conversation_id: str
    sender_type: str
    content: str
    status: str
    provider: str | None = None
    requested_model: str | None = None
    actual_model: str | None = None
    created_at: str | None = None


class PlaygroundConversationResponse(BaseModel):
    conversation: PlaygroundConversationPublic


class PlaygroundMessagesResponse(BaseModel):
    conversation: PlaygroundConversationPublic
    items: list[PlaygroundMessagePublic]


class PlaygroundPreviewResponse(BaseModel):
    conversation: PlaygroundConversationPublic
    request_context: PlaygroundRequestContextPublic
