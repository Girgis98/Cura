"""Small-talk intent classification kept separate from grounded health retrieval.

Only unambiguous, short conversational messages are handled here. Everything
else remains a knowledge query and follows the normal safety and RAG workflow.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from enum import StrEnum

from app.safety.rules import normalize_safety_text


class ConversationIntent(StrEnum):
    """Non-knowledge intents that do not require document evidence."""

    GREETING = "greeting"
    GOODBYE = "goodbye"
    GRATITUDE = "gratitude"
    CAPABILITIES = "capabilities"
    ACKNOWLEDGEMENT = "acknowledgement"
    KNOWLEDGE_QUERY = "knowledge_query"


@dataclass(frozen=True)
class IntentOutcome:
    """A deterministic, content-free routing decision."""

    category: ConversationIntent
    response: str | None = None

    @property
    def handled_without_retrieval(self) -> bool:
        return self.category is not ConversationIntent.KNOWLEDGE_QUERY


_INTENT_PATTERNS: tuple[tuple[ConversationIntent, tuple[re.Pattern[str], ...]], ...] = (
    (
        ConversationIntent.GREETING,
        (
            re.compile(r"^(?:hi|hello|hey|hey there|greetings|salam|as[- ]?salamu alaikum)$"),
            re.compile(r"^good (?:morning|afternoon|evening)$"),
        ),
    ),
    (
        ConversationIntent.GOODBYE,
        (
            re.compile(r"^(?:bye|goodbye|see you|see ya|take care)$"),
            re.compile(r"^(?:have a good|have a nice) (?:day|evening)$"),
            re.compile(r"^(?:that is all|that's all|i am done|i'm done)$"),
        ),
    ),
    (
        ConversationIntent.GRATITUDE,
        (
            re.compile(r"^(?:thanks|thank you|many thanks|much appreciated|i appreciate it)$"),
            re.compile(r"^(?:thanks|thank you) (?:so much|very much)$"),
        ),
    ),
    (
        ConversationIntent.CAPABILITIES,
        (
            re.compile(
                r"^(?:what can (?:you|u) do|how can (?:you|u) help(?: me)?(?: with)?"
                r"|what are you able to do)$"
            ),
            re.compile(
                r"^(?:what can (?:you|u) help(?: me)?(?: with)?"
                r"|what kind of help can you provide|what is this assistant for)$"
            ),
        ),
    ),
    (
        ConversationIntent.ACKNOWLEDGEMENT,
        (
            re.compile(r"^(?:ok|okay|got it|understood|all right|alright|great)$"),
            re.compile(r"^(?:yes|no),? thank you$"),
        ),
    ),
)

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


def classify_message_intent(message: str) -> IntentOutcome:
    """Classify only clear small-talk phrases; default to a knowledge query."""

    # Terminal punctuation does not change a short conversational intent
    # ("Hi!", "What can you do?") but is retained everywhere else in the
    # safety/RAG pipeline.
    normalized = normalize_safety_text(message).rstrip("?!.,")
    if not normalized:
        return IntentOutcome(ConversationIntent.KNOWLEDGE_QUERY)
    for category, patterns in _INTENT_PATTERNS:
        if any(pattern.fullmatch(normalized) for pattern in patterns):
            return IntentOutcome(category, _RESPONSES[category])
    return IntentOutcome(ConversationIntent.KNOWLEDGE_QUERY)
