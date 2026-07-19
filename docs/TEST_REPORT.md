# Test and evaluation report

This report summarizes verification that can be reproduced from the submission
tree. Counts below reflect the `2026-07-19` release-gate run recorded in the
root README; re-run the commands before treating the numbers as current.

## How to reproduce

```bash
# Requires .env for Compose validation (copy from .env.example if needed)
make test-all
```

Individual suites:

```bash
make backend-check
make backend-integration    # Docker required (Testcontainers)
make frontend-all-container # Playwright container; no host Node 20 required
make evaluation
make docs-check
make compose-check
```

## Recorded release-gate result (2026-07-19)

| Suite | Result |
| --- | --- |
| Backend Ruff, format, mypy, pip-audit | Passed |
| Backend unit/API/story tests | 434 passed; 1 intentional Testcontainers skip in the default collection |
| PostgreSQL/pgvector integration | 11 passed with Docker |
| Frontend lint, typecheck, production build | Passed (Playwright container path) |
| Playwright browser smoke | 26 passed (mocked API journeys) |
| Evaluation fixture validation | 60 synthetic cases valid |
| Compose config + documentation links | Passed |
| `pip-audit` | No known vulnerabilities reported |

## What CI covers versus what needs a live provider

Deterministic CI and `make test-all` cover authorization, handoff state,
retrieval contracts, safety fixtures, and UI smoke with mocked APIs. Live LLM
inference, GPU model downloads, and end-to-end grounded answers against a
configured provider depend on local credentials or enabled Compose profiles and
are validated manually with [DEMO_GUIDE.md](DEMO_GUIDE.md).

## Related maps

- Role catalogue: [user-workflows.md](user-workflows.md)
- Screen and story audit: [workflow-audit.md](workflow-audit.md)
- Coverage matrix: [test-coverage-matrix.md](test-coverage-matrix.md)
- Assessment requirement mapping: [assessment-traceability.md](assessment-traceability.md)
