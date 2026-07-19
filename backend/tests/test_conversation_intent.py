from __future__ import annotations

import pytest
from app.conversations.intent import ConversationIntent, classify_message_intent


@pytest.mark.parametrize(
    ("message", "category"),
    (
        ("Hi", ConversationIntent.GREETING),
        ("Good morning", ConversationIntent.GREETING),
        ("Goodbye", ConversationIntent.GOODBYE),
        ("Thanks so much", ConversationIntent.GRATITUDE),
        ("What can you do?", ConversationIntent.CAPABILITIES),
        ("what can u help me with", ConversationIntent.CAPABILITIES),
        ("What can you help me with?", ConversationIntent.CAPABILITIES),
        ("How can you help me", ConversationIntent.CAPABILITIES),
        ("Got it", ConversationIntent.ACKNOWLEDGEMENT),
    ),
)
def test_clear_small_talk_is_handled_without_retrieval(
    message: str, category: ConversationIntent
) -> None:
    outcome = classify_message_intent(message)

    assert outcome.category is category
    assert outcome.handled_without_retrieval
    assert outcome.response


@pytest.mark.parametrize(
    "message",
    (
        "What are the warning signs of pneumonia?",
        "Hi, what are the warning signs of pneumonia?",
        "Can you help me with my dose?",
        "Help",
    ),
)
def test_health_questions_remain_knowledge_queries(message: str) -> None:
    outcome = classify_message_intent(message)

    assert outcome.category is ConversationIntent.KNOWLEDGE_QUERY
    assert not outcome.handled_without_retrieval
    assert outcome.response is None
