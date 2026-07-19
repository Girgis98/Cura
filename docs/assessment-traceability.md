# Assessment traceability

This matrix maps the AI Engineer technical challenge requirements to
executable evidence in this repository. Statuses describe implemented
behavior and tests, not merely a UI label or design intention.

## Mandatory requirements

| Assessment requirement | Status | Repository evidence | Validation |
| --- | --- | --- | --- |
| AI chatbot and user questions | Complete | `frontend/app/chat`, `backend/app/api/v1/conversations.py` | Playwright patient chat; API contract tests |
| Private-knowledge-base RAG | Complete | `backend/app/ingestion`, `backend/app/rag`, PostgreSQL/pgvector | pgvector/FTS integration; RAG unit tests; sample-PDF manifest |
| Multi-message context | Complete | `backend/app/conversations/service.py`, summary/history handling | conversation and multi-turn tests; Playwright chat flow |
| Private deployment | Complete | `compose.yaml`, `Makefile`, health checks, optional local runtimes | `make deploy`; live/readiness checks |
| Human escalation | Complete | `backend/app/handoff`, patient and agent routes/UI | handoff state tests; S5 story; agent Playwright journey |
| Escalation history preservation | Complete | durable conversations/messages/citations/handoff/audit rows | S2/S5 stories; PostgreSQL integration suite |
| Human takeover and return to AI | Complete | atomic claim, ownership guard, return/close transitions | S4/S5 stories; agent UI tests |
| Patient-information protection | Complete for challenge scope | JWT/RBAC, private storage, membership filtering, redacted telemetry | RBAC matrix, isolation, security, and redaction tests |
| API security | Complete for challenge scope | FastAPI auth dependencies, role/service checks, validation, rate limiting | 84-case RBAC matrix; contract/error tests |
| Prompt-injection protection | Complete defense-in-depth | `app/ingestion/scanner.py`, `app/safety/rules.py`, untrusted prompts, output/citation validation | direct/indirect injection fixtures and story S8 |
| Sensitive-data protection | Complete for challenge scope | encrypted provider credentials, SSRF checks, secret masking, privacy policy | provider/security tests; no-secret logging assertions |
| Audit logging | Complete | `app/audit`, persisted handoff/provider/document/review/user events | audit and story tests |
| Source code | Complete | `backend/`, `frontend/`, `evaluation/`, `compose.yaml` | repository and CI checks |
| Setup README | Complete | root `README.md` with verified Compose, demo, provider, and test paths | `scripts/check_docs.py` |
| High-level architecture diagram | Complete | Mermaid diagram in `docs/architecture.md` | documentation link check |
| API documentation | Complete | `docs/api.md` plus generated `/openapi.json` and `/docs` | OpenAPI contract tests |
| 1–2 page technical explanation | Complete | [`TECHNICAL_OVERVIEW.md`](TECHNICAL_OVERVIEW.md) | documentation link check and manual length review |
| Setup / deployment guide | Complete | root `README.md` and [`DEPLOYMENT.md`](DEPLOYMENT.md) | `scripts/check_docs.py` |
| Demonstration guide | Complete | [`DEMO_GUIDE.md`](DEMO_GUIDE.md) | documentation link check |
| Test report | Complete | [`TEST_REPORT.md`](TEST_REPORT.md) | re-run `make test-all` to refresh counts |

## Bonus requirements

| Bonus | Status | Evidence |
| --- | --- | --- |
| Streaming responses | Complete | SSE route/client, token-bounded streaming tests, Playwright chat path |
| Conversation memory | Complete | bounded history and summary, multi-turn fixtures/tests |
| Source citations | Complete | prompt-local IDs, server validator, citation snapshots, UI source panels |
| Confidence scoring | Complete as evidence labels | Strong/Limited/Insufficient server calculation and UI labels |
| Local LLM support | Implemented; live inference depends on enabled profile/model | Ollama/vLLM adapters, Compose profiles, provider tests, deployment defaults; live model calls are not part of CI |
| Prompt-injection controls beyond documentation | Complete | scanner, safety rules, untrusted delimiters, citation/output guards |
| Automated testing | Complete | 434 backend tests, 11 PostgreSQL integration tests, 26 Playwright tests, evaluation fixtures |
| Monitoring and logging | Complete for challenge scope | OpenTelemetry, Prometheus metrics, structured redacted logs, optional Langfuse |
| Docker Compose/Kubernetes deployment | Docker Compose complete; Kubernetes not implemented | `compose.yaml`, `make deploy`, health checks |
| CI/CD pipeline | Complete | `.github/workflows/ci.yml` and `make test-all` gate |

The administrator model-debugging path is available at `/admin/playground`.
It is intentionally outside the patient RAG contract: it uses an
`admin_playground` conversation, the shared token-aware memory service,
request-context preview, and SSE streaming, while omitting clinical answer
formatting, patient citations, and handoff orchestration. Admin-only API and
memory/playground tests cover its persistence and reset boundaries.

## Evaluator path

```text
make deploy
  -> (optional) configure and preview a model in Admin -> LLM playground
  -> sign in with the documented patient account
  -> select a published space
  -> ask a supported question and inspect citations
  -> ask a follow-up question in the same conversation
  -> ask an unsupported/risky question or request a representative
  -> sign in as the agent, claim, reply, and return to AI
  -> inspect audit events and health/metrics endpoints
```

The expanded provider, moderation, and private-request screens remain
available, but they are not prerequisites for demonstrating the assessment's
core workflow. Synthetic `evaluation/knowledge_base/` files are versioned for
portable demos. The larger PDFs under `data/sample_docs/` are local fixtures
and are intentionally ignored as runtime/sample data; their question manifest
and parser/provenance coverage are checked when those files are present.

## Honest limits

The assessment does not require OIDC/MFA, formal healthcare compliance,
malware scanning, a Kubernetes-only deployment, distributed stream
cancellation, or an autonomous review model. Those remain documented future
work rather than implied capabilities. The Compose local model services are
real, but provider downloads and GPU inference are environment-dependent and
therefore validated separately from deterministic CI.
