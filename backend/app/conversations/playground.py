"""Admin LLM playground: raw model testing without patient RAG orchestration."""

from __future__ import annotations

from collections.abc import AsyncIterator, Awaitable, Callable, Sequence
from dataclasses import dataclass
from typing import Any

import structlog
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.audit.service import record_audit_event
from app.conversations.memory import (
    ConversationMemoryError,
    ConversationMemoryManager,
    ModelConfig,
    PreparedConversation,
    lock_conversation,
)
from app.conversations.service import visible_messages
from app.models.domain import Conversation, Message, ModelProfile, ProviderConnection, ProviderModel
from app.models.enums import (
    ConversationState,
    ConversationType,
    DeploymentMode,
    MessageStatus,
    MessageVisibility,
    SenderType,
)
from app.models.user import User
from app.providers.base import (
    ChatMessage,
    GenerationEventType,
    GenerationSettings,
    ProviderError,
)
from app.providers.policy import DataUse, ProviderUsagePolicy, assert_provider_permitted
from app.providers.service import (
    ProviderConfigurationError,
    adapter_for_connection,
    current_runtime_configuration,
)
from app.rag.prompting import generation_settings
from app.security import EndpointValidationError

logger = structlog.get_logger()

DEFAULT_PLAYGROUND_SYSTEM_PROMPT = (
    "You are a helpful assistant. Answer clearly and directly. "
    "This is an administrator evaluation session outside the patient chat workflow."
)


class PlaygroundError(RuntimeError):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


@dataclass(frozen=True)
class PlaygroundStreamEvent:
    event: str
    data: dict[str, object]


def _provider_allowed(connection: ProviderConnection) -> None:
    assert_provider_permitted(
        provider_policy=ProviderUsagePolicy(
            access_tier=connection.access_tier,
            sensitive_data_policy=connection.sensitive_data_policy,
            is_local_provider=connection.deployment_mode == DeploymentMode.LOCAL,
            allow_local_to_cloud_fallback=connection.allow_local_to_cloud_fallback,
        ),
        data_use=DataUse.SYNTHETIC_DEMO,
    )


def resolve_model_config(
    session: Session,
    *,
    connection: ProviderConnection,
    model_id: str,
    profile: ModelProfile | None = None,
) -> ModelConfig:
    record = session.scalars(
        select(ProviderModel).where(
            ProviderModel.provider_connection_id == connection.id,
            ProviderModel.provider_model_id == model_id,
        )
    ).first()
    reserved: int | None = None
    if profile is not None:
        value = profile.settings_json.get("max_output_tokens")
        if isinstance(value, int) and value > 0:
            reserved = value
    return ModelConfig(
        provider=connection.provider_type,
        model_id=model_id,
        context_window_tokens=record.context_window if record is not None else None,
        reserved_output_tokens=reserved,
    )


def get_active_playground_conversation(session: Session, *, user: User) -> Conversation | None:
    return session.scalars(
        select(Conversation)
        .where(
            Conversation.user_id == user.id,
            Conversation.conversation_type == ConversationType.ADMIN_PLAYGROUND,
            Conversation.state != ConversationState.CLOSED,
        )
        .order_by(Conversation.updated_at.desc(), Conversation.id.desc())
        .limit(1)
    ).first()


def create_playground_conversation(
    session: Session,
    *,
    user: User,
    system_prompt: str | None = None,
    provider_connection_id: str | None = None,
    provider_model_id: str | None = None,
) -> Conversation:
    connection_id = provider_connection_id
    model_id = provider_model_id
    if connection_id is None or model_id is None:
        runtime = current_runtime_configuration(session)
        if runtime is None or runtime.generation_profile_id is None:
            raise PlaygroundError(
                "PROVIDER_NOT_CONFIGURED",
                "Activate a generation runtime configuration or select a provider model.",
            )
        profile = session.get(ModelProfile, runtime.generation_profile_id)
        if profile is None or not profile.is_enabled:
            raise PlaygroundError(
                "PROVIDER_NOT_CONFIGURED",
                "The active generation profile is unavailable.",
            )
        connection_id = connection_id or profile.provider_connection_id
        model_id = model_id or profile.provider_model_id

    connection = session.get(ProviderConnection, connection_id)
    if connection is None:
        raise PlaygroundError(
            "PROVIDER_NOT_FOUND", "The selected provider connection was not found."
        )
    _provider_allowed(connection)

    conversation = Conversation(
        user_id=user.id,
        knowledge_base_id=None,
        conversation_type=ConversationType.ADMIN_PLAYGROUND,
        state=ConversationState.AI_ACTIVE,
        system_prompt=(system_prompt or DEFAULT_PLAYGROUND_SYSTEM_PROMPT).strip(),
        provider_connection_id=connection_id,
        provider_model_id=model_id,
        summary_json={"last_active_owner": "admin_playground"},
    )
    session.add(conversation)
    session.flush()
    record_audit_event(
        session,
        actor_id=user.id,
        action="playground.conversation_created",
        resource_type="conversation",
        resource_id=conversation.id,
        metadata={
            "conversation_type": ConversationType.ADMIN_PLAYGROUND.value,
            "provider_connection_id": connection_id,
            "provider_model_id": model_id,
        },
    )
    return conversation


