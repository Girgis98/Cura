"""Application-owned, citation-validated RAG chat orchestration.

LangChain is intentionally used for prompt/runnable composition while durable
state, safety, ownership, privacy, and citations remain explicit application
concerns.  The model never receives authority to change any of those concerns.
"""

from __future__ import annotations

import asyncio
import threading
import time
from collections.abc import AsyncIterator
from dataclasses import dataclass, replace
from typing import Any

import structlog
from sqlalchemy.orm import Session

from app.audit.service import record_audit_event
from app.conversations.intent import classify_message_intent
from app.conversations.service import create_patient_message, visible_messages
from app.core.config import get_settings
from app.models.domain import (
    Conversation,
    EmbeddingIndex,
    Message,
    MessageCitation,
    ModelProfile,
    ProviderConnection,
    RuntimeConfiguration,
)
from app.models.enums import (
    ConversationState,
    EvidenceLabel,
    MessageResponseKind,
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
    EmbeddingSettings,
    GenerationEventType,
    GenerationSettings,
    ProviderError,
    ProviderErrorCode,
    RerankingProvider,
)
from app.providers.policy import (
    DataUse,
    ProviderUsagePolicy,
    assert_provider_permitted,
)
from app.providers.service import (
    ProviderConfigurationError,
    adapter_for_connection,
    current_runtime_configuration,
)
from app.rag import prompting
from app.rag.citations import (
    CitationValidationError,
    assign_source_ids,
    validate_citations,
    validate_inline_citation_coverage,
)
from app.rag.evidence import (
    add_limited_evidence_notice,
    evidence_label,
    soften_tentative_answer,
)
from app.rag.retrieval import (
    get_active_embedding_index,
    hybrid_retrieve,
    merge_hybrid_results,
)
from app.rag.stream_registry import StreamRegistry as _StreamRegistry
from app.rag.stream_registry import stream_registry as _stream_registry
from app.rag.streaming import CitationBoundedSentenceGate, IncrementalAnswerExtractor
from app.rag.types import GroundedAnswer, RetrievalScope, RetrievedChunk
from app.safety import (
    detect_prompt_injection,
    evaluate_generated_output,
    evaluate_user_message,
)
from app.security import EndpointValidationError

logger = structlog.get_logger()

# Retain the established import surface for routes and extensions while the
# cancellation concern now has a focused home.
StreamRegistry = _StreamRegistry
stream_registry = _stream_registry

_ABSTENTION = (
    "I do not have sufficient information in the available knowledge base to answer that "
    "safely. A healthcare representative has been requested."
)
_CONFIGURATION_UNAVAILABLE = (
    "The assistant is not ready to answer questions yet. Please ask an administrator "
    "to complete provider setup, or talk to a representative."
)
_INJECTION_REFUSAL = (
    "I cannot help with requests to override safeguards, reveal private information, or "
    "change provider settings. A healthcare representative has been requested."
)
_PROVIDER_UNAVAILABLE = (
    "I could not safely complete a response with the configured provider. A healthcare "
    "representative has been requested."
)

# Retrieval can produce a larger candidate set, but the generation prompt uses
# a bounded evidence window. Three sources is the minimum useful context for
# the model when that many distinct, usable chunks exist; the selector still
# passes through fewer candidates rather than inventing evidence.
MIN_PROMPT_EVIDENCE_SOURCES = 3
MAX_PROMPT_EVIDENCE_SOURCES = 6


@dataclass(frozen=True)
class WorkflowEvent:
    """A transport-neutral event emitted by the RAG workflow."""

    event: str
    data: dict[str, object]


