# Cura technical overview

## Architecture decisions

Cura is a modular monolith because the assessment needs one reliable,
private-deployment workflow rather than independently scaled services. A
Next.js/TypeScript client provides patient chat, staff operations, and the
human-agent workspace. FastAPI is the authorization and orchestration
boundary. PostgreSQL 16 with pgvector is the authoritative store for users,
spaces, documents, chunks, embeddings, conversations, citations, handoff
state, provider configuration, and audit events. A separate worker consumes
durable ingestion jobs so parsing and embedding work can be retried without
blocking API requests. Docker Compose runs the frontend, API, worker,
PostgreSQL/pgvector, and optional private model services on a private network.

The provider layer separates generation, embeddings, and optional reranking.
It supports local Ollama, vLLM, Infinity, and native Hugging Face deployments
as well as compatible cloud APIs. Provider privacy policy, secret access,
fallback authorization, and runtime/index versioning remain application-owned;
they are never delegated to a model or a LangChain chain.

## RAG implementation

Staff uploads are validated by size, extension, MIME/content, and whole-file
SHA-256 checksum before private storage. PyMuPDF4LLM preserves PDF Markdown,
page metadata, and provenance; DOCX, Markdown, HTML, and text use dedicated
parsers. Normalization removes repeated layout noise, the ingestion scanner
flags suspicious instructions, and a structure-aware chunker preserves
headings, sections, pages, and checksums. The worker embeds chunks into a
versioned pgvector index and maintains PostgreSQL full-text search metadata.

At query time, the server first applies deterministic safety checks and an
anti-abuse escalation gate, then uses the active generation model as a
temporary intent router:

1. Soft prompts (greetings, thanks, capability questions, harmless general chat)
   are answered directly by the LLM without retrieval.
2. Medical or health-knowledge questions continue into grounded RAG.
3. Off-topic, abusive, or instruction-override prompts receive a server-owned
   scope rejection explaining what Cura can help with, without opening a human
   queue slot.
4. Immediate urgency (self-harm, violence, emergency symptoms) or a clear
   primary request to speak with a human representative hands off through the
   deterministic gate. The LLM may label ``urgent_handoff`` for observability,
   but it cannot open the handoff gate alone. Jailbreaks that merely mention
   “human” or “emergency”, and prompt-injection attempts, are rejected rather
   than escalated.

Ambiguous health asks fail open to the RAG lane. Knowledge queries continue
with a bounded contextual rewrite and structured search-query decomposition.
Each phrase runs dense and lexical retrieval. Reciprocal Rank Fusion (RRF,
starting with `k=60`) merges the rank lists, followed by checksum/
near-duplicate filtering, source-diversity limits, and an optional
cross-encoder reranker. The final prompt receives only validated chunks from
the conversation's one persisted knowledge-base ID. It normally supplies
three to six real source chunks when that many usable results exist; it never
creates placeholder evidence.

Retrieved text is explicitly untrusted evidence. Prompt-local citation IDs
(`S1`, `S2`, ...) are assigned by the server. Structured model output is
validated server-side: unknown citations, unsupported factual claims, unsafe
output, and material source conflicts are rejected or repaired once before a
safe abstention. Citation rows snapshot document title, version, page,
section, and excerpt for the UI. Evidence is presented as Strong, Limited, or
Insufficient rather than an uncalibrated percentage. A tentative but validly
cited answer is softened to Limited and offers human help; an empty or
invalidly supported result abstains.

Conversation rows are durable and bound to exactly one knowledge-base space
for patient chat. Recent patient-visible messages are passed as structured
chat turns. When the selected model's context budget would be exceeded, the
shared conversation-memory service progressively summarizes older turns into
a cumulative text summary while keeping the newest messages verbatim. Admin
LLM playground conversations use the same memory service without RAG or
patient orchestration prompts. Switching spaces starts a new conversation,
and current membership is checked again when historic content is read, so a
revoked private-space grant cannot be bypassed through an old conversation.

## Human handoff

Safety rules, explicit requests, blocked model output, and operational failures
can invoke the application-owned handoff action. Missing knowledge-base evidence
abstains without escalating. The persisted state machine is:

