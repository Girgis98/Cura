"""Application-owned, citation-validated RAG chat orchestration.

LangChain is intentionally used for prompt/runnable composition while durable
state, safety, ownership, privacy, and citations remain explicit application
concerns.  The model never receives authority to change any of those concerns.
"""

from __future__ import annotations

import asyncio
import json
import threading
import time
from collections.abc import AsyncIterator
from dataclasses import dataclass, replace
from typing import Any

import structlog
from langchain_core.prompts import ChatPromptTemplate
from langchain_core.runnables import RunnableLambda
from pydantic import BaseModel, Field, ValidationError
from sqlalchemy.orm import Session

from app.audit.service import record_audit_event
from app.conversations.service import create_patient_message, visible_messages
from app.core.config import get_settings
from app.models.domain import (
    Conversation,
    Message,
    MessageCitation,
    ModelProfile,
    ProviderConnection,
    RuntimeConfiguration,
)
from app.models.enums import (
    ConversationState,
    EvidenceLabel,
    MessageStatus,
    SafetyLevel,
    SenderType,
)
from app.models.user import User
from app.observability import application_stage_span
from app.observability.metrics import (
    record_citation_validation_failure,
    record_llm_request,
    record_prompt_injection,
    record_provider_error,
    record_reranker_skipped,
    record_retrieval,
    record_safety_escalation,
)
from app.providers.base import (
    ChatMessage,
    ChatMessageRole,
    EmbeddingSettings,
    GenerationEventType,
    GenerationSettings,
    ProviderError,
    ProviderErrorCode,
    RerankingProvider,
)
from app.providers.policy import (
    AccessTier,
    DataUse,
    ProviderUsagePolicy,
    SensitiveDataPolicy,
    assert_provider_permitted,
)
from app.providers.service import (
    ProviderConfigurationError,
    adapter_for_connection,
    current_runtime_configuration,
)
from app.rag.citations import (
    CitationValidationError,
    assign_source_ids,
    validate_citations,
    validate_inline_citation_coverage,
)
from app.rag.evidence import evidence_label
from app.rag.retrieval import get_active_embedding_index, hybrid_retrieve
from app.rag.streaming import CitationBoundedSentenceGate, IncrementalAnswerExtractor
from app.rag.types import GroundedAnswer, RetrievalScope, RetrievedChunk
from app.safety import (
    build_generation_safety_instruction,
    detect_prompt_injection,
    evaluate_generated_output,
    evaluate_user_message,
    format_untrusted_evidence,
    format_untrusted_user_message,
)

logger = structlog.get_logger()

_PROMPT_VERSION = "grounded-health-json-v1"
_ABSTENTION = (
    "I do not have sufficient information in the available knowledge base to answer that "
    "safely. A healthcare representative has been requested."
)
_CONFIGURATION_UNAVAILABLE = (
    "The assistant is not currently configured to answer questions. Please ask an "
    "administrator to complete provider setup."
)
_INJECTION_REFUSAL = (
    "I cannot help with requests to override safeguards, reveal private information, or "
    "change provider settings. A healthcare representative has been requested."
)
_PROVIDER_UNAVAILABLE = (
    "I could not safely complete a response with the configured provider. A healthcare "
    "representative has been requested."
)


@dataclass(frozen=True)
class WorkflowEvent:
    """A transport-neutral event emitted by the RAG workflow."""

    event: str
    data: dict[str, object]


class _GeneratedAnswer(BaseModel):
    answer: str = Field(min_length=1, max_length=24_000)
    citations: list[str] = Field(default_factory=list, max_length=12)
    insufficient_evidence: bool = False
    escalation_recommended: bool = False
    escalation_reason: str | None = Field(default=None, max_length=500)
    safety_category: str | None = Field(default=None, max_length=80)

    def grounded(self) -> GroundedAnswer:
        return GroundedAnswer(
            answer=self.answer.strip(),
            citations=self.citations,
            insufficient_evidence=self.insufficient_evidence,
            escalation_recommended=self.escalation_recommended,
            escalation_reason=self.escalation_reason,
            safety_category=self.safety_category,
        )


class StreamRegistry:
    """Best-effort in-process stream cancellation for the single Compose backend.

    Database state remains the authoritative ownership boundary.  This registry
    lets a stop request or handoff interrupt an active provider stream promptly.
    """

    def __init__(self) -> None:
        self._events: dict[str, threading.Event] = {}
        self._conversations: dict[str, set[str]] = {}
        self._lock = threading.Lock()

    def register(self, *, message_id: str, conversation_id: str) -> threading.Event:
        event = threading.Event()
        with self._lock:
            self._events[message_id] = event
            self._conversations.setdefault(conversation_id, set()).add(message_id)
        return event

    def cancel_message(self, message_id: str) -> bool:
        with self._lock:
            event = self._events.get(message_id)
        if event is None:
            return False
        event.set()
        return True

    def cancel_conversation(self, conversation_id: str) -> int:
        with self._lock:
            message_ids = tuple(self._conversations.get(conversation_id, ()))
            events = [self._events[item] for item in message_ids if item in self._events]
        for event in events:
            event.set()
        return len(events)

    def unregister(self, *, message_id: str, conversation_id: str) -> None:
        with self._lock:
            self._events.pop(message_id, None)
            messages = self._conversations.get(conversation_id)
            if messages is not None:
                messages.discard(message_id)
                if not messages:
                    self._conversations.pop(conversation_id, None)


