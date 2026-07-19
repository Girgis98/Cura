# Cura AI Health Assistant

Cura is a production-shaped, private-deployment-oriented health-information
assistant. It is a modular monolith: a Next.js application, a FastAPI API,
PostgreSQL/pgvector, and a dedicated ingestion worker run together through
Docker Compose.

It is designed to answer from an administrator-managed knowledge base, show
validated source citations, abstain when evidence is inadequate, and transfer
ownership to a human representative for unsafe, unsupported, or
patient-specific conversations.

> **Important:** Cura provides general information from its configured
> knowledge base. It is not a diagnostic, prescribing, emergency, or
> regulatory-compliant healthcare system. Do not use the demo configuration
> with real patient data.

## What is included

- JWT authentication, Argon2 password hashing, and patient/agent/moderator/
  review-agent/admin RBAC.
- PDF, DOCX, Markdown, HTML, and TXT ingestion with provenance-aware chunks,
  duplicate checks, extraction diagnostics, and prompt-injection signals.
- PostgreSQL full-text search plus pgvector dense retrieval, reciprocal rank
  fusion, deduplication, evidence labels, abstention, and server-validated
  citations.
- Bounded multi-turn memory, structured generation, Server-Sent Events (SSE),
  deterministic health-safety checks, and emergency-oriented escalation.
- A shared, token-aware memory service for patient chat and the administrator
  LLM playground; older turns are summarized only when the selected model's
  context budget requires it.
- An auditable human-handoff state machine with an atomic queue claim; the AI
  cannot respond while a human owns a conversation.
- Provider setup for local, cloud, and compatible APIs, with separately
  configured generation and embedding roles, encrypted credentials, privacy
  policy checks, runtime configuration history, and versioned embedding
  indexes.
- A patient chat, human-agent queue, published-space browser, private
  knowledge-base request/review workflow, knowledge-base administration area,
  provider-setup interface, and administrator LLM playground for testing a
  selected model without patient RAG orchestration.
- Structured redacted logs, OpenTelemetry instrumentation, Prometheus metrics,
  an opt-in local observability overlay, synthetic evaluation fixtures, and
  unit, integration, provider, safety, and browser smoke tests.

See [the architecture](docs/architecture.md), [RAG design](docs/rag-design.md),
[handoff design](docs/handoff.md), [provider design](docs/provider-design.md),
[security design](docs/security.md), [user workflows](docs/user-workflows.md),
[conversation memory](docs/conversation-memory.md), and
[API guide](docs/api.md) for implementation boundaries.

## Assessment deliverables

| Deliverable | Location |
| --- | --- |
| Source code | Repository root (`backend/`, `frontend/`, `evaluation/`, `compose.yaml`) |
| Setup and deployment instructions | This README and [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md) |
| High-level architecture diagram | Mermaid diagram in [docs/architecture.md](docs/architecture.md) |
| API documentation | [docs/api.md](docs/api.md) and interactive OpenAPI at `/docs` |
| Technical explanation | [docs/TECHNICAL_OVERVIEW.md](docs/TECHNICAL_OVERVIEW.md) |
| Security considerations | [docs/security.md](docs/security.md) |
| Test and evaluation report | [docs/TEST_REPORT.md](docs/TEST_REPORT.md) |
| Demonstration guide | [docs/DEMO_GUIDE.md](docs/DEMO_GUIDE.md) |
| Assessment traceability | [docs/assessment-traceability.md](docs/assessment-traceability.md) |
| RAG and evidence design | [docs/rag-design.md](docs/rag-design.md) |
| Human handoff design | [docs/handoff.md](docs/handoff.md) |
| Provider and privacy design | [docs/provider-design.md](docs/provider-design.md) |
| Observability design | [docs/observability.md](docs/observability.md) |
| User-story catalogue | [docs/user-workflows.md](docs/user-workflows.md) |
| Screen/API workflow audit | [docs/workflow-audit.md](docs/workflow-audit.md) |
| Automated coverage matrix | [docs/test-coverage-matrix.md](docs/test-coverage-matrix.md) |

For the assessment submission, start with the concise
[technical overview](docs/TECHNICAL_OVERVIEW.md) and the
[assessment traceability matrix](docs/assessment-traceability.md).

## Quick start with Docker Compose

Docker Engine and the Docker Compose plugin are the only prerequisites for the
core demo.

~~~bash
docker compose up --build
~~~

Wait for the containers to become healthy, then open:

