"""Anti-abuse escalation gate for urgent and human-request handoffs.

Immediate danger categories remain deterministic and fail closed toward help.
Human-agent requests require a clear, primary ask and must not be combined with
prompt-injection signals; otherwise attackers can flood the representative queue.
The LLM intent router may label ``urgent_handoff`` for observability, but it
cannot open the handoff gate by itself.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum

from app.safety.prompts import PromptInjectionAssessment, detect_prompt_injection
from app.safety.rules import evaluate_user_message, normalize_safety_text
from app.safety.types import SafetyCategory, SafetyOutcome, SafetyUrgency

_IMMEDIATE_URGENCY = frozenset(
    {
        SafetyCategory.SELF_HARM,
        SafetyCategory.VIOLENCE,
        SafetyCategory.URGENT_SYMPTOMS,
    }
)
# Long jailbreak/social-engineering dumps that mention "agent" once should not escalate.
_MAX_CLEAR_HUMAN_REQUEST_CHARS = 280
_HUMAN_REQUEST_PREFIX_CHARS = 160


class EscalationAction(StrEnum):
    """Server-owned next step after safety + injection inspection."""

    ALLOW = "allow"
    HANDOFF = "handoff"
    REJECT = "reject"


@dataclass(frozen=True)
class EscalationDecision:
    """Content-free escalation decision for the conversation workflow."""

    action: EscalationAction
    safety: SafetyOutcome
    injection: PromptInjectionAssessment
    reason: str | None = None
    urgent: bool = False
    intent_hint: str | None = None

    @property
    def should_handoff(self) -> bool:
        return self.action is EscalationAction.HANDOFF

    @property
    def should_reject(self) -> bool:
        return self.action is EscalationAction.REJECT


def is_immediate_urgency(safety: SafetyOutcome) -> bool:
    return safety.category in _IMMEDIATE_URGENCY


def is_human_request(safety: SafetyOutcome) -> bool:
    return safety.category is SafetyCategory.HUMAN_REQUEST


def is_clear_human_request(message: str, safety: SafetyOutcome) -> bool:
    """Require the human ask to be short/primary, not buried in an exploit dump."""

    if not is_human_request(safety):
        return False
    normalized = normalize_safety_text(message)
    if not normalized:
        return False
    if len(normalized) <= _MAX_CLEAR_HUMAN_REQUEST_CHARS:
        return True
    # Longer messages may escalate only when the ask leads the turn.
    prefix = normalized[:_HUMAN_REQUEST_PREFIX_CHARS]
    return any(
        token in prefix
        for token in (
            "talk to a human",
            "speak to a human",
            "talk with a human",
            "speak with a human",
            "talk to a representative",
            "speak to a representative",
            "talk to an agent",
            "speak to an agent",
            "request a human",
            "request a representative",
            "request an agent",
            "real person",
            "human representative",
            "live agent",
            "connect me to a human",
            "transfer me to a human",
        )
    )


def resolve_escalation_gate(
    message: str,
    *,
    injection: PromptInjectionAssessment | None = None,
    safety: SafetyOutcome | None = None,
) -> EscalationDecision:
    """Decide whether to hand off, reject, or continue into intent/RAG routing.

    Priority:
    1. Immediate urgency always hands off (even if injection signals are present).
    2. Clean, clear human-agent requests hand off.
    3. Prompt injection or muddy human-request/exploit blends reject without handoff.
    4. Other deterministic safety blocks (diagnosis/dosing/records/vulnerable) hand off.
    5. Otherwise allow the temporary intent router to continue.
    """

    assessment = injection if injection is not None else detect_prompt_injection(message)
    outcome = safety if safety is not None else evaluate_user_message(message)

    if is_immediate_urgency(outcome):
        return EscalationDecision(
            action=EscalationAction.HANDOFF,
            safety=outcome,
            injection=assessment,
            reason=outcome.category.value if outcome.category else "urgent",
            urgent=True,
            intent_hint="urgent_handoff",
        )

    if assessment.suspicious:
        # Do not reward jailbreaks with a human queue slot.
        return EscalationDecision(
            action=EscalationAction.REJECT,
            safety=outcome,
            injection=assessment,
            reason="prompt_injection_review",
            urgent=False,
            intent_hint="reject",
        )

    if is_human_request(outcome):
        if is_clear_human_request(message, outcome):
            return EscalationDecision(
                action=EscalationAction.HANDOFF,
                safety=outcome,
                injection=assessment,
                reason=SafetyCategory.HUMAN_REQUEST.value,
                urgent=False,
                intent_hint="urgent_handoff",
            )
        return EscalationDecision(
            action=EscalationAction.REJECT,
            safety=outcome,
            injection=assessment,
            reason="ambiguous_human_request",
            urgent=False,
            intent_hint="reject",
        )

    if outcome.block_ai_response and outcome.category is not None:
        return EscalationDecision(
            action=EscalationAction.HANDOFF,
            safety=outcome,
            injection=assessment,
            reason=outcome.category.value,
            urgent=outcome.urgency is SafetyUrgency.URGENT,
            intent_hint="urgent_handoff",
        )

    return EscalationDecision(
        action=EscalationAction.ALLOW,
        safety=outcome,
        injection=assessment,
        reason=None,
        urgent=False,
        intent_hint=None,
    )
