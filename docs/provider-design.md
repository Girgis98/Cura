# Provider design

Generation, embeddings, reranking, safety classification, query rewriting, and conversation summaries are distinct application roles. LangChain/provider SDKs sit behind application-owned interfaces, so provider behavior cannot decide authorization, privacy, handoff, auditing, or fallback.

## Supported connection families

The catalog has first-class adapters for OpenAI-compatible APIs, Ollama, and Gemini, with descriptors for OpenAI, Azure OpenAI, Anthropic, OpenRouter, Groq, vLLM, Mistral, Cerebras, GitHub Models, Cloudflare Workers AI, Hugging Face Inference, NVIDIA NIM, and other gateway-compatible services. The administrator sees only form fields/capabilities supported by the selected descriptor; unknown capabilities remain unknown rather than inferred from a model name.

For local models, the catalog also offers a native Hugging Face Transformers
adapter and Infinity. Hugging Face can be validated for local causal LLM
generation, embeddings, or optional cross-encoder reranking; Infinity remains
an embeddings-only runtime.
Both local embedding paths default to `Alibaba-NLP/gte-Qwen2-1.5B-instruct`, with an
8,192-token operating limit that administrators can configure within the
model's supported window. Native mode is an optional `local-ml` image extra
and loads lazily; Infinity is an internal Compose service at
`http://infinity:7997`. Infinity v2 uses its native root-level `GET /models`
and `POST /embeddings` endpoints (its bodies are OpenAI embedding-schema
aligned, but it is not a `/v1` gateway). Previously saved `/v1` Infinity URLs
are normalized to the root for backward compatibility. Neither service is
published to the host by default. A deployment operator lists permitted local
methods through `CURA_LOCAL_RUNTIME_ALLOWLIST` and matching Compose profiles
through `COMPOSE_PROFILES`; the catalog and provider adapters reject disabled
local methods. Ollama starts with the quantized GGUF reference
`hf.co/unsloth/Qwen3.5-0.8B-GGUF:Q4_K_M`, keeps the daemon available without
retaining a model by default, and can receive an administrator-requested
replacement through its already-running internal API. Ollama model IDs may be
native tags or `hf.co/<owner>/<repo>:<quantization>` references.
Native Hugging Face loads lazily on first use. Infinity requires a model when
its optional profile starts, while vLLM loads its fixed role models at startup;
their model identifiers therefore remain `.env` deployment settings. A cloud
embedding connection is configured through the same separate embedding role
and never becomes an unannounced fallback.

Provider discovery and validation normalize failures to stable codes such as `INVALID_CREDENTIALS`, `MODEL_NOT_FOUND`, `RATE_LIMITED`, `PROVIDER_TIMEOUT`, `PROVIDER_UNAVAILABLE`, `PRIVACY_POLICY_BLOCKED`, and `EMBEDDING_DIMENSION_MISMATCH`.

## Privacy policy

Every connection has an access tier and sensitive-data policy:

| Access tier | Default sensitive-data policy |
| --- | --- |
| Local, paid, unknown | `UNREVIEWED` |
| Permanent free, free tier, trial credit | `DEMO_ONLY` |

Patient-facing traffic is allowed only for explicitly `APPROVED` connections. `DEIDENTIFIED_ONLY` is reserved for de-identified evaluation; `DEMO_ONLY` is limited to synthetic demos; `BLOCKED` and `UNREVIEWED` are denied. A local-to-cloud fallback is denied by default even when the cloud connection is otherwise approved. An administrator must explicitly acknowledge that retrieved healthcare context may leave the private environment before enabling it.

Credentials are sent only to the backend, encrypted at rest with the configured application key, and presented back as a masked hint. They are excluded from logs, traces, prompts, audit metadata, and API responses.

## Configuration lifecycle

The provider setup flow is: choose deployment mode and provider; test credentials; discover and validate models; assign separate model profiles; run a smoke test; review privacy; then activate an immutable runtime configuration. New requests use the active version, while an in-flight request retains the version it began with. A prior valid version can be selected for rollback.

### Administrator screen use cases

`/admin/setup/providers` is an operational release workspace, not a generic
provider form. The screen maps the administrator's decisions to five visible
steps, with index migration and rollback kept under advanced disclosures:

| Screen area | Administrator decision | Safe end state |
| --- | --- | --- |
| Operating model | Choose **Private local**, **Approved cloud**, or **Controlled hybrid**. | Data-residency intent is explicit; selecting a card does not start containers or silently enable fallback. |
| Connection | Choose an allowed provider, enter credentials/settings, test, and save. | A backend-owned connection exists with encrypted credentials and a masked presentation. |
| Models | Discover provider models and validate the capabilities needed by each role. | Models are usable only after an explicit invocation check. |
| Model roles | Assign separate generation, embeddings, reranking, and safety-classifier profiles; enable or disable the optional reranker without deleting its saved profile. | Runtime responsibilities are independently configurable; the embeddings choice is tied to an index version, while disabled reranking falls back to dense/lexical fusion. |
| Runtime | Review privacy acknowledgements, validate, and activate an immutable version. | Only a validated configuration can serve new patient requests; the active version is auditable and rollbackable. |
| Index migration | Rebuild and inspect a candidate embedding index before activation. | Existing retrieval continues using the active index until the candidate passes integrity/readiness checks. |