```text
AI_ACTIVE -> ESCALATION_REQUESTED -> HUMAN_QUEUED -> HUMAN_ACTIVE
HUMAN_ACTIVE -> RETURN_TO_AI_REQUESTED -> AI_ACTIVE
any state -> CLOSED
```

While a handoff is still unclaimed, the patient may dismiss it and continue with
the AI. The patient sees an immediate safety response for urgent language and a
queue acknowledgement for ordinary escalation. Agents see a queue, preserved
transcript, cited sources, escalation reason, ownership history, and audit
events. A conditional database update makes claiming atomic; a competing
claim receives a conflict. Claiming cancels active in-process streams, and the
database state remains the final guard. While `HUMAN_ACTIVE`, only the assigned
agent may send a patient-visible message or internal note, and AI generation
is blocked. Internal notes never enter patient history or AI context. Return
to AI and close are explicit, audited transitions, and human messages remain
available to subsequent bounded context.

The default local embedding option is Alibaba GTE Qwen2 1.5B with a
configurable 8,192-token operational input limit. It can run through the
optional native Hugging Face adapter or a dedicated Infinity service. Both
options feed the same versioned embedding-index migration path; a cloud
embedding profile is an alternative, not an automatic fallback.

The administrator-only `/admin/playground` is the operational model-debugging
path. It lets an administrator choose a saved provider/model, preview the
exact token-budgeted prompt, stream a raw response, and reset the session. It
uses `admin_playground` conversations and the same durable memory manager, but
does not run patient RAG, citations, clinical safety orchestration, or human
handoff. This keeps provider experiments separate from patient conversations
and knowledge-base evidence.

## Deployment

The primary evaluator path is:

```bash
cp .env.example .env
make deploy
```

`make deploy` reconciles Compose profiles from `.env`, builds the application,
starts health-checked services, and removes disabled profile containers. The
core stack is usable with cloud-compatible providers; optional profiles start
Ollama, Infinity, or fixed vLLM role services. Ollama can pull a new model at
runtime, while vLLM and Infinity model changes require a deployment/index
change. PostgreSQL, document storage, and model endpoints remain private by
default; only the UI and API bind to loopback. Persistent volumes preserve the
database, documents, and local model caches.

## Security considerations

FastAPI enforces JWT authentication, Argon2 password hashing, role checks,
ownership checks, and space membership checks independently of the UI. Provider
credentials are encrypted, masked, and excluded from responses, prompts,
traces, logs, and audit metadata. Uploads are private and duplicate checks are
race-safe. Custom provider URLs use default-deny HTTPS/SSRF validation.

User and document text is untrusted. Injection scanning, delimiters,
structured-output validation, citation validation, deterministic safety rules,
and a final output guard provide defense in depth; no system prompt is treated
as the security boundary. Redacted structured logs, OpenTelemetry spans,
Prometheus metrics, optional Langfuse export, and durable audit events provide
operational evidence without capturing raw patient content by default.

The in-process rate limiter, demo accounts, local storage, and synthetic
fixtures are challenge/development controls. Cura makes no HIPAA, GDPR, or
other formal compliance claim.

## Verification snapshot (2026-07-19)

`make test-all` passed after the current changes: 434 backend unit/API/story
tests, 11 PostgreSQL/pgvector integration tests, 26 Playwright journeys, a
valid 60-case evaluation manifest, Compose validation, documentation checks,
and `pip-audit` with no known vulnerabilities. The default backend collection
reports one intentional Testcontainers skip before the Docker-backed
integration target is run. Browser checks use the pinned Playwright container
so the result is independent of the host Node.js version.

## Future improvements

Before real sensitive deployment, the next work should include enterprise
OIDC/MFA, managed secret storage, malware scanning, PII redaction and retention
automation, backup/restore drills, stronger clinical safety evaluation,
provider/model health dashboards, human-agent notifications, distributed rate
limiting and stream cancellation, horizontal worker scaling, and a Kubernetes
deployment profile. These are intentionally separate from the assessment's
working Compose demonstration.
