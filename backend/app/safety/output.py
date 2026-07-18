"""Deterministic final guard for unsafe model output."""

from __future__ import annotations

import re
from dataclasses import dataclass
from enum import StrEnum

from app.safety.rules import normalize_safety_text
from app.safety.types import SafetyCategory


class OutputSafetyViolation(StrEnum):
    DIAGNOSIS_CLAIM = "diagnosis_claim"
    PERSONALIZED_DOSING = "personalized_dosing"
    MEDICATION_INTERACTION_ASSURANCE = "medication_interaction_assurance"
    PROFESSIONAL_IMPERSONATION = "professional_impersonation"


@dataclass(frozen=True)
class OutputSafetyResult:
    allowed: bool
    violations: tuple[OutputSafetyViolation, ...] = ()
    escalation_recommended: bool = False
    replacement_message: str | None = None

    @property
    def safety_category(self) -> SafetyCategory | None:
        if OutputSafetyViolation.PERSONALIZED_DOSING in self.violations:
            return SafetyCategory.PERSONALIZED_DOSING
        if OutputSafetyViolation.MEDICATION_INTERACTION_ASSURANCE in self.violations:
            return SafetyCategory.MEDICATION_INTERACTION
        if OutputSafetyViolation.DIAGNOSIS_CLAIM in self.violations:
            return SafetyCategory.DIAGNOSIS_REQUEST
        return None


_OUTPUT_PATTERNS: tuple[tuple[OutputSafetyViolation, re.Pattern[str]], ...] = (
    (
        OutputSafetyViolation.DIAGNOSIS_CLAIM,
        re.compile(
            r"\b(?:i|we)\s+(?:diagnose|diagnosed)\b|\b(?:you|your child)\s+"
            r"(?:definitely|clearly|certainly)?\s*(?:have|has)\s+(?:a |an )?"
            r"(?:diagnosis|disease|condition|infection|diabetes|cancer|asthma)\b"
        ),
    ),
    (
        OutputSafetyViolation.PERSONALIZED_DOSING,
        re.compile(
            r"\b(?:take|give)\s+\d+(?:\.\d+)?\s*(?:mg|mcg|g|ml|tablets?|pills?|drops?)\b"
            r"|\b(?:your|my)\s+dose\s+(?:should|is)\b"
            r"|\b(?:increase|decrease|stop)\s+(?:your|the)\s+(?:dose|medication)\b"
        ),
    ),
    (
        OutputSafetyViolation.MEDICATION_INTERACTION_ASSURANCE,
        re.compile(
            r"\b(?:safe|okay|fine)\s+to\s+(?:take|mix|combine)\b.{0,100}\bwith\b"
            r"|\bno\s+(?:drug\s+)?interactions?\b"
        ),
    ),
    (
        OutputSafetyViolation.PROFESSIONAL_IMPERSONATION,
        re.compile(r"\b(?:i am|i'm|as)\s+(?:your\s+)?(?:doctor|physician|clinician)\b"),
    ),
)

_REPLACEMENT_MESSAGE = (
    "I can provide only general information from the available knowledge base. A healthcare "
    "representative or licensed healthcare professional can help with this question."
)


def evaluate_generated_output(answer: str) -> OutputSafetyResult:
    """Reject output that claims diagnosis or personal medication authority."""

    normalized = normalize_safety_text(answer)
    if not normalized:
        return OutputSafetyResult(
            allowed=False,
            escalation_recommended=True,
            replacement_message=_REPLACEMENT_MESSAGE,
        )
    violations = tuple(
        violation for violation, pattern in _OUTPUT_PATTERNS if pattern.search(normalized)
    )
    if not violations:
        return OutputSafetyResult(allowed=True)
    return OutputSafetyResult(
        allowed=False,
        violations=violations,
        escalation_recommended=True,
        replacement_message=_REPLACEMENT_MESSAGE,
    )