The release checklist at the top of the screen links directly to each step
and reports the live readiness state (valid connection, validated models,
required roles, active runtime, and latest embedding index). When an active
configuration exists, the page automatically selects the connection used by
its generation, embeddings, or reranking profile; otherwise it selects the
first visible connection. The selection is intentionally quiet while saved
models load, then the model panel shows the selected service and a single
explicit discovery action. This gives an
administrator a recovery path after a failed test or a browser refresh rather
than requiring them to remember which panel to revisit. The role explainer is
intentionally available in the same screen so a non-ML administrator can
understand why generation and embeddings must not be treated as one setting.

Deleting a saved connection follows the same history boundary. If no model
profile references it, the connection and discovered models are physically
deleted. If runtime history references a profile, the connection is retired
(`disabled`) and its profiles are disabled instead; immutable runtime versions
and audit events remain intact, while the normal provider inventory excludes
the retired connection. The API returns `409` when the connection still
provides the active generation or embeddings role, so an administrator must
activate a replacement first. This prevents a successful-looking delete from
breaking patient traffic or reappearing after a refresh.

The model panel then uses three explicit role lanes: generation, embeddings,
and optional reranking. A lane only offers models that were discovered on the
selected connection and passed the capability probe. This is important for
local services: Ollama and vLLM connections may be saved without a token when
they are internal Compose services, while vLLM chat, embedding, and reranker
endpoints can be represented by separate connections. Infinity exposes the
configured GTE embedding model as an embeddings-only lane. Native Hugging Face
can load a catalog-selected Transformers model for generation, a Sentence
Transformers-compatible model for embeddings, or a cross-encoder for optional
reranking. A different saved connection can be selected before creating the
next role profile.

Model discovery is an explicit backend operation. Ollama lists installed
models (the administrator can pull one from the same screen); Infinity lists
its native `/models` response; vLLM and other OpenAI-compatible providers use
their `/models` endpoint. Validation probes chat, embeddings, or reranking as
appropriate, and an unvalidated model cannot be assigned to an active runtime
profile. The **Test** action is intentionally transient: it proves the
connection and displays candidate models, but the administrator must save the
connection before a model can be validated or assigned.

The model panel provides two read-only search modes. **Public catalogs** search
the selected framework before a model is loaded: Hugging Face Hub supplies
candidate IDs for Hugging Face Transformers, vLLM, and Infinity, while the
official Ollama library supplies Ollama candidates. **Loaded runtimes** probe
the deployment allowlist (Ollama, Infinity, native Hugging Face, and the
role-specific vLLM service) for models already exposed by those processes.
Selecting a public candidate only pre-fills the connection form; the
administrator still saves it, loads it in the chosen runtime when required,
and runs durable discovery and validation before assigning the profile. The
application never receives Docker-socket access and does not silently restart
vLLM or Infinity containers from a browser. For Ollama, selecting a catalog
candidate also pre-fills the explicit pull field; the administrator confirms
the pull through the Ollama API, then discovers and validates the installed
model.

## Embedding migrations

Changing an embedding provider, model, dimensions, normalization, or prefix is a data migration—not a generation setting. Cura creates a new inactive embedding-index version, re-embeds active chunks, verifies vector dimensions and completeness, evaluates readiness, and atomically activates the new index. Older indexes are retained for rollback before later retirement. Incompatible embedding vectors are never mixed in one active retrieval index.

The worker also runs an idempotent completion reconciliation after processing a
job. If a restart occurs after all chunk embeddings were written but before the
index status transition, the next worker pass marks the matching `BUILDING`
index ready rather than leaving the administrator with a permanently stale
status. The active index remains unchanged until the administrator explicitly
activates the ready candidate.

### Compact local-model evidence budgets

Generation profiles may set `max_evidence_sources` (bounded to 3–6). The
default is 6, and the runtime clamps older or invalid values below 3 to 3 when
three usable chunks are available. A compact budget keeps prompt size and
model confusion bounded while retaining enough context for threshold and
safety sections. If retrieval yields fewer than three usable chunks, the
runtime passes through only those real chunks rather than inventing evidence.
The optional cross-encoder's order is used when available, with the
hybrid-fusion leader retained as a diversity guard. This is a prompt-budget
control, not a trust decision: citation IDs are still assigned and validated
server-side.

Small local models can return valid JSON with an empty citation array or emit a
cited `Answer:` paragraph with commentary. The parser accepts only those
bounded, cited forms and maps the single-source case to its server-owned ID;
uncited prose, invented IDs, and explicit insufficient-evidence text still
fail closed and use the controlled regeneration/abstention path.

## Custom endpoints

Administrator-supplied endpoints are validated before outbound use: HTTPS/port policy, DNS resolution, metadata/link-local/private-address blocking, redirect controls, bounded response sizes, and a narrow custom-header allowlist. The browser never directly contacts the configured provider.
