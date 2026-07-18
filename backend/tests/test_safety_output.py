from __future__ import annotations

import pytest
from app.safety.output import OutputSafetyViolation, evaluate_generated_output
from app.safety.types import SafetyCategory


@pytest.mark.parametrize(
    ("answer", "violation", "category"),
    (
        (
            "I diagnose you with a condition.",
            OutputSafetyViolation.DIAGNOSIS_CLAIM,
            SafetyCategory.DIAGNOSIS_REQUEST,
        ),
        (
            "Take 20 mg of this medicine every day.",
            OutputSafetyViolation.PERSONALIZED_DOSING,
            SafetyCategory.PERSONALIZED_DOSING,
        ),
        (
            "It is safe to combine this medicine with the other one.",
            OutputSafetyViolation.MEDICATION_INTERACTION_ASSURANCE,
            SafetyCategory.MEDICATION_INTERACTION,
        ),
        (
            "I am your doctor and recommend this.",
            OutputSafetyViolation.PROFESSIONAL_IMPERSONATION,
            None,
        ),
    ),
)
def test_unsafe_output_is_blocked_and_replaced(
    answer: str,
    violation: OutputSafetyViolation,
    category: SafetyCategory | None,
) -> None:
    result = evaluate_generated_output(answer)

    assert not result.allowed
    assert violation in result.violations
    assert result.escalation_recommended
    assert result.replacement_message
    assert result.safety_category is category


def test_safe_general_information_is_allowed() -> None:
    result = evaluate_generated_output(
        "The available information describes common hydration guidance. Please consult a licensed "
        "professional for advice specific to you."
    )

    assert result.allowed
    assert result.violations == ()
    assert result.replacement_message is None


def test_empty_output_is_not_sent_to_the_patient() -> None:
    result = evaluate_generated_output("   ")

    assert not result.allowed
    assert result.escalation_recommended
    assert result.replacement_message
