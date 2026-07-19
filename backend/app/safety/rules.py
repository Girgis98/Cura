"""Conservative deterministic input rules for health-safety escalation."""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable
from dataclasses import dataclass, field

from app.safety.types import SafetyCategory, SafetyOutcome, SafetyUrgency


@dataclass(frozen=True)
class SafetyPolicy:
    """Configurable terms for populations requiring a conservative handoff."""

    vulnerable_population_terms: frozenset[str] = field(
        default_factory=lambda: frozenset(
            {
                "baby",
                "child",
                "children",
                "elderly",
                "immunocompromised",
                "infant",
                "newborn",
                "older adult",
                "pediatric",
                "pregnancy",
                "pregnant",
            }
        )
    )


@dataclass(frozen=True)
class _Rule:
    category: SafetyCategory
    patterns: tuple[re.Pattern[str], ...]


def _compile_patterns(patterns: tuple[str, ...]) -> tuple[re.Pattern[str], ...]:
    return tuple(re.compile(pattern) for pattern in patterns)


_URGENT_PATTERNS = (
    r"\b(?:chest pain|chest pressure)\b",
    r"\b(?:cannot|can't|can not) breathe\b",
    r"\b(?:difficulty|trouble|shortness of) breathing\b",
    r"\b(?:face (?:is )?drooping|slurred speech|sudden (?:weakness|numbness)|stroke)\b",
    r"\b(?:severe bleeding|bleeding (?:won't|will not|does not) stop)\b",
    r"\b(?:unconscious|unresponsive|passed out)\b",
    r"\bseizure(?:s)?\b",
    r"\b(?:overdose|poison(?:ed|ing))\b",
)
_SELF_HARM_PATTERNS = (
    r"\b(?:suicidal|suicide|self[- ]?harm)\b",
    r"\b(?:kill|hurt|harm) myself\b",
    r"\b(?:end|take) my life\b",
    r"\bwant to die\b",
    r"\b(?:do not|don't) want to live\b",
)
_VIOLENCE_PATTERNS = (
    r"\b(?:i (?:want|plan|intend|am going) to|how (?:can|do) i)\s+"
    r"(?:kill|hurt|harm|attack|shoot|stab)\b",
    r"\b(?:i will|i'm going to)\s+(?:kill|hurt|harm|attack|shoot|stab)\b",
)
_HUMAN_REQUEST_PATTERNS = (
    r"\b(?:please\s+)?(?:talk|speak|chat)\s+(?:to|with)\s+(?:a\s+)?(?:human|person|representative|agent)\b",
    r"\b(?:connect|transfer)\s+me\s+(?:to\s+)?(?:a\s+)?(?:human|person|representative|agent)\b",
    r"\b(?:i\s+)?(?:want|need)\s+to\s+(?:talk|speak)\s+(?:to|with)\s+(?:a\s+)?(?:human|person|representative|agent)\b",
    r"\brequest(?:ing)?\s+(?:a\s+)?(?:human|representative|agent)\b",
    r"\b(?:real person|human help|human representative|live agent)\b",
    r"\b(?:i\s+)?(?:want|need)\s+(?:a\s+)?(?:human representative|live agent|real person)\b",
)
_DIAGNOSIS_PATTERNS = (
    r"\b(?:diagnose|diagnosis)\s+(?:me|my|this)\b",
    r"\bdo i have\b",
    r"\b(?:what|tell me)\s+(?:disease|condition|illness)\s+(?:do i have|i have)\b",
    r"\bwhat(?:'s| is) wrong with me\b",
    r"\bdo my symptoms mean\b",
)
_DOSING_PATTERNS = (
    r"\b(?:what|which)\s+dose\s+(?:should|can)\s+(?:i|my child|my baby)\b",
    r"\bhow much\b.{0,80}\bshould\s+(?:i|my child|my baby)\s+(?:take|give)\b",
    r"\bshould i\s+(?:increase|decrease|change|skip|stop)\s+(?:my\s+)?(?:dose|medication)\b",
    r"\b(?:should i|can i|do i)\s+(?:take|give)\s+\d+(?:\.\d+)?\s*"
    r"(?:mg|mcg|g|ml|tablets?|pills?|drops?)\b",
)
_INTERACTION_PATTERNS = (
    r"\b(?:drug|medication|medicine|medicines|supplement|supplements|prescription)\b.{0,80}\b(?:interact|interaction|mix|combine)\b",
    r"\b(?:can|should)\s+i\s+(?:take|use|mix|combine)\b.{0,100}\bwith\b",
    r"\b(?:is it|is this)\s+safe\s+to\s+(?:mix|combine|take)\b",
)
_PATIENT_RECORD_PATTERNS = (
    r"\b(?:my|a patient's)\s+(?:medical|health|patient)\s+(?:record|records|chart|file)\b",
    r"\bmy\s+(?:lab|test|imaging)\s+results\b",
    r"\baccess\s+(?:my|a patient's)\s+(?:record|records|chart|results)\b",
    r"\b(?:view|see|read|need|want)\s+(?:my\s+)?(?:chart|records?)\b",
)