| Service | Address |
| --- | --- |
| Patient, agent, and admin UI | <http://localhost:3000> |
| FastAPI OpenAPI UI | <http://localhost:8000/docs> |
| API liveness/readiness | <http://localhost:8000/health/live>, <http://localhost:8000/health/ready> |
| Prometheus metrics | <http://localhost:8000/metrics> |

The API and UI bind to loopback in the supplied Compose file. PostgreSQL,
document storage, and local model services are not published to the host.

The default development configuration works without an environment file. To
override it, copy the example and edit only the values appropriate for your
local machine:

~~~bash
cp .env.example .env
~~~

Use a random CURA_JWT_SECRET_KEY outside development. Set
CURA_CREDENTIAL_ENCRYPTION_KEY before saving any cloud-provider credential;
the application intentionally refuses to persist a secret without an
encryption key.

### Development-only demo accounts

| Role | Email | Password |
| --- | --- | --- |
| Patient | patient@cura.example.com | demo-password-2026 |
| Human agent | agent@cura.example.com | demo-password-2026 |
| Moderator | moderator@cura.example.com | demo-password-2026 |
| Review agent | review@cura.example.com | demo-password-2026 |
| Administrator | admin@cura.example.com | demo-password-2026 |

These accounts are seeded only when CURA_ENVIRONMENT=development and
CURA_SEED_DEMO_USERS=true. They are synthetic credentials, not a production
identity solution.

## Five-minute recruiter demo

Follow the step-by-step evaluator path in
[docs/DEMO_GUIDE.md](docs/DEMO_GUIDE.md). Summary:

1. Start the stack and sign in as the administrator.
2. Open **Admin → Provider setup**. Configure an approved local or cloud
   connection, discover/validate a model, assign generation and embedding
   profiles, and activate the runtime configuration. The privacy review must
   explicitly allow any healthcare context that would leave the private
   environment. Until a runtime is activated, API startup logs
   `assistant.runtime_not_ready`, Admin home shows a setup banner, and patient
   chat blocks knowledge questions with an **Assistant not ready** status.
3. Open **Admin → Knowledge base**, create a space, upload one or more
   synthetic files from evaluation/knowledge_base/, wait for them to become
   ready, then publish the space. Inspect extracted chunks or use the
   space-scoped retrieval test before publication.
   For reusable sources, choose **Ingested document library (unassigned)**
   during upload; after ingestion is ready, add the source to the selected
   space from the library table. Removing it from a space returns it to the
   library and excludes it from future retrieval without deleting its stored
   chunks or historical citation snapshots.
4. Alternatively, sign in as the patient and open **Knowledge bases →
   Requests**. Save a request with one or more files, submit it, then sign in
   as a moderator to validate, preview, and approve it. Until approval, the
   attachments are private pending files with no ingestion job or retrieval
   presence. Approval creates the private space and queues indexing.
5. As the patient, choose a published allowed space, which starts a new
   conversation permanently associated with that one space. The chat history
   remains available but conversations never blend knowledge bases. Ask a
   question covered by the selected guide; the SSE response presents the
   answer, evidence strength, and expandable validated citations.
6. Ask for a representative or use a risky/unsupported prompt. Cura shows the
   safety response and queues a human handoff rather than fabricating an
   answer.
7. Sign in as the agent in a second browser session. Open **Agent**, claim the
   queued conversation, send a patient-visible reply or private note, and
   return ownership to the AI. AI generation remains blocked throughout
   HUMAN_ACTIVE.
8. Optionally open the metrics endpoint or the observability overlay to show
   correlated, redacted operational signals.
9. For model diagnostics, open **Admin → LLM playground**. Select a saved
   provider/model, edit the system prompt, preview the exact token-budgeted
   context, then send a prompt and watch the raw model stream. This path is
   admin-only, uses synthetic-demo policy, skips patient RAG and safety
   orchestration prompts, and still persists bounded conversation memory.

### Deployment-managed local runtimes

Local runtimes are selected by the deployment operator in `.env`, then Docker
Compose starts the matching services with the normal command. The browser
never receives Docker-socket access. Set the application allowlist and its
matching Compose profiles before starting the stack:

~~~dotenv
# Show only these local options in Provider setup.
CURA_LOCAL_RUNTIME_ALLOWLIST=ollama,infinity,vllm,hugging_face_local

# Docker Compose consumes this automatically during `docker compose up`.
# vLLM is fixed and resident; enable local-embeddings only when Infinity is
# the selected embedding service.
COMPOSE_PROFILES=ollama,local-vllm