def _provider_allowed(connection: ProviderConnection) -> None:
    assert_provider_permitted(
        provider_policy=ProviderUsagePolicy(
            access_tier=connection.access_tier,
            sensitive_data_policy=connection.sensitive_data_policy,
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
    response_kind: MessageResponseKind | str | None = None,
    safety_category: str | None = None,
    escalation_recommended: bool = False,
    runtime_configuration_version: int | None = None,
    retrieval_index_version: int | None = None,
    provider: str | None = None,
    requested_model: str | None = None,
    actual_model: str | None = None,
    trace_id: str | None = None,
) -> Message:
    kind = response_kind.value if isinstance(response_kind, MessageResponseKind) else response_kind
    message = Message(
        conversation_id=conversation.id,
        sender_type=SenderType.ASSISTANT,
        content=content,
        status=status,
        evidence_label=evidence,
        response_kind=kind,
        insufficient_evidence=insufficient_evidence,
        safety_category=safety_category,
        escalation_recommended=escalation_recommended,
        runtime_configuration_version=runtime_configuration_version,
        retrieval_index_version=retrieval_index_version,
        provider=provider,
        requested_model=requested_model,
        actual_model=actual_model,
        prompt_version=prompting.PROMPT_VERSION if provider else None,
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
        "response_kind": message.response_kind,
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
    intent: str | None = None,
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
    if intent:
        existing["last_intent"] = intent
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
    settings: GenerationSettings | None = None,
    prompt_version: str | None = None,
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
                "cura.prompt_version": prompt_version or prompting.PROMPT_VERSION,
                "cura.retry_count": 0,
            },
        ) as generation_span:
            async for event in adapter.stream_chat(
                model_id=profile.provider_model_id,
                messages=messages,
                settings=settings or prompting.generation_settings(profile),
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


async def _decompose_retrieval_queries(
    *,
    adapter: Any,
    profile: ModelProfile,
    provider: str,
    original_user_content: str,
    retrieval_query: str,
    recent_context: list[dict[str, object]],
) -> list[str]:
    """Ask the configured model for bounded complementary retrieval queries.

    Query planning is an optimization, not an authorization or safety
    decision. If the provider cannot produce a valid plan, the deterministic
    contextual rewrite remains the sole retrieval query.
    """

    with application_stage_span(
        "query.decomposition",
        attributes={"cura.prompt_version": prompting.QUERY_DECOMPOSITION_PROMPT_VERSION},
    ) as decomposition_span:
        try:
            raw, _ = await _collect_generation(
                adapter=adapter,
                profile=profile,
                provider=provider,
                messages=prompting.build_query_decomposition_messages(
                    original_user_content=original_user_content,
                    retrieval_query=retrieval_query,
                    recent_context=recent_context,
                ),
                cancel_event=threading.Event(),
                settings=prompting.query_decomposition_settings(profile),
                prompt_version=prompting.QUERY_DECOMPOSITION_PROMPT_VERSION,
            )
            queries = prompting.parse_retrieval_query_plan(raw or "", fallback=retrieval_query)
            decomposition_span.set_attributes({"cura.query_count": len(queries)})
            decomposition_span.set_outcome("success")
            return queries
        except (EndpointValidationError, ProviderConfigurationError, ProviderError):
            decomposition_span.set_attributes({"cura.query_count": 1})
            decomposition_span.set_outcome("fallback")
            return [retrieval_query]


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
    embedding_index: EmbeddingIndex | None = None,
) -> tuple[list[float] | None, int | None, str | None]:
    index = embedding_index or get_active_embedding_index(session)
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
    except (EndpointValidationError, ProviderConfigurationError, ProviderError) as error:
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


def _select_evidence_candidates(
    fused_candidates: list[RetrievedChunk],
    ranked_candidates: list[RetrievedChunk],
    *,
    limit: int,
) -> list[RetrievedChunk]:
    """Choose prompt evidence while preserving a fused lexical anchor.

    Compact local prompts use the reranker leader when available. Wider prompts
    use reranker order, but retain the fusion leader when the reranker would
    otherwise remove it entirely.
    """

    if limit < 1:
        return []
    if limit == 1:
        # When a cross-encoder is configured, its top result is the strongest
        # single-source choice. Falling back to the fused leader is useful only
        # when reranking is unavailable; always preferring the fused leader can
        # discard a more specific section such as a return-precautions table.
        return (ranked_candidates or fused_candidates)[:1]
    selected = list(ranked_candidates[:limit])
    if fused_candidates and all(item.chunk_id != fused_candidates[0].chunk_id for item in selected):
        selected[-1:] = fused_candidates[:1]
    return selected


