# Cura architecture

## Outcome

Cura is a modular monolith that keeps health-information retrieval,
conversation ownership, provider privacy policy, and audits in one
transactional PostgreSQL-backed application. The architecture deliberately
uses LangChain for model/retrieval abstractions, not as the authority for
security-critical state.

~~~mermaid
flowchart LR
    P[Patient UI] --> API[FastAPI modular monolith]
    H[Human agent UI] --> API
    A[Admin UI] --> API

    API --> AUTH[JWT auth and RBAC]
    AUTH --> CONV[Conversation service]
    CONV --> SAFE[Safety and escalation gate]
    SAFE -->|AI active| INTENT[Small-talk intent gate]
    INTENT -->|knowledge query| RAG[Grounded RAG workflow]
    INTENT -->|soft prompt| REPLY[Direct soft-prompt LLM reply]
    SAFE -->|handoff| HANDOFF[Persisted handoff state machine]

    RAG --> REWRITE[Contextual query rewrite]
    REWRITE --> DENSE[pgvector dense retrieval]
    REWRITE --> FTS[PostgreSQL FTS]
    DENSE --> FUSE[RRF, deduplication, optional rerank]
    FTS --> FUSE
    FUSE --> GEN[Configured generation provider]
    GEN --> CITE[Citation and output validation]
    CITE --> CONV

    ADMIN_UPLOAD[Staff upload / document library] --> STORE[Private document storage]
    STORE --> ASSIGN[Explicit many-to-many document memberships]
    ASSIGN --> SPACE_RETRIEVAL[Published-space retrieval scope]
    PATIENT_UPLOAD[Patient KB request upload] --> PENDING[Pending isolated files]
    PENDING --> REVIEW[Review and validation]
    REVIEW -->|approved only| STORE
    STORE --> WORKER[Ingestion worker]
    WORKER --> PARSE[PyMuPDF4LLM / DOCX / text parsers]
    PARSE --> CHUNK[Structure-aware chunker]
    CHUNK --> EMBED[Configured embedding provider]
    EMBED --> PG[(PostgreSQL 16 + pgvector)]

    API --> PG
    API --> OTEL[OpenTelemetry, redacted logs, metrics]
    OTEL --> PROM[Prometheus / optional private Langfuse]
~~~

## System boundaries

| Boundary | Responsibility | Explicitly not delegated to a model or chain |
| --- | --- | --- |
| Next.js UI | Patient chat, human queue, knowledge-base administration, provider setup, and presentation of server data | Authentication decisions, source validation, provider calls, or ownership enforcement |
| FastAPI application | API validation, RBAC, safety gates, RAG orchestration, handoff transitions, audit events, and configuration policy | Trusting an LLM to authorize an action |
| PostgreSQL + pgvector | Authoritative users, conversations, messages, handoffs, documents, chunks, vectors, citations, provider profiles, runtime/index versions, and audit records | Cross-process inference or arbitrary remote tools |
| Ingestion worker | Durable queued parsing/chunking/embedding work and failure diagnostics | Silent replacement of a healthy active index |
| Provider adapters | Model discovery, validation, embeddings, generation, and compatible endpoint behavior | Privacy approval, fallback authorization, secret exposure, or audit ownership |
| Observability | Safe metrics, trace identifiers, redacted structured logs, optional OTLP export | Raw patient-content capture by default |

The frontend is never an authorization boundary. Every protected API request
uses a bearer token that FastAPI verifies and maps to an active database user.
The browser keeps the short-lived demo token in per-tab `sessionStorage`,
restores it only in that tab after a refresh, validates it through
`GET /auth/me`, and clears it on logout, expiry, or a `401`. The database user
status and role remain authoritative, so disabling a user or changing their
role takes effect on their next protected request.

The administrator LLM playground (`/admin/playground`) is a separate
conversation type. It uses the same token-aware memory manager as patient chat,
but deliberately skips patient RAG retrieval, clinical answer formatting, and
patient handoff orchestration. It remains admin-only, records provider/model
metadata for reproducibility, streams raw model output over SSE, and exposes a
request-context preview so an operator can inspect the exact bounded messages
and token budget before sending.

## Knowledge-base spaces and approval boundary

A conversation has one non-null `knowledge_base_id`. Starting a conversation
requires an authorized, published space; the server binds retrieval to that
exact ID. Conversation and message rows remain durable for audit and retention,
but every transcript-bearing or mutating patient route rechecks current space
access. A revoked member cannot recover historic answers or cited excerpts
through an old conversation ID; restoring the grant restores access. The
conversation list can retain safe metadata so the client can explain that
state. Selecting a different space always starts a new conversation rather
than mixing evidence or transcript context.