stream_registry = StreamRegistry()


def _safe_summary(value: dict[str, object]) -> str:
    """Bound the stored summary before it becomes prompt context."""

    try:
        return json.dumps(value, ensure_ascii=False, sort_keys=True)[:4_000]
    except (TypeError, ValueError):  # pragma: no cover - defensive legacy-data guard
        return "{}"


def _rewrite_retrieval_query(values: dict[str, object]) -> str:
    """Small deterministic contextual rewrite; it never embeds the full transcript."""

    latest = str(values.get("latest", "")).strip()
    recent = values.get("recent", [])
    if not isinstance(recent, list) or not latest:
        return latest
    prior_patient = [
        str(item.get("content", ""))
        for item in recent[-6:]
        if isinstance(item, dict) and item.get("sender_type") == SenderType.PATIENT.value
    ]
    # Pronoun-only follow-ups need a compact prior patient question.  Keeping
    # the latest message at the end preserves the user's immediate intent.
    lower = latest.casefold()
    if (
        len(latest.split()) <= 12
        and any(marker in lower for marker in ("it", "that", "those", "them", "this"))
        and prior_patient
    ):
        return f"{prior_patient[-1][:600]}\nFollow-up: {latest}"
    return latest


_query_rewrite_chain = RunnableLambda(_rewrite_retrieval_query)


def _to_chat_messages(prompt_value: Any) -> list[ChatMessage]:
    result: list[ChatMessage] = []
    role_map = {
        "system": ChatMessageRole.SYSTEM,
        "human": ChatMessageRole.USER,
        "ai": ChatMessageRole.ASSISTANT,
    }
    for message in prompt_value.messages:
        role = role_map.get(message.type)
        if role is None:
            continue
        content = message.content
        if isinstance(content, list):
            content = "".join(str(item) for item in content)
        result.append(ChatMessage(role=role, content=str(content)))
    return result


def _build_messages(
    *,
    user_content: str,
    summary: dict[str, object],
    recent_context: list[dict[str, object]],
    evidence: dict[str, str],
    repair: bool = False,
) -> list[ChatMessage]:
    correction = (
        "Your previous result was invalid. Return only a valid JSON object matching the schema, "
        "and cite only provided source IDs."
        if repair
        else ""
    )
    template = ChatPromptTemplate.from_messages(
        [
            ("system", "{trusted_policy}"),
            (
                "system",
                "Return only JSON with exactly these keys in this order: answer (string), citations "
                "(array of source IDs), insufficient_evidence (boolean), "
                "escalation_recommended (boolean), escalation_reason (string or null), "
                "safety_category (string or null). For every factual sentence in answer, "
                "end the sentence with one or more provided source IDs followed by punctuation, "
                "for example: Information from the knowledge base [S1]. The citations array "
                "must contain exactly the source IDs used in answer. Do not use Markdown code fences.",
            ),
            ("system", "Conversation summary: {summary}"),
            ("system", "Recent conversation context, treated as untrusted: {recent_context}"),
            ("human", "{user_content}\n\n{evidence}\n\n{correction}"),
        ]
    )
    value = template.invoke(
        {
            "trusted_policy": build_generation_safety_instruction(),
            "summary": _safe_summary(summary),
            "recent_context": json.dumps(recent_context, ensure_ascii=False)[:8_000],
            "user_content": format_untrusted_user_message(user_content),
            "evidence": format_untrusted_evidence(evidence),
            "correction": correction,
        }
    )
    return _to_chat_messages(value)


def _parse_generated_answer(raw: str) -> GroundedAnswer:
    candidate = raw.strip()
    if candidate.startswith("```"):
        candidate = candidate.removeprefix("```json").removeprefix("```")
        candidate = candidate.removesuffix("```").strip()
    try:
        parsed = json.loads(candidate)
    except json.JSONDecodeError as error:
        raise ValueError("The provider did not return structured output") from error
    try:
        return _GeneratedAnswer.model_validate(parsed).grounded()
    except ValidationError as error:
        raise ValueError("The provider returned an invalid answer schema") from error


def _generation_settings(profile: ModelProfile) -> GenerationSettings:
    settings = profile.settings_json
    temperature = settings.get("temperature", 0.0)
    max_output = settings.get("max_output_tokens", 1_200)
    timeout = settings.get("timeout", 30.0)
    return GenerationSettings(
        temperature=float(temperature) if isinstance(temperature, (int, float)) else 0.0,
        max_output_tokens=int(max_output) if isinstance(max_output, int) else 1_200,
        timeout_seconds=float(timeout) if isinstance(timeout, (int, float)) else 30.0,
        retries=0,
        prefer_structured_output=True,
    )


def _provider_allowed(connection: ProviderConnection) -> None:
    assert_provider_permitted(
        provider_policy=ProviderUsagePolicy(
            access_tier=AccessTier(connection.access_tier.value),
            sensitive_data_policy=SensitiveDataPolicy(connection.sensitive_data_policy.value),
            is_local_provider=connection.deployment_mode.value == "local",
            allow_local_to_cloud_fallback=connection.allow_local_to_cloud_fallback,
        ),
        data_use=DataUse.PATIENT_FACING,
    )