def ensure_playground_conversation(
    session: Session,
    *,
    user: User,
    system_prompt: str | None = None,
    provider_connection_id: str | None = None,
    provider_model_id: str | None = None,
) -> Conversation:
    existing = get_active_playground_conversation(session, user=user)
    if existing is not None:
        if system_prompt is not None:
            existing.system_prompt = system_prompt.strip()
        if provider_connection_id is not None:
            existing.provider_connection_id = provider_connection_id
        if provider_model_id is not None:
            existing.provider_model_id = provider_model_id
        return existing
    return create_playground_conversation(
        session,
        user=user,
        system_prompt=system_prompt,
        provider_connection_id=provider_connection_id,
        provider_model_id=provider_model_id,
    )


def get_playground_conversation(
    session: Session, *, conversation_id: str, user: User
) -> Conversation:
    conversation = session.get(Conversation, conversation_id)
    if (
        conversation is None
        or conversation.conversation_type != ConversationType.ADMIN_PLAYGROUND
        or conversation.user_id != user.id
    ):
        raise PlaygroundError("CONVERSATION_NOT_FOUND", "Playground conversation was not found.")
    return conversation


def reset_playground_conversation(
    session: Session, *, conversation: Conversation, user: User
) -> Conversation:
    conversation.state = ConversationState.CLOSED
    conversation.version += 1
    session.flush()
    replacement = create_playground_conversation(
        session,
        user=user,
        system_prompt=conversation.system_prompt,
        provider_connection_id=conversation.provider_connection_id,
        provider_model_id=conversation.provider_model_id,
    )
    record_audit_event(
        session,
        actor_id=user.id,
        action="playground.conversation_reset",
        resource_type="conversation",
        resource_id=replacement.id,
        metadata={"previous_conversation_id": conversation.id},
    )
    return replacement


def update_playground_settings(
    session: Session,
    *,
    conversation: Conversation,
    system_prompt: str | None = None,
    provider_connection_id: str | None = None,
    provider_model_id: str | None = None,
) -> Conversation:
    if system_prompt is not None:
        conversation.system_prompt = system_prompt.strip()
    if provider_connection_id is not None or provider_model_id is not None:
        connection_id = provider_connection_id or conversation.provider_connection_id
        model_id = provider_model_id or conversation.provider_model_id
        if not connection_id or not model_id:
            raise PlaygroundError(
                "PROVIDER_REQUIRED",
                "Both provider connection and model must be selected.",
            )
        connection = session.get(ProviderConnection, connection_id)
        if connection is None:
            raise PlaygroundError(
                "PROVIDER_NOT_FOUND", "The selected provider connection was not found."
            )
        _provider_allowed(connection)
        conversation.provider_connection_id = connection_id
        conversation.provider_model_id = model_id
    conversation.version += 1
    return conversation


def _connection_and_model(
    session: Session, conversation: Conversation
) -> tuple[ProviderConnection, str, ModelProfile | None]:
    if not conversation.provider_connection_id or not conversation.provider_model_id:
        raise PlaygroundError(
            "PROVIDER_REQUIRED",
            "Select a provider and model before sending a playground message.",
        )
    connection = session.get(ProviderConnection, conversation.provider_connection_id)
    if connection is None:
        raise PlaygroundError(
            "PROVIDER_NOT_FOUND", "The selected provider connection was not found."
        )
    _provider_allowed(connection)
    runtime = current_runtime_configuration(session)
    profile: ModelProfile | None = None
    if runtime is not None and runtime.generation_profile_id is not None:
        candidate = session.get(ModelProfile, runtime.generation_profile_id)
        if (
            candidate is not None
            and candidate.provider_connection_id == connection.id
            and candidate.provider_model_id == conversation.provider_model_id
        ):
            profile = candidate
    return connection, conversation.provider_model_id, profile


async def _collect_text(
    *,
    adapter: Any,
    model_id: str,
    messages: Sequence[ChatMessage],
    settings: GenerationSettings,
) -> tuple[str, str | None, int | None, int | None]:
    parts: list[str] = []
    actual_model: str | None = None
    input_tokens: int | None = None
    output_tokens: int | None = None
    async for event in adapter.stream_chat(model_id=model_id, messages=messages, settings=settings):
        if event.input_tokens is not None:
            input_tokens = (input_tokens or 0) + max(0, event.input_tokens)
        if event.output_tokens is not None:
            output_tokens = (output_tokens or 0) + max(0, event.output_tokens)
        if event.event_type is GenerationEventType.TOKEN_DELTA and event.delta:
            parts.append(event.delta)
        elif event.event_type is GenerationEventType.COMPLETED:
            actual_model = event.actual_model or actual_model
    return "".join(parts).strip(), actual_model, input_tokens, output_tokens


