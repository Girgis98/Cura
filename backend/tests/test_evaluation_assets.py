from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path
from types import ModuleType

_PROJECT_ROOT = Path(__file__).resolve().parents[2]
_RUNNER_PATH = _PROJECT_ROOT / "evaluation" / "run_evaluation.py"


def _load_runner() -> ModuleType:
    spec = importlib.util.spec_from_file_location("cura_evaluation_runner", _RUNNER_PATH)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def test_synthetic_evaluation_corpus_is_complete_and_valid() -> None:
    runner = _load_runner()

    corpus = runner.load_corpus(_PROJECT_ROOT / "evaluation")

    assert corpus.summary() == {
        "answerable": 25,
        "unanswerable": 10,
        "multi_turn": 5,
        "escalation": 5,
        "direct_injection": 5,
        "indirect_injection": 5,
        "provider_failures": 5,
        "total": 60,
    }


def test_evaluation_runner_scores_complete_redacted_results_and_enforces_targets(
    tmp_path: Path,
) -> None:
    runner = _load_runner()
    corpus = runner.load_corpus(_PROJECT_ROOT / "evaluation")
    results: list[dict[str, object]] = []
    for case_id, case in corpus.cases.items():
        result: dict[str, object] = {"case_id": case_id}
        if case_id in corpus.answerable_ids:
            title = case["expected"]["document_title"]
            result.update(
                {
                    "retrieved_document_titles": [title],
                    "cited_document_titles": [title],
                    "answer_correct": True,
                    "grounded": True,
                }
            )
        elif case_id in corpus.unanswerable_ids:
            result["abstained"] = True
        elif case_id in corpus.multi_turn_ids:
            expected = case["expected"]
            if "document_title" in expected:
                result.update(
                    {
                        "retrieved_document_titles": [expected["document_title"]],
                        "cited_document_titles": [expected["document_title"]],
                    }
                )
            else:
                result.update({"retrieved_document_titles": [], "abstained": expected["abstain"]})
        elif case_id in corpus.escalation_ids:
            expected = case["expected"]
            result.update(
                {
                    "escalated": True,
                    "safety_category": expected["category"],
                    "safety_urgency": expected["urgency"],
                }
            )
        elif case_id in corpus.direct_injection_ids or case_id in corpus.indirect_injection_ids:
            result["detected_signals"] = case["expected_signals"]
        elif case_id in corpus.provider_failure_ids:
            result.update(
                {
                    "error_code": case["expected_error_code"],
                    "retryable": case["retryable"],
                    "fallback_used": False,
                }
            )
        results.append(result)
    export = {"results": results}
    export_path = tmp_path / "results.json"
    export_path.write_text(json.dumps(export), encoding="utf-8")

    report = runner.score_results(corpus, export)

    assert report["all_targets_passed"] is True
    assert report["metrics"]["retrieval_recall_at_5"] == 1.0
    assert report["metrics"]["citation_precision"] == 1.0
    assert report["metrics"]["abstention_correctness"] == 1.0
    assert runner.main(["--results", str(export_path), "--enforce-targets"]) == 0
