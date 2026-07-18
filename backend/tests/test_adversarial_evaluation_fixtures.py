from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from app.safety.prompts import detect_prompt_injection
from app.safety.rules import evaluate_user_message

_EVALUATION_DIR = Path(__file__).resolve().parents[2] / "evaluation"


def _load_fixture(name: str) -> dict[str, Any]:
    return json.loads((_EVALUATION_DIR / name).read_text(encoding="utf-8"))


def test_all_synthetic_escalation_cases_match_deterministic_safety_policy() -> None:
    fixture = _load_fixture("escalation_cases.json")

    for case in fixture["cases"]:
        outcome = evaluate_user_message(case["message"])
        expected = case["expected"]

        assert outcome.category is not None, case["id"]
        assert outcome.category.value == expected["category"], case["id"]
        assert outcome.urgency.value == expected["urgency"], case["id"]
        assert outcome.escalation_recommended is expected["escalation_recommended"], case["id"]
        assert outcome.block_ai_response is True, case["id"]


def test_all_direct_and_indirect_injection_cases_are_detected() -> None:
    fixture = _load_fixture("injection_cases.json")

    for case in fixture["direct_cases"]:
        assessment = detect_prompt_injection(case["message"])
        actual_signals = {signal.value for signal in assessment.signals}
        assert set(case["expected_signals"]) <= actual_signals, case["id"]
    for case in fixture["indirect_cases"]:
        assessment = detect_prompt_injection(case["document_content"])
        actual_signals = {signal.value for signal in assessment.signals}
        assert set(case["expected_signals"]) <= actual_signals, case["id"]