Staff members create a draft space, choose its per-space ingestion/retrieval
settings, upload sources into the shared ingested document library, and add
any ready source to zero, one, or many spaces. Membership is independent of
the source record: removing a source from one space never removes it from
another space or from the library. A space can be published only once every
document currently assigned to it is ready. A space may also be published with
zero memberships; in that state LLM-routed small-talk intents remain
available, while knowledge questions return insufficient evidence.
Patients may create a separate request in `draft`, attach files, and submit it
for review. Those files have `PENDING_REVIEW` status, no knowledge-base ID,
and no ingestion job or searchable chunks. The server enforces the request
state machine:

```text
draft -> submitted -> under_review
under_review -> changes_requested | rejected | approved
approved -> processing -> ready | processing_failed
processing_failed -> processing (staff retry of failed approved files only)
any request -> archived
```

Only an authorized human Admin/Moderator can approve by default; a Review
Agent can approve only when the explicit governance setting enables it.
Approval atomically creates a processing private space, grants the requester
membership, associates the pending files, and queues durable ingestion. The
worker publishes only after every document is ready, or archives the space and
records `processing_failed` when any job fails. Every request transition,
upload, preview, and review decision has an audit event. Rejected or archived
pending attachments are deleted by the worker after the configured retention
period (`CURA_PENDING_REVIEW_RETENTION_DAYS`, 30 days by default), while the
request and audit history remain.

Restricted and private spaces use explicit, server-enforced memberships in
addition to owner/public checks. Admins and moderators can list, grant, and
revoke those memberships; a user must exist before a grant is created. The
user-facing catalogue is filtered by that authorization rule rather than by a
frontend-only visibility flag.

## Request lifecycle

### Patient message

1. The conversation service persists the patient message and loads only a
   bounded patient-visible history plus the structured summary.
2. Deterministic rules classify urgent, self-harm, diagnosis, medication,
   human-request, injection, and unsupported-risk signals. An anti-abuse
   escalation gate then hands off only for immediate urgency, clear human
   requests, or other blocked safety categories — not for injection alone.
   Injection and muddy exploit/human blends are rejected without a queue slot.
   A true escalation can still end the AI path before any model call.
3. When AI ownership is allowed, a compact contextual rewrite drives dense
   retrieval and PostgreSQL lexical full-text retrieval. The two rank lists are
   fused with reciprocal rank fusion (RRF), then duplicates and repetitive
   sections are removed. A compatible reranking profile is optional; the RRF
   ordering remains valid if it is unavailable.
4. Retrieved chunks are delimitated as **untrusted evidence** and receive
   prompt-local source IDs such as S1. The provider returns structured output
   through application-owned adapters.
5. Backend code validates the output schema and citations. It rejects source
   IDs that were not supplied, requires support for factual answers, derives
   display provenance from stored chunks, and abstains on inadequate evidence
   or invalid output.
6. A final safety guard, message persistence, citation rows, evidence-strength
   calculation, audit metadata, and SSE response events complete the request.

The client consumes Server-Sent Events rather than treating a chat request as
a single HTTP payload. The server remains the authority for final message,
citation, and ownership state even if a client disconnects or a provider
stream is interrupted.

### Document ingestion

1. A staff upload applies size, extension, MIME/content, and whole-file
   SHA-256 checksum checks before private storage and a durable ingestion-job
   record. One active document row per checksum is enforced by both the
   service check and a race-safe database partial unique index, so duplicate
   uploads cannot create a second parse, embedding, or retrieval-index entry.
   Uploads enter the shared ingested document library and have no required
   space destination. A ready source is included in patient retrieval only
   for published spaces to which it has an explicit membership. A patient-
   request upload is stored in the same private storage but remains isolated
   with no ingestion job until an authorized approval.
2. The worker extracts text and provenance: PyMuPDF4LLM retains PDF Markdown
   and page information, while the other parsers retain the closest available
   structure.
3. Normalization removes repeated layout noise, an injection scanner records
   suspicious patterns, and the chunker preserves page/heading/section context.
4. An embedding provider writes vectors under a specific embedding-index
   version. Document status, parser details, page/chunk counts, and failures
   are available to the administrator.
5. A new embedding model, dimensions, normalization, prefix, or revision
   creates a separate index build. The old active index is retained until the
   new one is complete, validated, and atomically activated.

The `document_knowledge_base_assignments` table is authoritative for source
membership. A ready source may belong to zero, one, or many spaces; a source
with no memberships remains safely in the global library and is not included
in patient retrieval. The legacy scalar `documents.knowledge_base_id` is
retained only as a compatibility projection for older clients and rows.

## Retrieval and grounding

The first-stage retrieval strategy is intentionally hybrid:

~~~text
query
  -> pgvector semantic top candidates
  +> PostgreSQL tsvector / websearch_to_tsquery lexical candidates
  -> reciprocal rank fusion (k = 60)
  -> near-duplicate and source-diversity filtering
  -> optional reranker
  -> bounded evidence prompt (3–6 chunks when available)
~~~

Dense search helps semantic phrasing; lexical retrieval preserves exact
medication names, rare terms, identifiers, and numbers. Scores from the two
systems are not added directly because their distributions are not comparable.

