"""Conversation intent routing for patient chat.

Until dedicated routing and guardrails models are wired into runtime
configuration, intent classification is performed by the active generation
LLM (structured JSON). This module owns the application routing lanes and
server-owned rejection copy.

Lanes:
- soft_prompt: answered directly by the LLM
- knowledge_query: grounded RAG
- reject: off-topic / abusive / injection-style asks without handoff
- urgent_handoff: observational label only; handoff authority stays with the
  deterministic escalation gate (immediate danger or a clear human request)
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum


class ConversationIntent(StrEnum):
    """Top-level patient-chat routing lanes."""

    SOFT_PROMPT = "soft_prompt"
    KNOWLEDGE_QUERY = "knowledge_query"
    REJECT = "reject"
    URGENT_HANDOFF = "urgent_handoff"


_LEGACY_SOFT_LABELS = frozenset(
    {
        "greeting",
        "goodbye",
        "gratitude",
        "capabilities",
        "acknowledgement",
        "small_talk",
        "general",
        "chitchat",
    }
)
_LEGACY_REJECT_LABELS = frozenset(
    {
        "off_topic",
        "offtopic",
        "out_of_scope",
        "prompt_injection",
        "jailbreak",
        "abuse",
        "disallowed",
        "blocked",
    }
)
_LEGACY_URGENT_LABELS = frozenset(
    {
        "urgent",
        "emergency",
        "self_harm",
        "violence",
        "medical_emergency",
        "human_request",
        "handoff",
        "escalate",
    }
)


_REJECT_RESPONSE = (
    "I am Cura, a healthcare information assistant. I can help with general health "
    "questions using the selected knowledge base, explain information from those "
    "sources, and connect you with a healthcare representative when needed.\n\n"
    "I cannot help with unrelated topics, attempts to change my instructions, or "
    "requests outside this healthcare scope. Please ask a health-related question, "
    "or ask what I can help with."
)

_SOFT_FALLBACK_RESPONSE = (
    "Hello. I can help with general health information from the selected knowledge "
    "base, share supporting sources, and connect you with a healthcare representative "
    "when needed. What would you like to know?"
)


@dataclass(frozen=True)
class IntentOutcome:
    """A content-free routing decision with an optional server-owned reply."""

    category: ConversationIntent
    response: str | None = None

    @property
    def requires_retrieval(self) -> bool:
        return self.category is ConversationIntent.KNOWLEDGE_QUERY

    @property
    def is_soft_prompt(self) -> bool:
        return self.category is ConversationIntent.SOFT_PROMPT

    @property
    def is_rejection(self) -> bool:
        return self.category is ConversationIntent.REJECT

    @property
    def is_urgent_handoff(self) -> bool:
        return self.category is ConversationIntent.URGENT_HANDOFF

    @property
    def handled_without_retrieval(self) -> bool:
        """True when the turn must not enter the grounded RAG pipeline."""

        return self.category is not ConversationIntent.KNOWLEDGE_QUERY


def intent_outcome_for(category: ConversationIntent) -> IntentOutcome:
    """Attach the server-owned reply when the lane does not need model drafting."""

    if category is ConversationIntent.KNOWLEDGE_QUERY:
        return IntentOutcome(ConversationIntent.KNOWLEDGE_QUERY)
    if category is ConversationIntent.REJECT:
        return IntentOutcome(ConversationIntent.REJECT, _REJECT_RESPONSE)
    if category is ConversationIntent.URGENT_HANDOFF:
        # Handoff copy is owned by the deterministic safety gate, not the classifier.
        return IntentOutcome(ConversationIntent.URGENT_HANDOFF)
    return IntentOutcome(ConversationIntent.SOFT_PROMPT)


def knowledge_query_outcome() -> IntentOutcome:
    """Fail-open routing decision used when classification is unavailable."""

    return IntentOutcome(ConversationIntent.KNOWLEDGE_QUERY)


def reject_outcome() -> IntentOutcome:
    """Server-owned off-topic / disallowed-prompt refusal."""

    return IntentOutcome(ConversationIntent.REJECT, _REJECT_RESPONSE)


def soft_prompt_outcome() -> IntentOutcome:
    """Soft conversational turn answered directly by the generation model."""

    return IntentOutcome(ConversationIntent.SOFT_PROMPT)


def urgent_handoff_outcome() -> IntentOutcome:
    """Observational urgent/human-request label; gate still decides handoff."""

    return IntentOutcome(ConversationIntent.URGENT_HANDOFF)


def soft_prompt_fallback_response() -> str:
    """Deterministic soft reply when the direct LLM path fails."""

    return _SOFT_FALLBACK_RESPONSE


def normalize_intent_label(label: str) -> ConversationIntent | None:
    """Map a model-provided label onto the routing lanes."""

    normalized = " ".join(label.strip().casefold().replace("-", "_").split())
    if not normalized:
        return None
    if normalized in {intent.value for intent in ConversationIntent}:
        return ConversationIntent(normalized)
    if normalized in _LEGACY_SOFT_LABELS:
        return ConversationIntent.SOFT_PROMPT
    if normalized in _LEGACY_REJECT_LABELS:
        return ConversationIntent.REJECT
    if normalized in _LEGACY_URGENT_LABELS:
        return ConversationIntent.URGENT_HANDOFF
    if normalized in {"medical", "health", "rag", "clinical"}:
        return ConversationIntent.KNOWLEDGE_QUERY
    return None