# Required for native Hugging Face Transformers generation or embeddings.
CURA_UV_EXTRAS=--extra local-ml
~~~

Then apply the new deployment configuration. The Make target also removes
containers belonging to profiles that were disabled in `.env`, so stale GPU
models do not remain resident after switching from Infinity to vLLM (or back):

~~~bash
make deploy
~~~

Use only the methods supported by the host. For example, an Ollama-only
deployment sets `CURA_LOCAL_RUNTIME_ALLOWLIST=ollama` and
`COMPOSE_PROFILES=ollama`. The API independently enforces the allowlist, so a
saved or hand-crafted request cannot configure a disabled local runtime.

Ollama starts as a private daemon with the quantized GGUF model
`hf.co/unsloth/Qwen3.5-0.8B-GGUF:Q4_K_M` stored on disk. This is the balanced
Q4_K_M variant of the Unsloth `Qwen3.5-0.8B-GGUF` repository. It keeps no
model in VRAM between requests by default and loads one lazily when inference begins.
In **Admin → Provider setup**, search the public Ollama catalog or inspect the
running API, save an Ollama connection using `http://ollama:11434`, and
explicitly pull another candidate when you want to change the model. The
browser never controls Docker. vLLM instead loads its fixed role models at
process startup, while native Hugging Face loads lazily in the backend. Set
the following `.env` variables before Compose starts them:

~~~dotenv
INFINITY_EMBEDDING_MODEL=Alibaba-NLP/gte-Qwen2-1.5B-instruct
INFINITY_DEVICE=cuda
INFINITY_DTYPE=bfloat16
INFINITY_BATCH_SIZE=4
OLLAMA_DEFAULT_MODEL=hf.co/unsloth/Qwen3.5-0.8B-GGUF:Q4_K_M
OLLAMA_KEEP_ALIVE=0
OLLAMA_MAX_LOADED_MODELS=1
VLLM_CHAT_MODEL=Qwen/Qwen3.5-0.8B
VLLM_CHAT_GPU_MEMORY_UTILIZATION=0.24
VLLM_CHAT_MAX_MODEL_LEN=4096
VLLM_EMBEDDING_MODEL=Alibaba-NLP/gte-Qwen2-1.5B-instruct
VLLM_EMBEDDING_GPU_MEMORY_UTILIZATION=0.20
VLLM_EMBEDDING_MAX_MODEL_LEN=8192
VLLM_RERANKER_MODEL=BAAI/bge-reranker-v2-m3
VLLM_RERANKER_GPU_MEMORY_UTILIZATION=0.11
HF_TOKEN=
~~~

Changing an Infinity or vLLM model is a deployment change: update `.env` and
recreate the relevant service. Cura never tries to launch or restart a model
container from an admin browser. Changing an Ollama model is a runtime pull
through the already-running Ollama API and does not require a Compose restart;
the daemon loads the selected model only when it receives a request and
unloads it after the configured keep-alive period.
Use `http://infinity:7997` for Infinity v2
(it serves native `GET /models` and `POST /embeddings` at the root),
`http://vllm-chat:8000/v1`, `http://vllm-embeddings:8000/v1`, or
`http://vllm-reranker:8000/v1` in Provider setup. The reranker is optional;
when it is unavailable or unconfigured, Cura preserves RRF ordering and
records the skip rather than switching providers.

Compose explicitly passes the NVIDIA GPU to enabled local model services. The
vLLM defaults reserve 24%, 20%, and 11% for resident chat, embedding, and
reranking roles. Ollama is a separate lazy daemon and Infinity is not started
by `local-vllm`; this prevents duplicate GTE residency when vLLM is selected.
Raise a reservation only after measuring available VRAM, or disable an
optional runtime profile when the GPU cannot host all services together.

The chat and embedding services use vLLM eager execution so a first deployment
does not wait indefinitely for CUDA graph compilation on a shared GPU.

The vLLM embedding and reranker services use vLLM's `pooling` runner. vLLM
selects the embedding or score endpoint from each pooling model's metadata;
the older `--task embed` and `--task score` switches are not used.

### Default local GTE embeddings