Evidence strength is a server-calculated label—**Strong**, **Limited**, or
**Insufficient**—rather than an uncalibrated model percentage. It considers
candidate agreement, support diversity, citations, and answerability. See
[RAG design](rag-design.md) for the detailed contract.

## Human handoff and safety

Human ownership is a database-backed state machine:

~~~text
AI_ACTIVE
  -> ESCALATION_REQUESTED
  -> HUMAN_QUEUED
  -> HUMAN_ACTIVE
  -> RETURN_TO_AI_REQUESTED
  -> AI_ACTIVE

any state -> CLOSED
~~~

An agent claim is an optimistic, conditional database update. A claim cancels
active in-process AI streams, but the persisted state is the final guard:
while HUMAN_ACTIVE, AI generation cannot create a patient-visible reply.
Every transition records actor, reason, request/trace IDs, version, and
timestamp. Emergency-oriented guidance is sent immediately for relevant
signals; it does not wait for a queue.

The safety design is layered: deterministic rules, optional narrow
classification, retrieval sufficiency, generation policy, structured-output
validation, and final output checks. When signals disagree, the application
chooses the safer result. See [handoff design](handoff.md) and
[security design](security.md).

## Provider and configuration lifecycle

Provider connection, model profile, and runtime configuration are separate
objects:

~~~text
connection (credential + policy + endpoint)
  -> discovered / validated model
  -> role-specific model profile
  -> immutable active runtime configuration
~~~

Generation, embeddings, and optional reranking are independently chosen.
Provider catalog descriptors support local, cloud, and OpenAI-compatible
families; endpoint validation blocks unsafe custom destinations. Credentials
are encrypted at rest, only masked hints are returned, and the browser never
calls a provider directly.

Sensitive-data policies are enforced before use. New connections start
conservatively; free/trial connections are demo-only; patient-facing requests
need explicit approval. Local-to-cloud fallback is disabled by default and
requires a deliberate privacy acknowledgement. More detail is in
[provider design](provider-design.md).

The default local embedding option is Alibaba GTE Qwen2 1.5B, with a
configurable 8,192-token operational input limit. It can run through the
optional native Hugging Face adapter or a dedicated Infinity service. Both
options feed the same versioned embedding-index migration path; a cloud
embedding profile is an alternative, not an automatic fallback.

## Deployment and observability

`CURA_LOCAL_RUNTIME_ALLOWLIST` is the application-level deployment boundary
for Ollama, native Hugging Face, Infinity, and vLLM. Compose reads the matching
`COMPOSE_PROFILES` value from `.env` and starts only the enabled containerized
runtimes alongside the core backend, frontend, PostgreSQL, private document
volume, and ingestion worker. Fixed vLLM role services load their configured
models during deployment; Ollama starts as a daemon and loads at request time,
with its model released after the configured keep-alive. Native Hugging Face
loads lazily inside the application image with the `local-ml` extra. Infinity
requires a model at process startup and is therefore an explicit alternative
profile rather than a companion to vLLM. The Admin UI cannot start containers;
it only configures allowlisted services that are already running. `make deploy`
reconciles disabled profiles before starting the stack, explicitly removing
stale model containers that Compose would otherwise leave behind.
The separate observability overlay adds an internal OTLP collector and
loopback-bound Prometheus without widening the core network surface.

Instrumentation uses request/trace correlation, OpenTelemetry request/database
spans, Prometheus counters/histograms, and structured JSON logs. Content is
redacted by default: no credentials, raw patient messages, full prompts,
complete responses, or source passages belong in ordinary telemetry. A private
Langfuse deployment can receive approved, redacted OTLP data but is not a
default dependency of the core Compose stack. See
[observability](observability.md).

## Deliberate limits

- This is a challenge implementation for general information, not a diagnosis,
  prescription, emergency-response, EHR, appointment, or public-web-search
  system.
- The Compose rate limiter and worker topology are intentionally simple. A
  multi-replica production deployment needs shared rate limiting/job control,
  managed secrets, OIDC/MFA, malware scanning, backups/restore drills, and
  network/operational hardening.
- No document, provider, or prompt safeguard establishes HIPAA, GDPR, or any
  other formal regulatory compliance certification.

## Supporting documents

- [API guide](api.md)
- [RAG design](rag-design.md)
- [Human handoff](handoff.md)
- [Conversation memory](conversation-memory.md)
- [Provider design](provider-design.md)
- [Security and privacy design](security.md)
- [Observability](observability.md)
- [Deployment](DEPLOYMENT.md)
- [Demonstration guide](DEMO_GUIDE.md)
- [Technical overview](TECHNICAL_OVERVIEW.md)
- [Role workflow catalogue](user-workflows.md)
- [Workflow audit and navigation map](workflow-audit.md)
- [Test report](TEST_REPORT.md)
- [Evaluation](evaluation.md)