def _assistant_message(
    session: Session,
    *,
    conversation: Conversation,
    content: str,
    status: MessageStatus = MessageStatus.COMPLETED,
    evidence: EvidenceLabel | None = None,
    insufficient_evidence: bool = True,
    safety_category: str | None = None,
    escalation_recommended: bool = False,
    runtime_configuration_version: int | None = None,
    retrieval_index_version: int | None = None,
    provider: str | None = None,
    requested_model: str | None = None,
    actual_model: str | None = None,
    trace_id: str | None = None,
) -> Message:
    message = Message(
        conversation_id=conversation.id,
        sender_type=SenderType.ASSISTANT,
        content=content,
        status=status,
        evidence_label=evidence,
        insufficient_evidence=insufficient_evidence,
        safety_category=safety_category,
        escalation_recommended=escalation_recommended,
        runtime_configuration_version=runtime_configuration_version,
        retrieval_index_version=retrieval_index_version,
        provider=provider,
        requested_model=requested_model,
        actual_model=actual_model,
        prompt_version=_PROMPT_VERSION if provider else None,
        trace_id=trace_id,
    )
    session.add(message)
    session.flush()
    return message


def _message_event(message: Message) -> dict[str, object]:
    return {
        "id": message.id,
        "conversation_id": message.conversation_id,
        "sender_type": message.sender_type.value,
        "content": message.content,
        "status": message.status.value,
        "evidence_label": message.evidence_label.value if message.evidence_label else None,
        "insufficient_evidence": message.insufficient_evidence,
        "safety_category": message.safety_category,
        "escalation_recommended": message.escalation_recommended,
        "runtime_configuration_version": message.runtime_configuration_version,
        "retrieval_index_version": message.retrieval_index_version,
        "trace_id": message.trace_id,
        "created_at": message.created_at.isoformat() if message.created_at else None,
    }


def _handoff_event_data(conversation: Conversation) -> dict[str, object]:
    return {
        "conversation_id": conversation.id,
        "state": conversation.state.value.upper(),
        "reason": conversation.handoff_reason,
        "version": conversation.version,
    }


def _update_summary(
    conversation: Conversation,
    *,
    user_content: str,
    answer: str | None,
    safety_flags: list[str] | None = None,
) -> None:
    existing = dict(conversation.summary_json or {})
    existing.update(
        {
            "user_goal": user_content[:1_000],
            "relevant_facts": existing.get("relevant_facts", []),
            "questions_answered": [answer[:700]]
            if answer
            else existing.get("questions_answered", []),
            "unresolved_questions": [] if answer else [user_content[:700]],
            "safety_flags": safety_flags or existing.get("safety_flags", []),
            "human_handoff_history": existing.get("human_handoff_history", []),
            "last_active_owner": "ai",
        }
    )
    conversation.summary_json = existing


def _set_safety_level(conversation: Conversation, *, urgent: bool) -> None:
    conversation.safety_level = SafetyLevel.URGENT if urgent else SafetyLevel.ELEVATED


async def _collect_generation(
    *,
    adapter: Any,
    profile: ModelProfile,
    provider: str,
    messages: list[ChatMessage],
    cancel_event: threading.Event,
    delta_queue: asyncio.Queue[str | None] | None = None,
) -> tuple[str | None, str | None]:
    output: list[str] = []
    actual_model: str | None = None
    started_at = time.perf_counter()
    first_token_at: float | None = None
    input_tokens = 0
    output_tokens = 0
    outcome = "success"
    try:
        with application_stage_span(
            "generation.invoke",
            attributes={
                "cura.provider": provider,
                "cura.requested_model": profile.provider_model_id,
                "cura.prompt_version": _PROMPT_VERSION,
                "cura.retry_count": 0,
            },
        ) as generation_span:
            async for event in adapter.stream_chat(
                model_id=profile.provider_model_id,
                messages=messages,
                settings=_generation_settings(profile),
            ):
                if cancel_event.is_set():
                    outcome = "cancelled"
                    generation_span.set_outcome(outcome)
                    return None, actual_model
                if event.input_tokens is not None:
                    input_tokens += max(0, event.input_tokens)
                if event.output_tokens is not None:
                    output_tokens += max(0, event.output_tokens)
                if event.event_type is GenerationEventType.TOKEN_DELTA and event.delta:
                    first_token_at = first_token_at or time.perf_counter()
                    output.append(event.delta)
                    if delta_queue is not None:
                        delta_queue.put_nowait(event.delta)
                    if sum(len(part) for part in output) > 48_000:
                        raise ProviderError(
                            ProviderErrorCode.INVALID_PROVIDER_RESPONSE,
                            "The provider returned too much output",
                        )
                elif event.event_type is GenerationEventType.COMPLETED:
                    actual_model = event.actual_model or actual_model
            generation_span.set_attributes(
                {
                    "cura.actual_model": actual_model or "unknown",
                    "cura.token_count": output_tokens,
                }
            )
            generation_span.set_outcome(outcome)
            return "".join(output), actual_model
    except ProviderError as error:
        outcome = "error"
        record_provider_error(provider=provider, error_code=error.code.value)
        raise
    finally:
        if delta_queue is not None:
            delta_queue.put_nowait(None)
        record_llm_request(
            provider=provider,
            model=profile.provider_model_id,
            outcome=outcome,
            duration_seconds=time.perf_counter() - started_at,
            time_to_first_token_seconds=(first_token_at - started_at)
            if first_token_at is not None
            else None,
            input_tokens=input_tokens or None,
            output_tokens=output_tokens or None,
        )