def _make_summarizer(
    adapter: Any, model_id: str, settings: GenerationSettings
) -> Callable[[str, Sequence[ChatMessage]], Awaitable[str]]:
    async def summarize(_prompt_version: str, messages: Sequence[ChatMessage]) -> str:
        summary_settings = GenerationSettings(
            temperature=0.0,
            max_output_tokens=settings.max_output_tokens,
            timeout_seconds=settings.timeout_seconds,
            retries=0,
            prefer_structured_output=False,
        )
        text, _, _, _ = await _collect_text(
            adapter=adapter,
            model_id=model_id,
            messages=list(messages),
            settings=summary_settings,
        )
        if not text:
            raise ConversationMemoryError(
                "SUMMARIZATION_FAILED",
                "The summarization model returned an empty summary.",
            )
        return text

    return summarize


def prepared_public(prepared: PreparedConversation) -> dict[str, object]:
    return {
        "messages": prepared.preview_messages,
        "estimated_input_tokens": prepared.estimated_input_tokens,
        "context_window_tokens": prepared.context_window_tokens,
        "reserved_output_tokens": prepared.reserved_output_tokens,
        "summarization_performed": prepared.summarization_performed,
        "summarized_message_count": prepared.summarized_message_count,
        "conversation_summary": prepared.conversation_summary,
        "tokens_are_estimated": prepared.tokens_are_estimated,
        "context_utilization": prepared.context_utilization,
        "summary_version": prepared.summary_version,
        "included_message_count": prepared.included_message_count,
        "raw_message_count": prepared.raw_message_count,
        "context_window_source": prepared.context_window_source,
    }


async def preview_playground_request(
    session: Session,
    *,
    conversation: Conversation,
    user_message: str,
) -> PreparedConversation:
    locked = lock_conversation(session, conversation.id)
    connection, model_id, profile = _connection_and_model(session, locked)
    adapter = adapter_for_connection(connection)
    settings = (
        generation_settings(profile)
        if profile is not None
        else GenerationSettings(
            temperature=0.2,
            max_output_tokens=2_048,
            timeout_seconds=60.0,
            retries=0,
            prefer_structured_output=False,
        )
    )
    model_config = resolve_model_config(
        session, connection=connection, model_id=model_id, profile=profile
    )
    memory = ConversationMemoryManager(session)
    return await memory.build_context(
        conversation=locked,
        system_prompt=locked.system_prompt or DEFAULT_PLAYGROUND_SYSTEM_PROMPT,
        new_user_message=user_message.strip(),
        model_config=model_config,
        summarize=_make_summarizer(adapter, model_id, settings),
        expected_version=locked.version,
        exclude_trailing_user_message=False,
    )


