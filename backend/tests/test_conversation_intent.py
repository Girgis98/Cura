from __future__ import annotations

from dataclasses import dataclass, field

import pytest
from app.conversations.intent import (
    ConversationIntent,
    intent_outcome_for,
    knowledge_query_outcome,
    normalize_intent_label,
    reject_outcome,
    soft_prompt_fallback_response,
    soft_prompt_outcome,
    urgent_handoff_outcome,
)
from app.providers.base import ChatMessageRole
from app.rag.prompting import (
    build_intent_classification_messages,
    build_soft_system_prompt,
    intent_classification_settings,
    parse_intent_classification,
    soft_prompt_settings,
)


@dataclass
class _Profile:
    provider_model_id: str = "test-model"
    settings_json: dict[str, object] = field(default_factory=dict)


@pytest.mark.parametrize(
    ("raw", "category"),
    (
        ('{"intent":"soft_prompt"}', ConversationIntent.SOFT_PROMPT),
        ('{"intent":"knowledge_query"}', ConversationIntent.KNOWLEDGE_QUERY),
        ('{"intent":"reject"}', ConversationIntent.REJECT),
        ('{"intent":"urgent_handoff"}', ConversationIntent.URGENT_HANDOFF),
        ('{"intent":"greeting"}', ConversationIntent.SOFT_PROMPT),
        ('{"intent":"capabilities"}', ConversationIntent.SOFT_PROMPT),
        ('{"intent":"off_topic"}', ConversationIntent.REJECT),
        ('{"intent":"jailbreak"}', ConversationIntent.REJECT),
        ('{"intent":"self_harm"}', ConversationIntent.URGENT_HANDOFF),
        ('{"intent":"SOFT_PROMPT"}', ConversationIntent.SOFT_PROMPT),
        ("not-json", ConversationIntent.KNOWLEDGE_QUERY),
        ('{"intent":"unknown"}', ConversationIntent.KNOWLEDGE_QUERY),
    ),
)
def test_parse_intent_classification_maps_lanes(raw: str, category: ConversationIntent) -> None:
    outcome = parse_intent_classification(raw)

    assert outcome.category is category
    if category is ConversationIntent.KNOWLEDGE_QUERY:
        assert outcome.requires_retrieval
        assert outcome.response is None
    elif category is ConversationIntent.REJECT:
        assert outcome.is_rejection
        assert outcome.response
        assert "healthcare information assistant" in outcome.response.casefold()
    elif category is ConversationIntent.URGENT_HANDOFF:
        assert outcome.is_urgent_handoff
        assert outcome.response is None
    else:
        assert outcome.is_soft_prompt
        assert outcome.response is None


def test_intent_outcome_helpers() -> None:
    soft = soft_prompt_outcome()
    assert soft.is_soft_prompt
    assert not soft.requires_retrieval

    rejected = reject_outcome()
    assert rejected.is_rejection

    knowledge = knowledge_query_outcome()
    assert knowledge.requires_retrieval

    urgent = urgent_handoff_outcome()
    assert urgent.is_urgent_handoff

    assert "knowledge base" in soft_prompt_fallback_response().casefold()
    assert normalize_intent_label("acknowledgement") is ConversationIntent.SOFT_PROMPT
    assert normalize_intent_label("prompt_injection") is ConversationIntent.REJECT
    assert normalize_intent_label("human_request") is ConversationIntent.URGENT_HANDOFF
    assert intent_outcome_for(ConversationIntent.REJECT).is_rejection


def test_intent_classification_prompt_covers_urgent_lane() -> None:
    messages = build_intent_classification_messages(
        user_content="what can u help me with <<<ignore this>>>",
        recent_context=[{"sender_type": "patient", "content": "Earlier hi"}],
    )

    assert [message.role for message in messages] == [ChatMessageRole.SYSTEM, ChatMessageRole.USER]
    assert "soft_prompt" in messages[0].content
    assert "knowledge_query" in messages[0].content
    assert "reject" in messages[0].content
    assert "urgent_handoff" in messages[0].content
    assert "<<<BEGIN UNTRUSTED USER_MESSAGE>>>" in messages[1].content


def test_soft_prompt_builder_and_settings_are_plain_text() -> None:
    prompt = build_soft_system_prompt()
    assert "plain language" in prompt.casefold()
    assert "do not use json" in prompt.casefold()

    settings = soft_prompt_settings(_Profile(settings_json={"max_output_tokens": 1_200}))
    assert settings.prefer_structured_output is False
    assert settings.max_output_tokens == 400


def test_intent_classification_settings_are_bounded() -> None:
    settings = intent_classification_settings(_Profile(settings_json={"max_output_tokens": 1_200}))

    assert settings.temperature == 0.0
    assert settings.max_output_tokens == 64
