# Provider design

Generation, embeddings, reranking, safety classification, query rewriting, and conversation summaries are distinct application roles. LangChain/provider SDKs sit behind application-owned interfaces, so provider behavior cannot decide authorization, privacy, handoff, auditing, or fallback.

## Supported connection families

The catalog has first-class adapters for OpenAI-compatible APIs, Ollama, and Gemini, with descriptors for OpenAI, Azure OpenAI, Anthropic, OpenRouter, Groq, vLLM, Mistral, Cerebras, GitHub Models, Cloudflare Workers AI, Hugging Face Inference, NVIDIA NIM, and other gateway-compatible services. The administrator sees only form fields/capabilities supported by the selected descriptor; unknown capabilities remain unknown rather than inferred from a model name.

For local embeddings, the catalog also offers a native Hugging Face adapter
and Infinity. Both default to `Alibaba-NLP/gte-Qwen2-1.5B-instruct`, with an
8,192-token operating limit that administrators can configure within the
model's supported window. Native mode is an optional `local-ml` image extra
and loads lazily; Infinity is an internal Compose service at
`http://infinity:7997`. Infinity v2 uses its native root-level `GET /models`
and `POST /embeddings` endpoints (its bodies are OpenAI embedding-schema
aligned, but it is not a `/v1` gateway). Previously saved `/v1` Infinity URLs
are normalized to the root for backward compatibility. Neither service is
published to the host by default. A deployment operator lists permitted local methods through
`CURA_LOCAL_RUNTIME_ALLOWLIST` and matching Compose profiles through
`COMPOSE_PROFILES`; the catalog and provider adapters reject disabled local
methods. Ollama can receive an administrator-requested model pull through its
already-running internal API. Infinity and vLLM load their model at container
startup, so their model identifiers remain `.env` deployment settings. A cloud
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

## Embedding migrations

Changing an embedding provider, model, dimensions, normalization, or prefix is a data migration—not a generation setting. Cura creates a new inactive embedding-index version, re-embeds active chunks, verifies vector dimensions and completeness, evaluates readiness, and atomically activates the new index. Older indexes are retained for rollback before later retirement. Incompatible embedding vectors are never mixed in one active retrieval index.

## Custom endpoints

Administrator-supplied endpoints are validated before outbound use: HTTPS/port policy, DNS resolution, metadata/link-local/private-address blocking, redirect controls, bounded response sizes, and a narrow custom-header allowlist. The browser never directly contacts the configured provider.