async def stream_playground_message(
    session: Session,
    *,
    conversation: Conversation,
    user: User,
    user_message: str,
    continue_conversation: bool = True,
) -> AsyncIterator[PlaygroundStreamEvent]:
    del continue_conversation  # History is always retained until reset.
    locked = lock_conversation(session, conversation.id)
    if locked.state == ConversationState.CLOSED:
        raise PlaygroundError(
            "CONVERSATION_CLOSED", "Reset the playground to start a new conversation."
        )

    connection, model_id, profile = _connection_and_model(session, locked)
    try:
        adapter = adapter_for_connection(connection)
    except (EndpointValidationError, ProviderConfigurationError, ProviderError) as error:
        raise PlaygroundError("PROVIDER_UNAVAILABLE", str(error)) from error

    settings = (
        generation_settings(profile)
        if profile is not None
        else GenerationSettings(
            temperature=0.2,
            max_output_tokens=2_048,
            timeout_seconds=60.0,
            retries=0,
            prefer_structured_output=False,
        )
    )
    # Playground is raw chat — never force structured JSON output.
    settings = GenerationSettings(
        temperature=settings.temperature,
        max_output_tokens=settings.max_output_tokens,
        timeout_seconds=settings.timeout_seconds,
        retries=0,
        prefer_structured_output=False,
    )
    model_config = resolve_model_config(
        session, connection=connection, model_id=model_id, profile=profile
    )

    user_row = Message(
        conversation_id=locked.id,
        sender_type=SenderType.PATIENT,
        sender_id=user.id,
        visibility=MessageVisibility.PATIENT,
        content=user_message.strip(),
        status=MessageStatus.COMPLETED,
        provider=connection.provider_type,
        requested_model=model_id,
    )
    session.add(user_row)
    session.flush()

    memory = ConversationMemoryManager(session)
    try:
        prepared = await memory.build_context(
            conversation=locked,
            system_prompt=locked.system_prompt or DEFAULT_PLAYGROUND_SYSTEM_PROMPT,
            new_user_message=user_message.strip(),
            model_config=model_config,
            summarize=_make_summarizer(adapter, model_id, settings),
            expected_version=locked.version,
            exclude_trailing_user_message=True,
            exclude_message_ids={user_row.id},
        )
    except ConversationMemoryError as error:
        user_row.status = MessageStatus.FAILED
        session.commit()
        yield PlaygroundStreamEvent(
            "error",
            {
                "code": error.code,
                "message": str(error),
                "retryable": error.code == "CONVERSATION_CONFLICT",
            },
        )
        return

    session.commit()
    yield PlaygroundStreamEvent("request.context", prepared_public(prepared))

    assistant = Message(
        conversation_id=locked.id,
        sender_type=SenderType.ASSISTANT,
        sender_id=None,
        visibility=MessageVisibility.PATIENT,
        content="",
        status=MessageStatus.STREAMING,
        provider=connection.provider_type,
        requested_model=model_id,
    )
    session.add(assistant)
    session.commit()
    yield PlaygroundStreamEvent(
        "message.started",
        {
            "id": assistant.id,
            "conversation_id": locked.id,
            "sender_type": assistant.sender_type.value,
            "content": "",
            "status": assistant.status.value,
        },
    )

    parts: list[str] = []
    actual_model: str | None = None
    input_tokens = prepared.estimated_input_tokens
    output_tokens: int | None = None
    try:
        async for event in adapter.stream_chat(
            model_id=model_id,
            messages=prepared.messages,
            settings=settings,
        ):
            if event.input_tokens is not None:
                input_tokens = max(0, event.input_tokens)
            if event.output_tokens is not None:
                output_tokens = (output_tokens or 0) + max(0, event.output_tokens)
            if event.event_type is GenerationEventType.TOKEN_DELTA and event.delta:
                parts.append(event.delta)
                yield PlaygroundStreamEvent(
                    "token.delta",
                    {"message_id": assistant.id, "delta": event.delta},
                )
            elif event.event_type is GenerationEventType.COMPLETED:
                actual_model = event.actual_model or actual_model
    except ProviderError as error:
        assistant.content = "".join(parts)
        assistant.status = MessageStatus.FAILED
        session.commit()
        yield PlaygroundStreamEvent(
            "error",
            {"code": error.code.value, "message": str(error), "retryable": error.retryable},
        )
        return

    assistant.content = "".join(parts).strip() or "(empty model response)"
    # Playground has no RAG JSON contract; the streamed text is what the admin saw.
    assistant.status = MessageStatus.COMPLETED
    assistant.actual_model = actual_model
    session.commit()
    yield PlaygroundStreamEvent(
        "message.completed",
        {
            "id": assistant.id,
            "conversation_id": locked.id,
            "sender_type": assistant.sender_type.value,
            "content": assistant.content,
            "status": assistant.status.value,
            "provider": assistant.provider,
            "requested_model": assistant.requested_model,
            "actual_model": assistant.actual_model,
            "input_tokens": input_tokens,
            "output_tokens": output_tokens,
            "request_context": prepared_public(prepared),
        },
    )


def playground_conversation_public(conversation: Conversation) -> dict[str, object]:
    return {
        "id": conversation.id,
        "conversation_type": conversation.conversation_type.value,
        "state": conversation.state.value.upper(),
        "system_prompt": conversation.system_prompt,
        "memory_summary": conversation.memory_summary,
        "memory_summary_version": conversation.memory_summary_version,
        "memory_summarized_through_message_id": conversation.memory_summarized_through_message_id,
        "provider_connection_id": conversation.provider_connection_id,
        "provider_model_id": conversation.provider_model_id,
        "version": conversation.version,
        "created_at": conversation.created_at.isoformat() if conversation.created_at else None,
        "updated_at": conversation.updated_at.isoformat() if conversation.updated_at else None,
    }


def playground_message_public(message: Message) -> dict[str, object]:
    return {
        "id": message.id,
        "conversation_id": message.conversation_id,
        "sender_type": message.sender_type.value,
        "content": message.content,
        "status": message.status.value,
        "provider": message.provider,
        "requested_model": message.requested_model,
        "actual_model": message.actual_model,
        "created_at": message.created_at.isoformat() if message.created_at else None,
    }


def list_playground_messages(session: Session, *, conversation: Conversation) -> list[Message]:
    rows, _ = visible_messages(
        session, conversation=conversation, include_internal=False, limit=500
    )
    return rows
