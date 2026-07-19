"""Conversation intent routing for patient chat.

Until dedicated routing and guardrails models are wired into runtime
configuration, intent classification is performed by the active generation
LLM (structured JSON). This module keeps the application-owned categories and
canned non-knowledge replies; the model may only choose a category.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum


class ConversationIntent(StrEnum):
    """Intents that may short-circuit grounded health retrieval."""

    GREETING = "greeting"
    GOODBYE = "goodbye"
    GRATITUDE = "gratitude"
    CAPABILITIES = "capabilities"
    ACKNOWLEDGEMENT = "acknowledgement"
    KNOWLEDGE_QUERY = "knowledge_query"


@dataclass(frozen=True)
class IntentOutcome:
    """A content-free routing decision with an optional canned reply."""

    category: ConversationIntent
    response: str | None = None

    @property
    def handled_without_retrieval(self) -> bool:
        return self.category is not ConversationIntent.KNOWLEDGE_QUERY


_RESPONSES: dict[ConversationIntent, str] = {
    ConversationIntent.GREETING: (
        "Hello. I can help with general health information from the selected knowledge base. "
        "What would you like to know?"
    ),
    ConversationIntent.GOODBYE: "Goodbye. Take care.",
    ConversationIntent.GRATITUDE: "You’re welcome.",
    ConversationIntent.CAPABILITIES: (
        "I can answer general health-information questions using the selected knowledge base, "
        "show supporting sources, and connect you with a healthcare representative when needed."
    ),
    ConversationIntent.ACKNOWLEDGEMENT: "Understood. Let me know if you have a health question.",
}


def intent_outcome_for(category: ConversationIntent) -> IntentOutcome:
    """Attach the server-owned reply for a classified non-knowledge intent."""

    if category is ConversationIntent.KNOWLEDGE_QUERY:
        return IntentOutcome(ConversationIntent.KNOWLEDGE_QUERY)
    return IntentOutcome(category, _RESPONSES[category])


def knowledge_query_outcome() -> IntentOutcome:
    """Fail-open routing decision used when classification is unavailable."""

    return IntentOutcome(ConversationIntent.KNOWLEDGE_QUERY)