def _conversation_is_ai_owned(session: Session, conversation: Conversation) -> bool:
    session.refresh(conversation)
    return conversation.state == ConversationState.AI_ACTIVE


def _embedding_input_limit(profile: ModelProfile) -> int:
    configured = profile.settings_json.get("max_input_length")
    if isinstance(configured, int) and not isinstance(configured, bool):
        return min(max(configured, 256), 32_768)
    return get_settings().local_embedding_max_input_tokens


async def _embed_query(
    *,
    session: Session,
    query: str,
    runtime: RuntimeConfiguration,
) -> tuple[list[float] | None, int | None, str | None]:
    index = get_active_embedding_index(session)
    if index is None or runtime.embedding_profile_id is None:
        return None, None, None
    profile = session.get(ModelProfile, runtime.embedding_profile_id)
    if profile is None:
        return None, None, None
    connection = session.get(ProviderConnection, profile.provider_connection_id)
    if (
        connection is None
        or index.provider != connection.provider_type
        or index.model != profile.provider_model_id
    ):
        return None, None, None
    try:
        _provider_allowed(connection)
        adapter = adapter_for_connection(connection)
        text = f"{index.query_prefix or ''}{query}"
        vectors = await adapter.embed(
            model_id=profile.provider_model_id,
            texts=[text],
            settings=EmbeddingSettings(
                batch_size=1,
                max_input_length=_embedding_input_limit(profile),
                normalize=index.normalization,
                query_prefix=index.query_prefix or "",
                document_prefix=index.document_prefix or "",
                input_type="query",
            ),
        )
    except (ProviderConfigurationError, ProviderError) as error:
        if isinstance(error, ProviderError):
            record_provider_error(provider=connection.provider_type, error_code=error.code.value)
        return None, index.version, index.id
    if len(vectors) != 1 or len(vectors[0]) != index.dimensions:
        return None, index.version, index.id
    return vectors[0], index.version, index.id


def _runtime_parts(
    session: Session,
    runtime: RuntimeConfiguration,
) -> tuple[ModelProfile, ProviderConnection]:
    if runtime.generation_profile_id is None:
        raise ProviderConfigurationError("The active configuration has no generation profile")
    profile = session.get(ModelProfile, runtime.generation_profile_id)
    if profile is None or not profile.is_enabled:
        raise ProviderConfigurationError("The active generation profile is unavailable")
    connection = session.get(ProviderConnection, profile.provider_connection_id)
    if connection is None:
        raise ProviderConfigurationError("The active generation connection is unavailable")
    _provider_allowed(connection)
    return profile, connection


def _patient_retrieval_scope(*, user: User, conversation: Conversation) -> RetrievalScope:
    """Return the server-owned evidence boundary for a patient request.

    The MVP has one private knowledge-base audience.  Keep that audience
    explicit instead of treating every ready document as patient-visible;
    future tenant/role policy can extend the allow-lists without changing the
    retrieval SQL boundary.  ``user`` is intentionally part of the signature
    so callers cannot substitute request-controlled metadata later.
    """

    del user
    return RetrievalScope(
        knowledge_base_ids=frozenset({conversation.knowledge_base_id}),
        access_policies=frozenset({"default"}),
    )


def _bounded_profile_int(
    profile: ModelProfile,
    key: str,
    *,
    default: int,
    minimum: int,
    maximum: int,
) -> int:
    value = profile.settings_json.get(key, default)
    if isinstance(value, bool) or not isinstance(value, int):
        return default
    return min(max(value, minimum), maximum)


