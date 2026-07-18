# Architecture quality and Sentrux evidence

## Scope and reproducibility

Run the source-only architecture scan from the repository root through the
configured Sentrux MCP server. The scanner in Sentrux v0.5.7 uses
`git ls-files -z` for a Git repository, then reads the current working-tree
contents of those tracked paths. It does not use untracked generated output as
application source. `make architecture-check` runs the checked-in Sentrux
constraints against a disposable Git snapshot containing tracked files plus
non-ignored working-tree files. This is necessary because the direct v0.5.7
Git scan otherwise cannot see newly created, unstaged maintained modules. The
wrapper does not alter the caller's index or staging area. It is kept separate
from `make test-all` because the application test image intentionally does not
bundle the architecture tool.

The repository `.gitignore` excludes generated or local-only paths, including
Python environments/caches, `frontend/node_modules/`, `.next/`, every
`frontend/.next-*/` variant, coverage, Playwright output, test results,
`dist/`, `build/`, `artifacts/`, traces, and local secrets. These exclusions
are legitimate because they are not maintained application source. We do not
exclude `backend/app`, `frontend/app`, `frontend/components`, `frontend/lib`,
tests, migrations, fixtures, or versioned lockfiles to inflate a score.

`frontend/package-lock.json` remains versioned for reproducible frontend
installs. Sentrux parses it as JSON for the treemap, but it has no resolved
dependency edge and is not one of the 148 graph nodes used by the current
architecture metrics. It is therefore not a source-architecture contributor.

The historical GUI screenshot showed generated `.next-e2e-*` `page.js` files
and generated `validator.ts`. Those paths do not exist as tracked maintained
source; the current CLI/MCP scan proves the corrected scope. The change to the
generic `.next-*` ignore pattern prevents a future local build variant from
being accidentally added to a filesystem-based scan.

## Baseline

The screenshot-provided run is retained as historical context only. It cannot
be compared directly with current metrics because it included generated Next
output.

| Metric | Historical generated-artifact run | Corrected source-only baseline | Notes |
| --- | ---: | ---: | --- |
| Overall quality | 4720 | 6227 | Geometric mean of five root-cause scores |
| Modularity | 4138 (Q about 0.12) | 4071 (Q 0.110690) | Main current bottleneck |
| Acyclicity | 10000 | 10000 | Zero cycles; protected by `.sentrux/rules.toml` |
| Depth | 5714 (6) | 5714 (6) | Longest import dependency chain |
| Equality | 4681 (G about 0.53) | 5240 (G 0.476043) | Inverse cyclomatic-complexity Gini |
| Redundancy | 2117 | 7678 (R 0.232162) | Inverse dead/duplicate-function ratio |
| Import edges | about 401 | 472 scored / 492 raw | 20 Python module-declaration edges are excluded from health metrics |
| Files | about 341 | 221 | 148 dependency-graph nodes |

The source-only baseline contains 39,667 lines and 406 cross-module edges.
It was captured with `sentrux.scan`, `sentrux.health`, and `sentrux.dsm` in the
Sentrux MCP server. `sentrux session_start` holds the same 6227 baseline for
the active refactoring session. The exact machine-readable baseline is checked
in at [sentrux-baseline-source-only.json](architecture-quality/sentrux-baseline-source-only.json).
A final snapshot will be added beside it after the refactoring batches finish.

## Metric semantics

Sentrux v0.5.7 computes the quality signal as the geometric mean of:

```text
modularity  = (Newman directed Q + 0.5) / 1.5
acyclicity  = 1 / (1 + cycle count)
depth       = 1 / (1 + maximum dependency depth / 8)
equality    = 1 - cyclomatic-complexity Gini
redundancy  = 1 - ((dead functions + duplicate-function instances) / total functions)
```

Newman Q is calculated from deduplicated import and call edges, grouped by
path-derived module. It measures source clustering, not line count. The
heuristic `test_gaps` score is not test coverage and is not used as a quality
score in this document.

## Root causes and ranked plan

| Priority | Area | Actual concern | Planned correction | Risk |
| --- | --- | --- | --- | --- |
| 1 | `app/ingestion/worker.py` | One module owns leases, parsing, chunk persistence, embedding/index state, audit, and the worker loop; it has weak direct characterization coverage. | Add focused tests, then extract job lifecycle and pure preparation while retaining worker entry points. | Medium |
| 2 | `app/rag/workflow.py` | A 1,233-line orchestration module owns prompt construction, stream cancellation, provider/retrieval orchestration, persistence, safety, and SSE output. | Extract pure prompting and stream-control modules; preserve public workflow behavior and compatibility exports. | Medium |
| 3 | provider policy/service | Duplicate provider policy vocabulary and API-schema coupling in application services. | Consolidate canonical policy contracts and move presentation mapping to the API boundary incrementally. | Medium |
| 4 | frontend contracts/chat | All-domain `lib/types.ts` and chat wire-format/state helpers are broadly coupled. | Introduce domain contract modules behind a compatibility facade; extract pure chat stream normalization. | Low–medium |
| 5 | provider/knowledge-base screens | Large components and services have several real subdomains. | Defer panel/service splitting until prior batches prove value; do not create generic framework abstractions. | Medium–high |

`config.py`, ORM `domain.py`, persistent enums, shared UI primitives, and the
V1/V2 shell selector are intentionally retained in the first pass: they are
legitimate composition, persistence, vocabulary, or compatibility boundaries.

## Validation policy

Every batch runs its focused tests first, then appropriate static checks and a
Sentrux rescan. The final verification runs:

```bash
make test-all
make deploy
sentrux check .
```

The final section of this document will record changed responsibilities,
compatibility measures, final metrics, remaining debt, and exact validation
results.