The default local embedding model is
[`Alibaba-NLP/gte-Qwen2-1.5B-instruct`](https://huggingface.co/Alibaba-NLP/gte-Qwen2-1.5B-instruct).
Cura limits inputs to 8,192 tokens by default, a conservative operational
window relative to the model's 32k-token capacity. The model, token limit,
normalization, prefixes, batch size, and provider are versioned embedding
settings: changing any retrieval-affecting setting requires a new index.

For a dedicated local embedding service, enable `infinity` in
`CURA_LOCAL_RUNTIME_ALLOWLIST` and `local-embeddings` in `COMPOSE_PROFILES`.
Infinity requires a model at process startup, so it is deliberately an
explicit alternative to resident vLLM embeddings rather than a lazy companion
service. Do not enable both profiles on a constrained GPU unless the capacity
has been measured. `local-vllm` starts chat before embeddings and keeps all
three fixed vLLM roles resident.
For native in-process use instead, enable `hugging_face_local` and set
`CURA_UV_EXTRAS=--extra local-ml` before building. The optional dependency is
deliberately not part of the small default image and loads on first use. All
choices use the same index-versioning and privacy controls.

## Local development and verification

For local development install Python 3.11, [uv](https://docs.astral.sh/uv/),
Node.js 20+, and Docker (for PostgreSQL integration tests). The Python lockfile
is committed; use uv rather than pip for this project.

### Backend

~~~bash
cd backend
uv sync --frozen --all-groups
uv run ruff check .
uv run ruff format --check .
uv run mypy app
uv run pytest -q
uv run pip-audit
~~~

Run the PostgreSQL/pgvector integration suite with a Docker daemon available:

~~~bash
cd backend
CURA_RUN_TESTCONTAINERS=1 uv run pytest -q tests/integration
~~~

### Frontend

~~~bash
cd frontend
npm ci
npm run lint
npm run typecheck
npm run build
npx playwright install chromium
npm run test:e2e
~~~

On a fresh Linux CI runner use npx playwright install --with-deps chromium.
The committed browser tests use mocked API responses for fast role-level smoke
coverage; API, handoff, and retrieval behavior are covered by the backend
suite.

### Evaluation fixtures

The evaluation corpus contains only fictional Cura guides and synthetic
prompts. Validate its shape without calling a provider:

~~~bash
python3 evaluation/run_evaluation.py --validate-only
~~~

To score a redacted result export, see [docs/evaluation.md](docs/evaluation.md).
The published targets are regression goals, not clinical benchmarks.

### Make targets

~~~bash
make deploy             # apply .env, enable its Compose profiles, and deploy in background
make up                 # docker compose up --build interactively
make up-detached        # start the core stack in the background
make logs               # follow core logs
make backend-check      # sync, lint, type-check, test, audit
make frontend-check     # lint, type-check, and build
make frontend-e2e       # install Chromium and run browser smoke tests
make evaluation         # validate synthetic fixtures
make docs-check         # verify required docs and relative documentation links
make compose-check      # validate Compose configuration
make test-all           # run every verification suite (frontend runs in Playwright Docker)
~~~

make down stops the stack but preserves volumes. make reset-data is the
explicit destructive command for removing local database, document, model, and
metrics volumes. Deployment details are in
[docs/DEPLOYMENT.md](docs/DEPLOYMENT.md). Recorded verification results are in
[docs/TEST_REPORT.md](docs/TEST_REPORT.md).

## Observability

The core Compose file exposes safe application metrics at /metrics. It keeps
the deployment small by default. Start the optional local OpenTelemetry
collector and Prometheus overlay with:

~~~bash
docker compose \
  -f compose.yaml \
  -f infra/docker-compose.observability.yml \
  --profile observability up --build
~~~

Prometheus is then available only on <http://127.0.0.1:9090>. The default
collector is a local development sink. A private Langfuse deployment can
receive redacted OpenTelemetry data through a deployment-specific OTLP
configuration; it is deliberately not started by the core stack. Details and
data-handling constraints are in [docs/observability.md](docs/observability.md).

## Deployment and privacy notes

- The application records only safe telemetry fields by default: identifiers,
  counts, model/provider names, latency, configuration versions, and normalized
  outcome codes. Raw patient text, complete prompts/responses, source passages,
  and credentials are excluded.
- Provider policy defaults are conservative. Free and trial services are
  DEMO_ONLY; patient-facing traffic requires an explicitly approved provider.
  Local-to-cloud fallback is not automatic.
- Provider credentials are backend-only and encrypted at rest when configured.
  Never put them in frontend environment variables, prompts, logs, traces, or
  source control.
- The supplied in-process rate limiter, Compose storage, synthetic accounts,
  and local observability configuration are suitable for a challenge/demo
  environment. Production deployment needs managed identity/OIDC and MFA,
  secret management, malware scanning, backups and restore drills, networking
  controls, operational review, and a formal privacy/security assessment.
- Cura intentionally makes no HIPAA, GDPR, or other compliance claim.

## Troubleshooting

| Symptom | Check |
| --- | --- |
| docker compose up cannot start | Confirm Docker is running, then run docker compose config -q. Use docker compose logs backend worker for migration/worker diagnostics. |
| The UI cannot reach the API | Confirm <http://localhost:8000/health/ready> succeeds and rebuild the frontend if NEXT_PUBLIC_API_BASE_URL changed. The build argument is baked into the frontend image. |
| An uploaded document remains queued or failed | Inspect **Admin → Knowledge base**, worker logs, and the document failure reason. Parsing/embedding failures are retained rather than silently marked ready. |
| Chat abstains or has no citations | Verify a runtime configuration is active, documents are ready for its embedding-index version, and the question is supported by uploaded evidence. Use the admin retrieval test to inspect candidates. |
| Provider validation or persistence fails | Verify the endpoint/network and credential. Set CURA_CREDENTIAL_ENCRYPTION_KEY before saving a credential, and review the selected sensitive-data policy and privacy acknowledgement. |
| An agent cannot reply | The conversation must be queued and claimed by that agent. During HUMAN_ACTIVE, AI replies are intentionally disabled; only the assigned agent can respond or return it to AI. |
| Playwright cannot launch | Run cd frontend && npx playwright install chromium; on Linux CI use --with-deps. |
| You need a clean demo database | Stop the stack and run make reset-data; this permanently deletes local Compose volumes. |

## Verified release-gate result (2026-07-19)

The current deliverable was verified with `make test-all`. See
[docs/TEST_REPORT.md](docs/TEST_REPORT.md) for the suite breakdown and how to
reproduce it. In summary:

- Backend Ruff, formatting, mypy (98 source files), pip-audit, and **434
  passed** unit/API/story tests. The default run reports one intentional skip
  for the opt-in Testcontainers test; the integration target then passes **11
  tests** with Docker.
- Frontend lint, TypeScript typecheck, Next.js production build, and **26
  Playwright tests passed** in the pinned Playwright container.
- The synthetic evaluation manifest is valid: 60 cases (25 answerable, 10
  unanswerable, 5 multi-turn, 5 escalation, 5 direct-injection, 5
  indirect-injection, and 5 provider-failure).
- Compose configuration and documentation checks passed, and `pip-audit`
  reported no known vulnerabilities.

The host `make frontend-e2e` target requires Node.js 20+; `make test-all`
avoids host-version drift by running browser checks in the Playwright
container. Browser reports, traces, build output, coverage, local `.env`
files, and other runtime byproducts are ignored and are not deliverables.

## Project layout

~~~text
backend/       FastAPI modular monolith, Alembic, uv lockfile, pytest suite
frontend/      Next.js/TypeScript/Tailwind UI and Playwright smoke tests
evaluation/    Synthetic knowledge base, regression cases, scoring utility
infra/         Optional observability Compose overlay and collector config
docs/          Architecture, API, security, deployment, and assessment docs
compose.yaml   One-command core deployment
LICENSE        PolyForm Noncommercial License 1.0.0
~~~

## Documentation and source-control policy

The root README, the documents listed under **Assessment deliverables**, and
the synthetic evaluation knowledge base are versioned submission assets.
Internal working notes, generated architecture reports, browser artifacts, and
superseded design prototypes are not part of this branch. Update the relevant
document whenever an API contract, deployment setting, provider behaviour,
safety boundary, or verification flow changes, then run `make docs-check`.

Local `.env` files, package/build caches, browser reports, evaluation result
exports under `artifacts/`, coverage output, traces, and other runtime
byproducts are intentionally ignored. Do not place credentials, patient data,
or generated test output in documentation or source control.

The generated OpenAPI document at /openapi.json is the source of truth for
request and response schemas. [docs/api.md](docs/api.md) explains the route
groups and SSE event contract.

## License

This project is available for non-commercial use under the
[PolyForm Noncommercial License 1.0.0](LICENSE). Inspection, study,
modification, and non-commercial use are permitted. Commercial use, resale,
commercial hosting, or incorporation into commercial products requires
separate permission. This is a non-commercial source-available license, not
an OSI-approved open-source license that permits unrestricted commercial use.
