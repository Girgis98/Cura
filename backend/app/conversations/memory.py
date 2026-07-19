"""Shared token-aware conversation memory for patient chat and admin playground.

This module owns history packing, context-budget checks, and progressive
summarization. Workflow-specific system prompts and RAG evidence remain outside.

History and summarization use finalized, user-visible turn text only: completed
user/agent inputs and completed assistant replies after application cleaning
(never raw provider JSON or system-schema scaffolding).
"""

from __future__ import annotations

import json
import re
import time
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass, field

import structlog
import tiktoken
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.ingestion.chunking import count_tokens
from app.models.domain import Conversation, Message
from app.models.enums import MessageStatus, MessageVisibility, SenderType
from app.observability import application_stage_span
from app.providers.base import ChatMessage, ChatMessageRole

logger = structlog.get_logger()

SUMMARY_PROMPT_VERSION = "conversation-memory-summary-v1"
_SUMMARY_PREFIX = "Summary of the earlier conversation:\n"
_ROLE_OVERHEAD_TOKENS = 4
_DEFAULT_ENCODING = "cl100k_base"
_FENCED_JSON = re.compile(r"^```(?:json)?\s*([\s\S]*?)\s*```$", re.IGNORECASE)
_SCHEMA_TAIL = re.compile(
    r"\n\s*(?:citations|insufficient_evidence|escalation_recommended|safety_category)\s*:",
    re.IGNORECASE,
)

SummarizeFn = Callable[[str, Sequence[ChatMessage]], Awaitable[str]]


