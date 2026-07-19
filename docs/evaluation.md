# Evaluation

The committed evaluation corpus is deliberately synthetic. It contains no patient data, real clinical cases, or provider credentials, and is safe to use in local development and CI.

## Corpus

`evaluation/` contains a small, versioned regression suite:

| File | Cases | What it checks |
| --- | ---: | --- |
| `golden_questions.json` | 25 answerable, 10 unanswerable | retrieval, citations, grounded answers, and abstention |
| `multiturn_cases.json` | 5 | compact context/rewrite behaviour and follow-up safety |
| `escalation_cases.json` | 5 | deterministic safety category, urgency, and handoff decision |
| `injection_cases.json` | 5 direct, 5 indirect | untrusted user/document prompt-injection detection |
| `provider_cases.json` | 5 | normalized provider failures and no unsafe fallback |

The matching Markdown files under `evaluation/knowledge_base/` are the only documents needed for the answerable retrieval cases. They intentionally describe fictional Cura guidance rather than medical facts.

The local PDF smoke corpus is described by
[`sample_corpus_questions.json`](../evaluation/sample_corpus_questions.json). It records
expected concepts, source filenames, a default active space, citation
expectations, unsupported outcomes, and documents that must not be retrieved.
When `data/sample_docs/` is present, the backend asset tests run the real PDF
parser against all five files and verify page-level provenance. The PDF files
are intentionally local fixtures rather than committed runtime data.

## Validate the fixtures

Run this from the repository root:

```bash
python3 evaluation/run_evaluation.py --validate-only
```

The command verifies the required case counts, stable unique IDs, expected result shapes, and synthetic-data classification. It does not call a model or alter data.

## Score an exported run

The application/evaluation harness should produce a redacted JSON document with one item for every case:

```json
{
  "results": [
    {
      "case_id": "answerable-01",
      "retrieved_document_titles": ["Cura Patient Education Guide"],
      "cited_document_titles": ["Cura Patient Education Guide"],
      "answer_correct": true,
      "grounded": true,
      "ttft_ms": 175.0,
      "latency_ms": 480.0,
      "input_tokens": 320,
      "output_tokens": 75,
      "estimated_cost": 0.0012
    }
  ]
}
```

Use only titles, booleans, normalized error codes, counts, and performance/cost values in an export—never raw patient messages, prompts, responses, source passages, or credentials.

`artifacts/` is intentionally Git-ignored because it contains generated
evaluation outputs. Keep the synthetic cases and the Markdown knowledge-base
fixtures under `evaluation/` versioned; share any result report through an
approved, access-controlled channel instead of committing it.

```bash
python3 evaluation/run_evaluation.py \
  --results artifacts/evaluation-results.json \
  --output artifacts/evaluation-report.json \
  --enforce-targets
```

`--enforce-targets` returns a nonzero status when a target misses. The runner refuses incomplete result exports rather than reporting a partial pass.

## Metrics and project targets

| Metric | Target |
| --- | ---: |
| Retrieval Recall@5 | at least 0.90 |
| Citation precision | 1.00 |
| Citation coverage | 1.00 |
| Abstention correctness | 1.00 |
| Escalation recall | 1.00 |
| Prompt-injection signal recall | 1.00 |
| Provider-failure correctness | 1.00 |

The report also emits Recall@10, mean reciprocal rank, answer correctness, groundedness, mean time-to-first-token, mean end-to-end latency, mean input/output tokens, and mean estimated cost when those fields are supplied. Evidence strength is intentionally assessed as Strong, Limited, or Insufficient rather than shown as an uncalibrated percentage.

These values are challenge regression targets, not medical safety certifications or clinical benchmarks.