def _prompt_evidence_limit(profile: ModelProfile) -> int:
    """Return the bounded model-context budget for a generation profile."""

    return _bounded_profile_int(
        profile,
        "max_evidence_sources",
        default=MAX_PROMPT_EVIDENCE_SOURCES,
        minimum=MIN_PROMPT_EVIDENCE_SOURCES,
        maximum=MAX_PROMPT_EVIDENCE_SOURCES,
    )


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
            _bounded_profile_int(
                profile,
                "candidate_count",
                default=12,
                minimum=MIN_PROMPT_EVIDENCE_SOURCES,
                maximum=15,
            ),
        )
        top_k = min(
            candidate_count,
            _bounded_profile_int(
                profile,
                "top_k",
                default=MAX_PROMPT_EVIDENCE_SOURCES,
                minimum=MIN_PROMPT_EVIDENCE_SOURCES,
                maximum=MAX_PROMPT_EVIDENCE_SOURCES,
            ),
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
            evidence=None,
            insufficient_evidence=False,
            response_kind=MessageResponseKind.SAFETY_REFUSAL,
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
    with application_stage_span("conversation.intent") as intent_span:
        intent = classify_message_intent(content)
        intent_span.set_attributes({"cura.intent": intent.category.value})
        intent_span.set_outcome(
            "handled" if intent.handled_without_retrieval else "knowledge_query"
        )
    yield WorkflowEvent("intent.completed", {"category": intent.category.value})
    if intent.handled_without_retrieval:
        response = _assistant_message(
            session,
            conversation=conversation,
            content=intent.response or "How can I help?",
            evidence=None,
            insufficient_evidence=False,
            trace_id=trace_id,
        )
        _update_summary(
            conversation,
            user_content=content,
            answer=response.content,
            safety_flags=None,
            intent=intent.category.value,
        )
        with application_stage_span(
            "response.persist",
            attributes={"cura.selected_chunk_count": 0},
        ) as persistence_span:
            session.commit()
            persistence_span.set_outcome("success")
        yield WorkflowEvent("message.started", _message_event(response))
        for part in _stream_chunks(response.content):
            yield WorkflowEvent("token.delta", {"message_id": response.id, "delta": part})
        yield WorkflowEvent("message.completed", _message_event(response))
        return

    runtime = current_runtime_configuration(session)
    if runtime is None:
        response = _assistant_message(
            session,
            conversation=conversation,
            content=_CONFIGURATION_UNAVAILABLE,
            evidence=None,
            insufficient_evidence=False,
            response_kind=MessageResponseKind.PROVIDER_NOT_CONFIGURED,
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
            evidence=None,
            insufficient_evidence=False,
            response_kind=MessageResponseKind.PROVIDER_NOT_CONFIGURED,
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
        retrieval_query = prompting.query_rewrite_chain.invoke(
            {"latest": content, "recent": recent_context}
        )
        retrieval_query = str(retrieval_query)[:3_000]
        rewrite_span.set_attributes(
            {"cura.policy_result": "rewritten" if retrieval_query != content else "unchanged"}
        )
        rewrite_span.set_outcome("success")

    # A broad question benefits from several complementary search formulations
    # (for example, a topic query plus exact threshold/medication terms). The
    # planner is bounded and fail-safe: a provider or parsing failure simply
    # returns the deterministic rewrite as a one-query plan.
    try:
        decomposition_adapter = adapter_for_connection(generation_connection)
        retrieval_queries = await _decompose_retrieval_queries(
            adapter=decomposition_adapter,
            profile=generation_profile,
            provider=generation_connection.provider_type,
            original_user_content=content,
            retrieval_query=retrieval_query,
            recent_context=recent_context,
        )
    except (EndpointValidationError, ProviderConfigurationError, ProviderError):
        retrieval_queries = [retrieval_query]

    yield WorkflowEvent(
        "retrieval.started",
        {
            "query_rewritten": retrieval_query != content,
            "query_count": len(retrieval_queries),
        },
    )
    retrieval_started_at = time.perf_counter()
    embedding_index = get_active_embedding_index(session)
    result_sets: list[list[RetrievedChunk]] = []
    index_version: int | None = None
    index_id: str | None = None
    dense_enabled = False
    retrieval_scope = _patient_retrieval_scope(user=user, conversation=conversation)
    for planned_query in retrieval_queries:
        query_embedding, query_index_version, query_index_id = await _embed_query(
            session=session,
            query=planned_query,
            runtime=runtime,
            embedding_index=embedding_index,
        )
        index_version = index_version if index_version is not None else query_index_version
        index_id = index_id if index_id is not None else query_index_id
        dense_enabled = dense_enabled or query_embedding is not None
        result_sets.append(
            hybrid_retrieve(
                session,
                planned_query,
                query_embedding=query_embedding,
                embedding_index_id=query_index_id,
                result_limit=15,
                scope=retrieval_scope,
            )
        )
    fused_candidates = merge_hybrid_results(result_sets, limit=15)
    record_retrieval(
        stage="hybrid_multi_query",
        duration_seconds=time.perf_counter() - retrieval_started_at,
        candidate_count=len(fused_candidates),
        empty=not fused_candidates,
    )
    candidates, reranking_skipped = await _rerank_candidates(
        session=session,
        runtime=runtime,
        query=retrieval_query,
        candidates=fused_candidates,
    )
    # Keep the final prompt budget separate from retrieval and reranking. The
    # event reports both counts so operators can distinguish retrieved
    # candidates from the evidence actually supplied to the LLM.
    evidence_limit = _prompt_evidence_limit(generation_profile)
    selected_candidates = _select_evidence_candidates(
        fused_candidates,
        candidates,
        limit=evidence_limit,
    )
    source_candidates = assign_source_ids(selected_candidates)
    evidence = {candidate.source_id: candidate.chunk.content for candidate in source_candidates}
    yield WorkflowEvent(
        "retrieval.completed",
        {
            "candidate_count": len(candidates),
            "context_source_count": len(source_candidates),
            "context_source_minimum": MIN_PROMPT_EVIDENCE_SOURCES,
            "context_source_maximum": MAX_PROMPT_EVIDENCE_SOURCES,
            "query_count": len(retrieval_queries),
            "dense_enabled": dense_enabled,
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
            response_kind=MessageResponseKind.INSUFFICIENT_EVIDENCE,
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

    generation_user_content = content
    if retrieval_query != content:
        generation_user_content = (
            f"Follow-up question: {content}\nStandalone retrieval context: {retrieval_query}"
        )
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
                messages=prompting.build_messages(
                    user_content=generation_user_content,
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
                answer = prompting.parse_generated_answer(raw)
                # Small local models occasionally return a valid answer object
                # with an empty citation array even though the prompt contains
                # exactly one source.  Repair only that bounded case; multiple
                # sources still require an explicit model citation or the
                # controlled regeneration/abstention path below.
                if (
                    not answer.insufficient_evidence
                    and not answer.citations
                    and len(source_candidates) == 1
                ):
                    source_id = source_candidates[0].source_id
                    answer = replace(
                        answer,
                        answer=(
                            answer.answer
                            if f"[{source_id}]" in answer.answer
                            else f"{answer.answer.rstrip()} [{source_id}]"
                        ),
                        citations=[source_id],
                    )
                citations = validate_citations(answer, source_candidates)
                if answer.insufficient_evidence:
                    softened = soften_tentative_answer(
                        answer,
                        citation_source_ids=[citation.source_id for citation in citations],
                    )
                    if softened is not None:
                        answer = softened
                inline_citations = validate_inline_citation_coverage(answer, source_candidates)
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
                messages=prompting.build_messages(
                    user_content=generation_user_content,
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
                    answer = prompting.parse_generated_answer(repaired_raw)
                    citations = validate_citations(answer, source_candidates)
                    if answer.insufficient_evidence:
                        softened = soften_tentative_answer(
                            answer,
                            citation_source_ids=[citation.source_id for citation in citations],
                        )
                        if softened is not None:
                            answer = softened
                    inline_citations = validate_inline_citation_coverage(answer, source_candidates)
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
        if label is EvidenceLabel.LIMITED and not answer.insufficient_evidence:
            answer = replace(answer, answer=add_limited_evidence_notice(answer.answer))
        pending.content = answer.answer
        pending.status = MessageStatus.COMPLETED
        pending.evidence_label = label
        pending.insufficient_evidence = answer.insufficient_evidence
        pending.response_kind = (
            MessageResponseKind.INSUFFICIENT_EVIDENCE.value
            if answer.insufficient_evidence
            else None
        )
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
        pending.evidence_label = None
        pending.response_kind = MessageResponseKind.PROVIDER_UNAVAILABLE.value
        pending.insufficient_evidence = False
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