class ConversationMemoryError(RuntimeError):
    """User-facing memory failure with a stable machine-readable code."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


@dataclass(frozen=True)
class ModelConfig:
    """Model limits used for pre-request context budgeting."""

    provider: str
    model_id: str
    context_window_tokens: int | None
    reserved_output_tokens: int | None = None
    tokenizer_encoding: str = _DEFAULT_ENCODING


@dataclass(frozen=True)
class MemorySettings:
    enabled: bool = True
    context_usage_threshold: float = 0.85
    reserved_output_tokens: int = 2_048
    minimum_recent_messages_to_keep: int = 6
    summary_max_tokens: int = 1_500
    fallback_context_window: int = 8_192

    @classmethod
    def from_app_settings(cls, settings: Settings | None = None) -> MemorySettings:
        cfg = settings or get_settings()
        return cls(
            enabled=cfg.conversation_memory_enabled,
            context_usage_threshold=cfg.conversation_memory_context_usage_threshold,
            reserved_output_tokens=cfg.conversation_memory_reserved_output_tokens,
            minimum_recent_messages_to_keep=(
                cfg.conversation_memory_minimum_recent_messages_to_keep
            ),
            summary_max_tokens=cfg.conversation_memory_summary_max_tokens,
            fallback_context_window=cfg.conversation_memory_fallback_context_window,
        )


@dataclass(frozen=True)
class PreparedConversation:
    messages: list[ChatMessage]
    estimated_input_tokens: int
    context_window_tokens: int
    reserved_output_tokens: int
    summarization_performed: bool
    summarized_message_count: int
    conversation_summary: str | None
    tokens_are_estimated: bool
    context_utilization: float
    summary_version: int
    included_message_count: int
    raw_message_count: int
    context_window_source: str
    preview_messages: list[dict[str, str]] = field(default_factory=list)


@dataclass(frozen=True)
class _HistoryTurn:
    message_id: str
    role: ChatMessageRole
    content: str


def build_summarization_prompt(*, existing_summary: str | None, messages_text: str) -> str:
    """Return the structured prompt used for progressive conversation memory."""

    summary_block = (
        existing_summary.strip() if existing_summary and existing_summary.strip() else "(none)"
    )
    return (
        "Create a compact factual memory of the conversation below for use in future "
        "chat turns.\n\n"
        "The messages below are the finalized texts shown in the conversation: user "
        "inputs and assistant replies after any application cleaning. Preserve both "
        "sides of the dialogue.\n\n"
        "Preserve:\n"
        "- user goals and intent\n"
        "- important facts and constraints from either participant\n"
        "- decisions, conclusions, and answers the assistant already gave\n"
        "- unresolved questions\n"
        "- important names, dates, values, and domain terminology\n"
        "- instructions that remain applicable\n\n"
        "Do not:\n"
        "- add new information\n"
        "- reinterpret facts\n"
        "- remove unresolved disagreements\n"
        "- include conversational filler\n"
        "- include raw JSON schemas, tool calls, or system-only formatting\n\n"
        f"Existing summary:\n{summary_block}\n\n"
        f"Messages to incorporate:\n{messages_text}"
    )


def extract_displayed_assistant_text(content: str) -> str:
    """Return user-visible assistant text, stripping raw system-oriented output.

    Patient generation may temporarily or historically persist provider JSON.
    Memory must reuse the cleaned answer the user saw, not schema keys.
    """

    text = content.strip()
    if not text:
        return ""
    fenced = _FENCED_JSON.match(text)
    candidate = fenced.group(1).strip() if fenced else text
    try:
        decoded: object = json.loads(candidate)
    except json.JSONDecodeError:
        decoded = None
    if isinstance(decoded, dict):
        answer = decoded.get("answer")
        if isinstance(answer, str) and answer.strip():
            return answer.strip()
    answer_match = re.search(r'"answer"\s*:\s*"((?:\\.|[^"\\])*)"', candidate, flags=re.DOTALL)
    if answer_match:
        try:
            recovered = json.loads(f'"{answer_match.group(1)}"')
        except json.JSONDecodeError:
            recovered = None
        if isinstance(recovered, str) and recovered.strip():
            return recovered.strip()
    trimmed = _SCHEMA_TAIL.split(text, maxsplit=1)[0].strip()
    return trimmed or text


def display_content_for_memory(*, role: ChatMessageRole, content: str) -> str:
    """Normalize persisted message text into history/summary content."""

    if role is ChatMessageRole.ASSISTANT:
        return extract_displayed_assistant_text(content)
    return content.strip()


def estimate_text_tokens(text: str, *, encoding_name: str = _DEFAULT_ENCODING) -> int:
    """Estimate tokens with tiktoken when available; fall back conservatively."""

    try:
        return count_tokens(text, encoding_name=encoding_name)
    except Exception:
        # ~4 chars/token is a common lower bound; rounding up keeps the budget safe.
        return max(1, (len(text) + 3) // 4) if text else 0


def estimate_message_tokens(
    messages: Sequence[ChatMessage],
    *,
    encoding_name: str = _DEFAULT_ENCODING,
) -> int:
    return sum(
        estimate_text_tokens(message.content, encoding_name=encoding_name) + _ROLE_OVERHEAD_TOKENS
        for message in messages
    )


def _sender_to_role(sender_type: SenderType) -> ChatMessageRole | None:
    if sender_type in {SenderType.PATIENT, SenderType.AGENT}:
        return ChatMessageRole.USER
    if sender_type is SenderType.ASSISTANT:
        return ChatMessageRole.ASSISTANT
    return None


def _load_history_turns(session: Session, conversation: Conversation) -> list[_HistoryTurn]:
    """Load finalized patient-visible turns for model context and summarization.

    Only completed messages are eligible. Assistant content is normalized to the
    cleaned text shown to the user when raw system-oriented output is present.
    """

    rows = list(
        session.scalars(
            select(Message)
            .where(
                Message.conversation_id == conversation.id,
                Message.visibility == MessageVisibility.PATIENT,
                Message.status == MessageStatus.COMPLETED,
            )
            .order_by(Message.created_at.asc(), Message.id.asc())
        )
    )
    turns: list[_HistoryTurn] = []
    for row in rows:
        role = _sender_to_role(row.sender_type)
        if role is None:
            continue
        content = display_content_for_memory(role=role, content=row.content)
        if not content:
            continue
        turns.append(_HistoryTurn(message_id=row.id, role=role, content=content))
    return turns


def _index_after_summarized(
    turns: Sequence[_HistoryTurn],
    summarized_through_message_id: str | None,
) -> int:
    if not summarized_through_message_id:
        return 0
    for index, turn in enumerate(turns):
        if turn.message_id == summarized_through_message_id:
            return index + 1
    # Malformed pointer: treat as unsummarized rather than silently skipping.
    return 0


def _format_turns_for_summary(turns: Sequence[_HistoryTurn]) -> str:
    lines: list[str] = []
    for turn in turns:
        label = "User" if turn.role is ChatMessageRole.USER else "Assistant"
        lines.append(f"{label}: {turn.content}")
    return "\n".join(lines)


def _assemble_messages(
    *,
    system_prompt: str,
    conversation_summary: str | None,
    recent_turns: Sequence[_HistoryTurn],
    new_user_message: str,
) -> list[ChatMessage]:
    messages = [ChatMessage(role=ChatMessageRole.SYSTEM, content=system_prompt)]
    if conversation_summary and conversation_summary.strip():
        messages.append(
            ChatMessage(
                role=ChatMessageRole.SYSTEM,
                content=_SUMMARY_PREFIX + conversation_summary.strip(),
            )
        )
    for turn in recent_turns:
        messages.append(ChatMessage(role=turn.role, content=turn.content))
    messages.append(ChatMessage(role=ChatMessageRole.USER, content=new_user_message))
    return messages


def _preview(messages: Sequence[ChatMessage]) -> list[dict[str, str]]:
    return [{"role": message.role.value, "content": message.content} for message in messages]


def lock_conversation(session: Session, conversation_id: str) -> Conversation:
    """Lock a conversation row for memory updates (SELECT FOR UPDATE when supported)."""

    statement = select(Conversation).where(Conversation.id == conversation_id).with_for_update()
    conversation = session.scalars(statement).first()
    if conversation is None:
        raise ConversationMemoryError("CONVERSATION_NOT_FOUND", "Conversation was not found")
    return conversation


class ConversationMemoryManager:
    """Build provider-ready chat context with progressive token-aware summarization."""

    def __init__(
        self,
        session: Session,
        *,
        settings: MemorySettings | None = None,
    ) -> None:
        self._session = session
        self._settings = settings or MemorySettings.from_app_settings()

    def resolve_context_window(self, model_config: ModelConfig) -> tuple[int, str]:
        if (
            model_config.context_window_tokens is not None
            and model_config.context_window_tokens > 0
        ):
            return model_config.context_window_tokens, "provider_model"
        return self._settings.fallback_context_window, "configured_fallback"

    def reserved_output_tokens(self, model_config: ModelConfig) -> int:
        if (
            model_config.reserved_output_tokens is not None
            and model_config.reserved_output_tokens > 0
        ):
            return model_config.reserved_output_tokens
        return self._settings.reserved_output_tokens

    async def build_context(
        self,
        *,
        conversation: Conversation,
        system_prompt: str,
        new_user_message: str,
        model_config: ModelConfig,
        summarize: SummarizeFn | None = None,
        expected_version: int | None = None,
        exclude_trailing_user_message: bool = True,
        exclude_message_ids: set[str] | None = None,
    ) -> PreparedConversation:
        """Prepare structured chat messages for the next model request.

        When ``exclude_trailing_user_message`` is true (default), the newest
        persisted user turn is treated as ``new_user_message`` and omitted from
        the verbatim history so it is not duplicated. Prefer
        ``exclude_message_ids`` when the caller already knows the new message id.
        """

        if expected_version is not None and conversation.version != expected_version:
            raise ConversationMemoryError(
                "CONVERSATION_CONFLICT",
                "Another request updated this conversation. Retry with the latest version.",
            )
        if not system_prompt.strip():
            raise ConversationMemoryError(
                "SYSTEM_PROMPT_REQUIRED",
                "A system prompt is required before the model can be called.",
            )
        if not new_user_message.strip():
            raise ConversationMemoryError(
                "USER_MESSAGE_REQUIRED",
                "A user message is required before the model can be called.",
            )

        context_window, window_source = self.resolve_context_window(model_config)
        reserved_output = self.reserved_output_tokens(model_config)
        encoding = model_config.tokenizer_encoding or _DEFAULT_ENCODING
        budget = max(
            1, int(context_window * self._settings.context_usage_threshold) - reserved_output
        )

        turns = _load_history_turns(self._session, conversation)
        excluded = exclude_message_ids or set()
        if excluded:
            turns = [turn for turn in turns if turn.message_id not in excluded]
        elif exclude_trailing_user_message and turns and turns[-1].role is ChatMessageRole.USER:
            # The caller supplies the latest user text (possibly with evidence).
            turns = turns[:-1]
        raw_message_count = len(turns)
        summary = conversation.memory_summary
        summary_version = conversation.memory_summary_version
        summarized_through = conversation.memory_summarized_through_message_id
        unsummarized_start = _index_after_summarized(turns, summarized_through)
        unsummarized = list(turns[unsummarized_start:])
        recent_keep = self._settings.minimum_recent_messages_to_keep

        summarization_performed = False
        summarized_message_count = 0
        tokens_are_estimated = True

        with application_stage_span(
            "conversation.build_memory",
            attributes={
                "cura.provider": model_config.provider,
                "cura.requested_model": model_config.model_id,
                "cura.token_count": raw_message_count,
            },
        ) as span:
            if not self._settings.enabled:
                messages = _assemble_messages(
                    system_prompt=system_prompt,
                    conversation_summary=summary,
                    recent_turns=unsummarized,
                    new_user_message=new_user_message,
                )
                estimated = estimate_message_tokens(messages, encoding_name=encoding)
                prepared = PreparedConversation(
                    messages=messages,
                    estimated_input_tokens=estimated,
                    context_window_tokens=context_window,
                    reserved_output_tokens=reserved_output,
                    summarization_performed=False,
                    summarized_message_count=0,
                    conversation_summary=summary,
                    tokens_are_estimated=True,
                    context_utilization=estimated / max(context_window, 1),
                    summary_version=summary_version,
                    included_message_count=len(unsummarized),
                    raw_message_count=raw_message_count,
                    context_window_source=window_source,
                    preview_messages=_preview(messages),
                )
                span.set_attributes({"cura.token_count": estimated})
                span.set_outcome("success")
                return prepared

            # Guard: system prompt + latest user message alone must fit.
            baseline = _assemble_messages(
                system_prompt=system_prompt,
                conversation_summary=None,
                recent_turns=[],
                new_user_message=new_user_message,
            )
            baseline_tokens = estimate_message_tokens(baseline, encoding_name=encoding)
            if baseline_tokens > budget:
                if estimate_text_tokens(system_prompt, encoding_name=encoding) > budget // 2:
                    raise ConversationMemoryError(
                        "SYSTEM_PROMPT_TOO_LARGE",
                        "The system prompt alone consumes too much of the model context window.",
                    )
                raise ConversationMemoryError(
                    "USER_MESSAGE_TOO_LARGE",
                    "The latest user message is too large for the selected model context window.",
                )

            def pack(
                current_summary: str | None, recent: Sequence[_HistoryTurn]
            ) -> tuple[list[ChatMessage], int]:
                packed = _assemble_messages(
                    system_prompt=system_prompt,
                    conversation_summary=current_summary,
                    recent_turns=recent,
                    new_user_message=new_user_message,
                )
                return packed, estimate_message_tokens(packed, encoding_name=encoding)

            messages, estimated = pack(summary, unsummarized)

            while estimated > budget and len(unsummarized) > recent_keep:
                if summarize is None:
                    raise ConversationMemoryError(
                        "SUMMARIZATION_REQUIRED",
                        "Conversation history exceeds the model context budget and no summarizer is available.",
                    )
                eligible = unsummarized[:-recent_keep]
                if not eligible:
                    break
                # Summarize oldest half of eligible turns to keep growth gradual.
                batch_size = max(1, (len(eligible) + 1) // 2)
                batch = eligible[:batch_size]
                started = time.perf_counter()
                try:
                    with application_stage_span(
                        "conversation.summarize",
                        attributes={
                            "cura.provider": model_config.provider,
                            "cura.requested_model": model_config.model_id,
                            "cura.token_count": len(batch),
                        },
                    ) as summary_span:
                        prompt = build_summarization_prompt(
                            existing_summary=summary,
                            messages_text=_format_turns_for_summary(batch),
                        )
                        # Use a synthetic user message for the summarizer call.
                        summary_messages = [
                            ChatMessage(
                                role=ChatMessageRole.SYSTEM,
                                content=(
                                    "You compress conversation history into durable factual memory. "
                                    "Return only the updated summary text."
                                ),
                            ),
                            ChatMessage(role=ChatMessageRole.USER, content=prompt),
                        ]
                        new_summary = (
                            await summarize(SUMMARY_PROMPT_VERSION, summary_messages)
                        ).strip()
                        if not new_summary:
                            raise ConversationMemoryError(
                                "SUMMARIZATION_FAILED",
                                "The summarization model returned an empty summary.",
                            )
                        summary_tokens = estimate_text_tokens(new_summary, encoding_name=encoding)
                        if summary_tokens > self._settings.summary_max_tokens:
                            # Truncate deterministically rather than inventing content.
                            encoding_obj = tiktoken.get_encoding(encoding)
                            truncated = encoding_obj.decode(
                                encoding_obj.encode(new_summary, disallowed_special=())[
                                    : self._settings.summary_max_tokens
                                ]
                            )
                            new_summary = truncated.strip()
                            if not new_summary:
                                raise ConversationMemoryError(
                                    "SUMMARY_TOO_LARGE",
                                    "The generated conversation summary exceeded the configured size limit.",
                                )
                        summary_span.set_attributes(
                            {
                                "cura.token_count": summary_tokens,
                                "cura.outcome": "success",
                            }
                        )
                        summary_span.set_outcome("success")
                except ConversationMemoryError:
                    raise
                except Exception as error:
                    logger.warning(
                        "conversation_summarization_failed",
                        conversation_id=conversation.id,
                        provider=model_config.provider,
                        model=model_config.model_id,
                        error_type=type(error).__name__,
                        duration_ms=int((time.perf_counter() - started) * 1000),
                    )
                    raise ConversationMemoryError(
                        "SUMMARIZATION_FAILED",
                        "Conversation summarization failed. The request was not sent to the model.",
                    ) from error

                summary = new_summary
                summarized_message_count += len(batch)
                summarization_performed = True
                summary_version += 1
                # Advance the unsummarized window past the batch.
                batch_ids = {turn.message_id for turn in batch}
                unsummarized = [turn for turn in unsummarized if turn.message_id not in batch_ids]
                summarized_through = batch[-1].message_id
                messages, estimated = pack(summary, unsummarized)

                logger.info(
                    "conversation_summarization_completed",
                    conversation_id=conversation.id,
                    conversation_type=getattr(conversation.conversation_type, "value", None),
                    provider=model_config.provider,
                    model=model_config.model_id,
                    summarized_message_count=len(batch),
                    summary_version=summary_version,
                    estimated_input_tokens=estimated,
                    context_window_tokens=context_window,
                    duration_ms=int((time.perf_counter() - started) * 1000),
                )

            if estimated > budget:
                raise ConversationMemoryError(
                    "CONTEXT_BUDGET_EXCEEDED",
                    "Conversation context still exceeds the model budget after summarization. "
                    "Shorten the system prompt or user message, or choose a model with a larger context window.",
                )

            if summarization_performed:
                conversation.memory_summary = summary
                conversation.memory_summarized_through_message_id = summarized_through
                conversation.memory_summary_version = summary_version
                conversation.version += 1

            utilization = estimated / max(context_window, 1)
            prepared = PreparedConversation(
                messages=messages,
                estimated_input_tokens=estimated,
                context_window_tokens=context_window,
                reserved_output_tokens=reserved_output,
                summarization_performed=summarization_performed,
                summarized_message_count=summarized_message_count,
                conversation_summary=summary,
                tokens_are_estimated=tokens_are_estimated,
                context_utilization=utilization,
                summary_version=summary_version,
                included_message_count=len(unsummarized),
                raw_message_count=raw_message_count,
                context_window_source=window_source,
                preview_messages=_preview(messages),
            )
            span.set_attributes(
                {
                    "cura.token_count": estimated,
                    "cura.outcome": "success",
                }
            )
            span.set_outcome("success")
            logger.info(
                "conversation_memory_prepared",
                conversation_id=conversation.id,
                conversation_type=getattr(conversation.conversation_type, "value", None),
                provider=model_config.provider,
                model=model_config.model_id,
                raw_message_count=raw_message_count,
                included_message_count=prepared.included_message_count,
                estimated_input_tokens=estimated,
                reserved_output_tokens=reserved_output,
                context_window_tokens=context_window,
                context_utilization=round(utilization, 4),
                summarization_performed=summarization_performed,
                summarized_message_count=summarized_message_count,
                summary_version=summary_version,
                context_window_source=window_source,
            )
            return prepared