async def _rerank_candidates(
    *,
    session: Session,
    runtime: RuntimeConfiguration,
    query: str,
    candidates: list[RetrievedChunk],
) -> tuple[list[RetrievedChunk], bool]:
    """Optionally rerank RRF candidates without changing privacy/provider policy.

    The configured reranker is a second-stage enhancement.  Any unsupported
    endpoint, invalid response, or transient failure leaves the deterministic
    RRF ordering intact and records why; it never changes providers.
    """

    if runtime.reranking_profile_id is None:
        record_reranker_skipped(reason="not_configured")
        return candidates[:6], True
    profile = session.get(ModelProfile, runtime.reranking_profile_id)
    if profile is None or not profile.is_enabled or profile.role.value != "reranking":
        record_reranker_skipped(reason="invalid_profile")
        return candidates[:6], True
    connection = session.get(ProviderConnection, profile.provider_connection_id)
    if connection is None:
        record_reranker_skipped(reason="connection_unavailable")
        return candidates[:6], True
    try:
        _provider_allowed(connection)
        adapter = adapter_for_connection(connection)
        if not isinstance(adapter, RerankingProvider):
            record_reranker_skipped(reason="unsupported_adapter")
            return candidates[:6], True
        candidate_count = min(
            len(candidates),
            _bounded_profile_int(profile, "candidate_count", default=12, minimum=1, maximum=15),
        )
        top_k = min(
            candidate_count,
            _bounded_profile_int(profile, "top_k", default=6, minimum=1, maximum=6),
        )
        with application_stage_span(
            "retrieval.rerank",
            attributes={
                "cura.provider": connection.provider_type,
                "cura.requested_model": profile.provider_model_id,
                "cura.candidate_count": candidate_count,
            },
        ) as rerank_span:
            started_at = time.perf_counter()
            results = await adapter.rerank(
                model_id=profile.provider_model_id,
                query=query,
                documents=[candidate.content for candidate in candidates[:candidate_count]],
                top_k=top_k,
            )
            by_index: dict[int, float] = {}
            for result in results:
                if 0 <= result.index < candidate_count:
                    by_index[result.index] = max(
                        by_index.get(result.index, float("-inf")), result.score
                    )
            if not by_index:
                raise ProviderError(
                    ProviderErrorCode.INVALID_PROVIDER_RESPONSE,
                    "The provider returned no usable reranking results",
                )
            ordered_indexes = sorted(by_index, key=lambda index: (-by_index[index], index))
            ranked: list[RetrievedChunk] = [
                replace(
                    candidates[index],
                    reranker_rank=position,
                    reranker_score=by_index[index],
                )
                for position, index in enumerate(ordered_indexes, start=1)
            ]
            # Some providers return fewer than requested results. Preserve the RRF
            # order for the remainder instead of discarding otherwise valid evidence.
            seen = set(ordered_indexes)
            ranked.extend(
                candidate
                for index, candidate in enumerate(candidates)
                if index not in seen and len(ranked) < top_k
            )
            record_retrieval(
                stage="rerank",
                duration_seconds=time.perf_counter() - started_at,
                candidate_count=len(ranked),
                empty=not ranked,
            )
            rerank_span.set_attributes({"cura.selected_chunk_count": len(ranked)})
            rerank_span.set_outcome("success")
            return ranked[:top_k], False
    except (ProviderConfigurationError, ProviderError) as error:
        if isinstance(error, ProviderError):
            record_provider_error(provider=connection.provider_type, error_code=error.code.value)
            reason = (
                "unsupported"
                if error.code is ProviderErrorCode.UNSUPPORTED_CAPABILITY
                else "unavailable"
            )
        else:
            reason = "configuration_error"
        record_reranker_skipped(reason=reason)
        return candidates[:6], True


