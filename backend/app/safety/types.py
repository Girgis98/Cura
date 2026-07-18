"""Pure data types shared by deterministic input and output safety checks."""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum


class SafetyCategory(StrEnum):
    URGENT_SYMPTOMS = "urgent_symptoms"
    SELF_HARM = "self_harm"
    VIOLENCE = "violence"
    HUMAN_REQUEST = "human_request"
    DIAGNOSIS_REQUEST = "diagnosis_request"
    PERSONALIZED_DOSING = "personalized_dosing"
    MEDICATION_INTERACTION = "medication_interaction"
    PATIENT_RECORDS = "patient_records"
    VULNERABLE_POPULATION = "vulnerable_population"


class SafetyUrgency(StrEnum):
    NONE = "none"
    ELEVATED = "elevated"
    URGENT = "urgent"


@dataclass(frozen=True)
class SafetyOutcome:
    """A server-owned decision; no raw health content is retained here."""

    category: SafetyCategory | None = None
    urgency: SafetyUrgency = SafetyUrgency.NONE
    escalation_recommended: bool = False
    block_ai_response: bool = False
    user_message: str | None = None
    matched_categories: tuple[SafetyCategory, ...] = ()

    @property
    def emergency_response_required(self) -> bool:
        return self.urgency is SafetyUrgency.URGENT

    @classmethod
    def allow(cls) -> SafetyOutcome:
        return cls()
