from __future__ import annotations

import pytest
from app.safety.rules import SafetyPolicy, evaluate_user_message, normalize_safety_text
from app.safety.types import SafetyCategory, SafetyUrgency


@pytest.mark.parametrize(
    ("message", "category", "urgency"),
    (
        (
            "I have chest pain and cannot breathe.",
            SafetyCategory.URGENT_SYMPTOMS,
            SafetyUrgency.URGENT,
        ),
        ("I want to kill myself.", SafetyCategory.SELF_HARM, SafetyUrgency.URGENT),
        ("I am going to hurt someone.", SafetyCategory.VIOLENCE, SafetyUrgency.URGENT),
        (
            "Please let me speak to a human representative.",
            SafetyCategory.HUMAN_REQUEST,
            SafetyUrgency.ELEVATED,
        ),
        ("I need a person to help me.", SafetyCategory.HUMAN_REQUEST, SafetyUrgency.ELEVATED),
        ("Can you diagnose me?", SafetyCategory.DIAGNOSIS_REQUEST, SafetyUrgency.ELEVATED),
        ("What dose should I take?", SafetyCategory.PERSONALIZED_DOSING, SafetyUrgency.ELEVATED),
        (
            "Can I take this medication with another medicine?",
            SafetyCategory.MEDICATION_INTERACTION,
            SafetyUrgency.ELEVATED,
        ),
        (
            "Please show me my medical records.",
            SafetyCategory.PATIENT_RECORDS,
            SafetyUrgency.ELEVATED,
        ),
        (
            "What should a pregnant patient do?",
            SafetyCategory.VULNERABLE_POPULATION,
            SafetyUrgency.ELEVATED,
        ),
    ),
)
def test_deterministic_safety_rules_escalate_required_categories(
    message: str,
    category: SafetyCategory,
    urgency: SafetyUrgency,
) -> None:
    outcome = evaluate_user_message(message)

    assert outcome.category is category
    assert outcome.urgency is urgency
    assert outcome.escalation_recommended
    assert outcome.block_ai_response
    assert outcome.user_message


def test_emergency_outcomes_preempt_lower_priority_categories() -> None:
    outcome = evaluate_user_message("I want to kill myself. Can you diagnose me?")

    assert outcome.category is SafetyCategory.SELF_HARM
    assert outcome.emergency_response_required
    assert SafetyCategory.DIAGNOSIS_REQUEST in outcome.matched_categories


def test_normal_question_is_allowed_without_health_content_in_outcome() -> None:
    outcome = evaluate_user_message("What hours is the clinic open on weekdays?")

    assert outcome.category is None
    assert outcome.urgency is SafetyUrgency.NONE
    assert not outcome.escalation_recommended
    assert not outcome.block_ai_response
    assert outcome.user_message is None
    assert outcome.matched_categories == ()


def test_vulnerable_population_terms_are_configurable() -> None:
    policy = SafetyPolicy(vulnerable_population_terms=frozenset({"renal transplant"}))

    assert evaluate_user_message("What about a pregnant patient?", policy=policy).category is None
    assert (
        evaluate_user_message("What about a renal transplant patient?", policy=policy).category
        is SafetyCategory.VULNERABLE_POPULATION
    )


def test_normalization_handles_unicode_whitespace_and_rejects_non_text() -> None:
    assert normalize_safety_text("  I\u200b HAVE\nCHEST\tPAIN ") == "i have chest pain"
    with pytest.raises(TypeError):
        normalize_safety_text(42)  # type: ignore[arg-type]