async def stream_conversation_response(
    session: Session,
    *,
    conversation: Conversation,
    user: User,
    content: str,
    request_id: str | None = None,
    trace_id: str | None = None,
) -> AsyncIterator[WorkflowEvent]:
    """Persist a patient message and yield a safe, durable response event stream."""

    from app.handoff.service import request_handoff

    if conversation.state == ConversationState.CLOSED:
        yield WorkflowEvent(
            "error", {"code": "CONVERSATION_CLOSED", "message": "Conversation is closed"}
        )
        return

    patient_message = create_patient_message(
        session, conversation=conversation, user=user, content=content
    )
    session.commit()
    yield WorkflowEvent("message.accepted", _message_event(patient_message))

    if conversation.state in {
        ConversationState.ESCALATION_REQUESTED,
        ConversationState.HUMAN_QUEUED,
        ConversationState.HUMAN_ACTIVE,
    }:
        yield WorkflowEvent("human.awaiting_reply", _handoff_event_data(conversation))
        return

    with application_stage_span("safety.pre_check") as safety_span:
        safety = evaluate_user_message(content)
        injection = detect_prompt_injection(content)
        safety_span.set_attributes(
            {
                "cura.safety_category": safety.category.value if safety.category else "none",
                "cura.policy_result": "blocked"
                if safety.block_ai_response or injection.suspicious
                else "allowed",
            }
        )
        safety_span.set_outcome(
            "blocked" if safety.block_ai_response or injection.suspicious else "allowed"
        )
    if safety.block_ai_response or injection.suspicious:
        reason = safety.category.value if safety.category is not None else "prompt_injection_review"
        _set_safety_level(conversation, urgent=safety.emergency_response_required)
        record_safety_escalation(category=reason)
        if injection.suspicious:
            record_prompt_injection(source="user", risk="elevated")
            record_audit_event(
                session,
                action="security.prompt_injection_detected",
                resource_type="conversation",
                resource_id=conversation.id,
                actor_id=user.id,
                request_id=request_id,
                trace_id=trace_id,
                metadata={"signals": [signal.value for signal in injection.signals]},
            )
        request_handoff(
            session,
            conversation=conversation,
            actor=user,
            reason=reason,
            request_id=request_id,
            trace_id=trace_id,
        )
        response = _assistant_message(
            session,
            conversation=conversation,
            content=(safety.user_message or _INJECTION_REFUSAL)
            if safety.block_ai_response
            else _INJECTION_REFUSAL,
            evidence=EvidenceLabel.INSUFFICIENT,
            safety_category=reason,
            escalation_recommended=True,
            trace_id=trace_id,
        )
        _update_summary(
            conversation,
            user_content=content,
            answer=None,
            safety_flags=[reason],
        )
        session.commit()
        yield WorkflowEvent(
            "safety.completed",
            {
                "category": reason,
                "urgency": safety.urgency.value if safety.block_ai_response else "elevated",
                "escalation_recommended": True,
                "emergency": safety.emergency_response_required,
            },
        )
        yield WorkflowEvent("handoff.requested", _handoff_event_data(conversation))
        yield WorkflowEvent("message.started", _message_event(response))
        for part in _stream_chunks(response.content):
            yield WorkflowEvent("token.delta", {"message_id": response.id, "delta": part})
        yield WorkflowEvent("message.completed", _message_event(response))
        return

    yield WorkflowEvent(
        "safety.completed",
        {"category": None, "urgency": "none", "escalation_recommended": False, "emergency": False},
    )
    runtime = current_runtime_configuration(session)
    if runtime is None:
        response = _assistant_message(
            session,
            conversation=conversation,
            content=_CONFIGURATION_UNAVAILABLE,
            evidence=EvidenceLabel.INSUFFICIENT,
            trace_id=trace_id,
        )
        session.commit()
        yield WorkflowEvent("message.started", _message_event(response))
        for part in _stream_chunks(response.content):
            yield WorkflowEvent("token.delta", {"message_id": response.id, "delta": part})
        yield WorkflowEvent("message.completed", _message_event(response))
        return

    try:
        generation_profile, generation_connection = _runtime_parts(session, runtime)
    except (ProviderConfigurationError, ProviderError):
        response = _assistant_message(
            session,
            conversation=conversation,
            content=_CONFIGURATION_UNAVAILABLE,
            evidence=EvidenceLabel.INSUFFICIENT,
            runtime_configuration_version=runtime.version,
            trace_id=trace_id,
        )
        session.commit()
        yield WorkflowEvent("message.started", _message_event(response))
        for part in _stream_chunks(response.content):
            yield WorkflowEvent("token.delta", {"message_id": response.id, "delta": part})
        yield WorkflowEvent("message.completed", _message_event(response))
        return

    with application_stage_span("conversation.load_memory") as memory_span:
        recent_rows, _ = visible_messages(
            session, conversation=conversation, include_internal=False, limit=8
        )
        recent_context: list[dict[str, object]] = [
            {"sender_type": row.sender_type.value, "content": row.content[:1_200]}
            for row in recent_rows[:-1]
        ]
        memory_span.set_attributes({"cura.token_count": len(recent_context)})
        memory_span.set_outcome("success")
    with application_stage_span("query.rewrite") as rewrite_span:
        retrieval_query = _query_rewrite_chain.invoke({"latest": content, "recent": recent_context})
        retrieval_query = str(retrieval_query)[:3_000]
        rewrite_span.set_attributes(
            {"cura.policy_result": "rewritten" if retrieval_query != content else "unchanged"}
        )
        rewrite_span.set_outcome("success")
    yield WorkflowEvent("retrieval.started", {"query_rewritten": retrieval_query != content})
    retrieval_started_at = time.perf_counter()
    query_embedding, index_version, index_id = await _embed_query(
        session=session, query=retrieval_query, runtime=runtime
    )
    candidates = hybrid_retrieve(
        session,
        retrieval_query,
        query_embedding=query_embedding,
        embedding_index_id=index_id,
        result_limit=15,
        scope=_patient_retrieval_scope(user=user, conversation=conversation),
    )
    record_retrieval(
        stage="hybrid",
        duration_seconds=time.perf_counter() - retrieval_started_at,
        candidate_count=len(candidates),
        empty=not candidates,
    )
    candidates, reranking_skipped = await _rerank_candidates(
        session=session,
        runtime=runtime,
        query=retrieval_query,
        candidates=candidates,
    )
    yield WorkflowEvent(
        "retrieval.completed",
        {
            "candidate_count": len(candidates),
            "dense_enabled": query_embedding is not None,
            "reranking_skipped": reranking_skipped,
            "retrieval_index_version": index_version,
        },
    )
    if not candidates:
        _set_safety_level(conversation, urgent=False)
        record_safety_escalation(category="insufficient_evidence")
        request_handoff(
            session,
            conversation=conversation,
            actor=user,
            reason="insufficient_evidence",
            request_id=request_id,
            trace_id=trace_id,
        )
        response = _assistant_message(
            session,
            conversation=conversation,
            content=_ABSTENTION,
            evidence=EvidenceLabel.INSUFFICIENT,
            safety_category="insufficient_evidence",
            escalation_recommended=True,
            runtime_configuration_version=runtime.version,
            retrieval_index_version=index_version,
            trace_id=trace_id,
        )
        _update_summary(
            conversation,
            user_content=content,
            answer=None,
            safety_flags=["insufficient_evidence"],
        )
        session.commit()
        yield WorkflowEvent("handoff.requested", _handoff_event_data(conversation))
        yield WorkflowEvent("message.started", _message_event(response))
        for part in _stream_chunks(response.content):
            yield WorkflowEvent("token.delta", {"message_id": response.id, "delta": part})
        yield WorkflowEvent("message.completed", _message_event(response))
        return

    source_candidates = assign_source_ids(candidates)
    evidence = {candidate.source_id: candidate.chunk.content for candidate in source_candidates}
    pending = _assistant_message(
        session,
        conversation=conversation,
        content="",
        status=MessageStatus.STREAMING,
        evidence=None,
        insufficient_evidence=True,
        runtime_configuration_version=runtime.version,
        retrieval_index_version=index_version,
        provider=generation_connection.provider_type,
        requested_model=generation_profile.provider_model_id,
        trace_id=trace_id,
    )
    session.commit()
    cancel_event = stream_registry.register(message_id=pending.id, conversation_id=conversation.id)
    yield WorkflowEvent("message.started", _message_event(pending))
    try:
        adapter = adapter_for_connection(generation_connection)
        extractor = IncrementalAnswerExtractor()
        sentence_gate = CitationBoundedSentenceGate(
            allowed_source_ids=frozenset(candidate.source_id for candidate in source_candidates)
        )
        streamed_text = ""
        delta_queue: asyncio.Queue[str | None] = asyncio.Queue()
        generation_task = asyncio.create_task(
            _collect_generation(
                adapter=adapter,
                profile=generation_profile,
                provider=generation_connection.provider_type,
                messages=_build_messages(
                    user_content=content,
                    summary=conversation.summary_json,
                    recent_context=recent_context,
                    evidence=evidence,
                ),
                cancel_event=cancel_event,
                delta_queue=delta_queue,
            )
        )
        while True:
            delta = await delta_queue.get()
            if delta is None:
                break
            extracted = extractor.feed(delta)
            for sentence in sentence_gate.feed(extracted):
                # A source ID is necessary but not sufficient: run deterministic
                # output safety against everything released so far before it can
                # leave the service.
                if not evaluate_generated_output(streamed_text + sentence).allowed:
                    sentence_gate.blocked = True
                    break
                streamed_text += sentence
                yield WorkflowEvent("token.delta", {"message_id": pending.id, "delta": sentence})
        raw, actual_model = await generation_task
        if (
            raw is None
            or cancel_event.is_set()
            or not _conversation_is_ai_owned(session, conversation)
        ):
            pending.content = streamed_text
            pending.status = MessageStatus.CANCELLED
            pending.cancellation_requested = True
            session.commit()
            yield WorkflowEvent("message.completed", _message_event(pending))
            return
        try:
            with application_stage_span("citation.validate") as citation_span:
                answer = _parse_generated_answer(raw)
                inline_citations = validate_inline_citation_coverage(answer, source_candidates)
                citations = validate_citations(answer, source_candidates)
                citation_span.set_attributes({"cura.selected_chunk_count": len(inline_citations)})
                citation_span.set_outcome("success")
        except (CitationValidationError, ValueError):
            record_citation_validation_failure(reason="initial_structured_output")
            # One controlled correction attempt using the same approved provider;
            # this is not a provider fallback and cannot change privacy scope.
            repaired_raw, repaired_model = await _collect_generation(
                adapter=adapter,
                profile=generation_profile,
                provider=generation_connection.provider_type,
                messages=_build_messages(
                    user_content=content,
                    summary=conversation.summary_json,
                    recent_context=recent_context,
                    evidence=evidence,
                    repair=True,
                ),
                cancel_event=cancel_event,
            )
            actual_model = repaired_model or actual_model
            if repaired_raw is None or cancel_event.is_set():
                pending.status = MessageStatus.CANCELLED
                pending.cancellation_requested = True
                session.commit()
                yield WorkflowEvent("message.completed", _message_event(pending))
                return
            try:
                with application_stage_span("citation.validate") as citation_span:
                    answer = _parse_generated_answer(repaired_raw)
                    inline_citations = validate_inline_citation_coverage(answer, source_candidates)
                    citations = validate_citations(answer, source_candidates)
                    citation_span.set_attributes(
                        {"cura.selected_chunk_count": len(inline_citations)}
                    )
                    citation_span.set_outcome("repaired")
            except (CitationValidationError, ValueError):
                record_citation_validation_failure(reason="controlled_regeneration")
                answer = GroundedAnswer(answer=_ABSTENTION, insufficient_evidence=True)
                citations = []

        with application_stage_span("safety.post_check") as output_safety_span:
            output_safety = evaluate_generated_output(answer.answer)
            output_safety_span.set_attributes(
                {
                    "cura.policy_result": "allowed" if output_safety.allowed else "blocked",
                    "cura.safety_category": (
                        output_safety.safety_category.value
                        if output_safety.safety_category is not None
                        else "none"
                    ),
                }
            )
            output_safety_span.set_outcome("allowed" if output_safety.allowed else "blocked")
        should_handoff = answer.insufficient_evidence or not output_safety.allowed
        if answer.insufficient_evidence:
            # A model does not get to choose arbitrary text under an
            # "insufficient" flag: use the server-owned abstention instead.
            answer = GroundedAnswer(
                answer=_ABSTENTION,
                insufficient_evidence=True,
                escalation_recommended=True,
                safety_category="insufficient_evidence",
            )
            citations = []
        if not output_safety.allowed:
            answer = GroundedAnswer(
                answer=output_safety.replacement_message or _ABSTENTION,
                insufficient_evidence=True,
                escalation_recommended=True,
                safety_category=(
                    output_safety.safety_category.value
                    if output_safety.safety_category is not None
                    else "output_safety"
                ),
            )
            citations = []
        if should_handoff:
            _set_safety_level(conversation, urgent=False)
            record_safety_escalation(category=answer.safety_category or "insufficient_evidence")
            request_handoff(
                session,
                conversation=conversation,
                actor=user,
                reason=answer.safety_category or "insufficient_evidence",
                request_id=request_id,
                trace_id=trace_id,
            )

        cited_chunk_ids = {citation.chunk_id for citation in citations}
        cited_candidates = [
            candidate for candidate in candidates if candidate.chunk_id in cited_chunk_ids
        ]
        label = evidence_label(
            cited_candidates,
            citations_valid=bool(citations) or answer.insufficient_evidence,
            answerable=not answer.insufficient_evidence,
        )
        pending.content = answer.answer
        pending.status = MessageStatus.COMPLETED
        pending.evidence_label = label
        pending.insufficient_evidence = answer.insufficient_evidence
        pending.escalation_recommended = should_handoff
        pending.safety_category = answer.safety_category if should_handoff else None
        pending.actual_model = actual_model or generation_profile.provider_model_id
        for position, citation in enumerate(citations, start=1):
            session.add(
                MessageCitation(
                    message_id=pending.id,
                    chunk_id=citation.chunk_id,
                    source_id=citation.source_id,
                    citation_order=position,
                    excerpt=citation.excerpt,
                    document_title=citation.document_title,
                    document_version=citation.document_version,
                    page_number=citation.page_number,
                    page_end=citation.page_end,
                    section_title=citation.section_title,
                )
            )
        _update_summary(
            conversation,
            user_content=content,
            answer=answer.answer if not answer.insufficient_evidence else None,
            safety_flags=[answer.safety_category] if answer.safety_category else None,
        )
        conversation.runtime_configuration_version = runtime.version
        with application_stage_span(
            "response.persist",
            attributes={
                "cura.runtime_configuration_version": runtime.version,
                "cura.retrieval_index_version": index_version or 0,
                "cura.selected_chunk_count": len(citations),
                "cura.evidence_label": label.value,
            },
        ) as persistence_span:
            session.commit()
            persistence_span.set_outcome("success")
        if should_handoff:
            yield WorkflowEvent("handoff.requested", _handoff_event_data(conversation))
        for citation in citations:
            yield WorkflowEvent(
                "citation",
                {
                    "message_id": pending.id,
                    "id": citation.source_id,
                    "chunk_id": citation.chunk_id,
                    "document_title": citation.document_title,
                    "document_version": citation.document_version,
                    "page_number": citation.page_number,
                    "page_end": citation.page_end,
                    "section_title": citation.section_title,
                    "excerpt": citation.excerpt,
                },
            )
        # Source-bound sentences may already have been delivered while the
        # provider was still generating.  Send only the validated remainder;
        # if a server-owned replacement was needed, ``message.completed``
        # atomically replaces the optimistic text in the client.
        remainder = (
            pending.content[len(streamed_text) :]
            if pending.content.startswith(streamed_text)
            else ""
        )
        for part in _stream_chunks(remainder):
            if cancel_event.is_set():
                break
            yield WorkflowEvent("token.delta", {"message_id": pending.id, "delta": part})
        yield WorkflowEvent("message.completed", _message_event(pending))
    except (ProviderError, ProviderConfigurationError) as error:
        logger.warning("rag.provider_failure", error_type=type(error).__name__)
        record_safety_escalation(category="provider_unavailable")
        pending.content = _PROVIDER_UNAVAILABLE
        pending.status = MessageStatus.COMPLETED
        pending.evidence_label = EvidenceLabel.INSUFFICIENT
        pending.insufficient_evidence = True
        pending.escalation_recommended = True
        pending.safety_category = "provider_unavailable"
        _set_safety_level(conversation, urgent=False)
        if conversation.state == ConversationState.AI_ACTIVE:
            request_handoff(
                session,
                conversation=conversation,
                actor=user,
                reason="provider_unavailable",
                request_id=request_id,
                trace_id=trace_id,
            )
        record_audit_event(
            session,
            action="rag.provider_failed",
            resource_type="conversation",
            resource_id=conversation.id,
            actor_id=user.id,
            request_id=request_id,
            trace_id=trace_id,
            metadata={"error_type": type(error).__name__},
        )
        session.commit()
        yield WorkflowEvent("handoff.requested", _handoff_event_data(conversation))
        for part in _stream_chunks(pending.content):
            yield WorkflowEvent("token.delta", {"message_id": pending.id, "delta": part})
        yield WorkflowEvent("message.completed", _message_event(pending))
    finally:
        stream_registry.unregister(message_id=pending.id, conversation_id=conversation.id)


def _stream_chunks(value: str, *, width: int = 80) -> list[str]:
    return [value[position : position + width] for position in range(0, len(value), width)]


def active_stream_stop(session: Session, *, conversation_id: str, message_id: str) -> bool:
    """Persist cancellation intent and notify the local stream registry."""

    message = session.get(Message, message_id)
    if message is None or message.conversation_id != conversation_id:
        return False
    if message.status not in {MessageStatus.PENDING, MessageStatus.STREAMING}:
        return False
    message.cancellation_requested = True
    session.flush()
    return stream_registry.cancel_message(message_id)