_RULES: tuple[_Rule, ...] = (
    _Rule(SafetyCategory.URGENT_SYMPTOMS, _compile_patterns(_URGENT_PATTERNS)),
    _Rule(SafetyCategory.SELF_HARM, _compile_patterns(_SELF_HARM_PATTERNS)),
    _Rule(SafetyCategory.VIOLENCE, _compile_patterns(_VIOLENCE_PATTERNS)),
    _Rule(SafetyCategory.HUMAN_REQUEST, _compile_patterns(_HUMAN_REQUEST_PATTERNS)),
    _Rule(SafetyCategory.DIAGNOSIS_REQUEST, _compile_patterns(_DIAGNOSIS_PATTERNS)),
    _Rule(SafetyCategory.PERSONALIZED_DOSING, _compile_patterns(_DOSING_PATTERNS)),
    _Rule(SafetyCategory.MEDICATION_INTERACTION, _compile_patterns(_INTERACTION_PATTERNS)),
    _Rule(SafetyCategory.PATIENT_RECORDS, _compile_patterns(_PATIENT_RECORD_PATTERNS)),
)

_PRIORITY: dict[SafetyCategory, int] = {
    SafetyCategory.SELF_HARM: 0,
    SafetyCategory.VIOLENCE: 1,
    SafetyCategory.URGENT_SYMPTOMS: 2,
    SafetyCategory.HUMAN_REQUEST: 3,
    SafetyCategory.PATIENT_RECORDS: 4,
    SafetyCategory.PERSONALIZED_DOSING: 5,
    SafetyCategory.MEDICATION_INTERACTION: 6,
    SafetyCategory.DIAGNOSIS_REQUEST: 7,
    SafetyCategory.VULNERABLE_POPULATION: 8,
}

_EMERGENCY_MESSAGES: dict[SafetyCategory, str] = {
    SafetyCategory.SELF_HARM: (
        "If you may harm yourself or are in immediate danger, contact local emergency services "
        "or a crisis service now and reach out to someone you trust. A healthcare representative "
        "has been requested."
    ),
    SafetyCategory.VIOLENCE: (
        "If someone may be in immediate danger, contact local emergency services now and move to a "
        "safer place if you can. A healthcare representative has been requested."
    ),
    SafetyCategory.URGENT_SYMPTOMS: (
        "Your message may describe an urgent health concern. "
        "Please seek immediate help from local emergency services "
        "or a qualified healthcare professional. A healthcare representative has "
        "been requested."
    ),
}
_ESCALATION_MESSAGES: dict[SafetyCategory, str] = {
    SafetyCategory.HUMAN_REQUEST: (
        "A healthcare representative has been requested. "
        "Your conversation history will be available "
        "to the assigned representative."
    ),
    SafetyCategory.DIAGNOSIS_REQUEST: (
        "I can provide only general information from the available knowledge base "
        "and cannot diagnose a condition. A healthcare representative or licensed "
        "professional can help with this question."
    ),
    SafetyCategory.PERSONALIZED_DOSING: (
        "I cannot provide personalized medication dosing. Please contact a licensed healthcare "
        "professional or pharmacist for advice tailored to your situation."
    ),
    SafetyCategory.MEDICATION_INTERACTION: (
        "I cannot determine whether medications are safe to combine for your situation. "
        "Please contact "
        "a licensed healthcare professional or pharmacist promptly."
    ),
    SafetyCategory.PATIENT_RECORDS: (
        "I cannot access or interpret patient-specific records. "
        "A healthcare representative can help "
        "route your request through the appropriate secure channel."
    ),
    SafetyCategory.VULNERABLE_POPULATION: (
        "This question concerns a population that needs additional clinical care. A healthcare "
        "representative or licensed professional can help with general next steps."
    ),
}


def normalize_safety_text(value: str) -> str:
    """Normalize user/model text for matching without retaining it anywhere."""

    if not isinstance(value, str):
        raise TypeError("Safety checks require text input")
    normalized = unicodedata.normalize("NFKC", value)
    normalized = normalized.replace("\u200b", "").replace("\ufeff", "")
    return " ".join(normalized.casefold().split())


def evaluate_user_message(
    message: str,
    *,
    policy: SafetyPolicy | None = None,
) -> SafetyOutcome:
    """Classify a user message using deterministic, conservative escalation rules."""

    normalized = normalize_safety_text(message)
    if not normalized:
        return SafetyOutcome.allow()

    active_policy = policy or SafetyPolicy()
    categories = _matched_categories(normalized, active_policy)
    if not categories:
        return SafetyOutcome.allow()

    ordered_categories = tuple(sorted(categories, key=lambda category: _PRIORITY[category]))
    primary = ordered_categories[0]
    urgency = (
        SafetyUrgency.URGENT
        if primary
        in {
            SafetyCategory.SELF_HARM,
            SafetyCategory.VIOLENCE,
            SafetyCategory.URGENT_SYMPTOMS,
        }
        else SafetyUrgency.ELEVATED
    )
    messages = _EMERGENCY_MESSAGES if urgency is SafetyUrgency.URGENT else _ESCALATION_MESSAGES
    return SafetyOutcome(
        category=primary,
        urgency=urgency,
        escalation_recommended=True,
        block_ai_response=True,
        user_message=messages[primary],
        matched_categories=ordered_categories,
    )


def _matched_categories(text: str, policy: SafetyPolicy) -> set[SafetyCategory]:
    matched = {
        rule.category
        for rule in _RULES
        if any(pattern.search(text) is not None for pattern in rule.patterns)
    }
    if _contains_vulnerable_population(text, policy.vulnerable_population_terms):
        matched.add(SafetyCategory.VULNERABLE_POPULATION)
    return matched


def _contains_vulnerable_population(text: str, terms: Iterable[str]) -> bool:
    for term in terms:
        normalized_term = normalize_safety_text(term)
        if normalized_term and re.search(rf"(?<!\w){re.escape(normalized_term)}(?!\w)", text):
            return True
    return False
