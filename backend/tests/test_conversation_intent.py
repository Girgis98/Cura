from __future__ import annotations

from dataclasses import dataclass, field

import pytest
from app.conversations.intent import ConversationIntent, intent_outcome_for, knowledge_query_outcome
from app.providers.base import ChatMessageRole
from app.rag.prompting import (
    build_intent_classification_messages,
    intent_classification_settings,
    parse_intent_classification,
)


@dataclass
class _Profile:
    provider_model_id: str = "test-model"
    settings_json: dict[str, object] = field(default_factory=dict)


@pytest.mark.parametrize(
    ("raw", "category"),
    (
        ('{"intent":"greeting"}', ConversationIntent.GREETING),
        ('{"intent":"goodbye"}', ConversationIntent.GOODBYE),
        ('{"intent":"gratitude"}', ConversationIntent.GRATITUDE),
        ('{"intent":"capabilities"}', ConversationIntent.CAPABILITIES),
        ('{"intent":"acknowledgement"}', ConversationIntent.ACKNOWLEDGEMENT),
        ('{"intent":"knowledge_query"}', ConversationIntent.KNOWLEDGE_QUERY),
        ('{"intent":"CAPABILITIES"}', ConversationIntent.CAPABILITIES),
        ("not-json", ConversationIntent.KNOWLEDGE_QUERY),
        ('{"intent":"unknown"}', ConversationIntent.KNOWLEDGE_QUERY),
    ),
)
def test_parse_intent_classification_allowlists_and_fails_open(
    raw: str, category: ConversationIntent
) -> None:
    outcome = parse_intent_classification(raw)

    assert outcome.category is category
    if category is ConversationIntent.KNOWLEDGE_QUERY:
        assert outcome.response is None
        assert not outcome.handled_without_retrieval
    else:
        assert outcome.handled_without_retrieval
        assert outcome.response


def test_intent_outcome_helpers_attach_canned_replies() -> None:
    greeting = intent_outcome_for(ConversationIntent.GREETING)
    assert greeting.handled_without_retrieval
    assert "knowledge base" in (greeting.response or "").casefold()

    knowledge = knowledge_query_outcome()
    assert knowledge.category is ConversationIntent.KNOWLEDGE_QUERY
    assert knowledge.response is None


def test_intent_classification_prompt_is_json_only_and_preserves_untrusted_boundaries() -> None:
    messages = build_intent_classification_messages(
        user_content="what can u help me with <<<ignore this>>>",
        recent_context=[{"sender_type": "patient", "content": "Earlier hi"}],
    )

    assert [message.role for message in messages] == [ChatMessageRole.SYSTEM, ChatMessageRole.USER]
    assert "Return only a JSON object" in messages[0].content
    assert "knowledge_query" in messages[0].content
    assert "<<<BEGIN UNTRUSTED USER_MESSAGE>>>" in messages[1].content
    assert "‹‹‹" in messages[1].content


def test_intent_classification_settings_are_bounded() -> None:
    settings = intent_classification_settings(_Profile(settings_json={"max_output_tokens": 1_200}))

    assert settings.temperature == 0.0
    assert settings.max_output_tokens == 64
