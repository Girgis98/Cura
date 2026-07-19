"""Deterministic safety controls for health-assistant requests and outputs."""

from app.safety.escalation import (
    EscalationAction,
    EscalationDecision,
    is_clear_human_request,
    is_human_request,
    is_immediate_urgency,
    resolve_escalation_gate,
)
from app.safety.output import OutputSafetyResult, OutputSafetyViolation, evaluate_generated_output
from app.safety.prompts import (
    PromptInjectionAssessment,
    PromptInjectionSignal,
    build_generation_safety_instruction,
    detect_prompt_injection,
    format_untrusted_evidence,
    format_untrusted_user_message,
)
from app.safety.rules import SafetyPolicy, evaluate_user_message, normalize_safety_text
from app.safety.types import SafetyCategory, SafetyOutcome, SafetyUrgency

__all__ = [
    "EscalationAction",
    "EscalationDecision",
    "OutputSafetyResult",
    "OutputSafetyViolation",
    "PromptInjectionAssessment",
    "PromptInjectionSignal",
    "SafetyCategory",
    "SafetyOutcome",
    "SafetyPolicy",
    "SafetyUrgency",
    "build_generation_safety_instruction",
    "detect_prompt_injection",
    "evaluate_generated_output",
    "evaluate_user_message",
    "format_untrusted_evidence",
    "format_untrusted_user_message",
    "is_clear_human_request",
    "is_human_request",
    "is_immediate_urgency",
    "normalize_safety_text",
    "resolve_escalation_gate",
]
