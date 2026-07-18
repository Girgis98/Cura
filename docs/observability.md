# Observability

The core Compose file intentionally starts only Cura. The opt-in overlay adds
an OpenTelemetry (OTLP) collector and Prometheus without publishing the
collector's ingestion ports to the host.

## Start the local stack

```bash
docker compose \
  -f compose.yaml \
  -f infra/docker-compose.observability.yml \
  --profile observability up --build
```

The backend and ingestion worker send OTLP/HTTP traces to `otel-collector:4318`
over the internal Compose network. Prometheus scrapes the backend's `/metrics` endpoint and the
collector's own metrics endpoint every 15 seconds. Its UI is local-only at
`http://127.0.0.1:9090`; Cura metrics remain available at
`http://127.0.0.1:8000/metrics`.

Validate the merged deployment before starting it:

```bash
docker compose \
  -f compose.yaml \
  -f infra/docker-compose.observability.yml \
  --profile observability config -q
```

The collector's default `debug` exporter is a local development sink at basic
verbosity, not a trace database. It confirms that safe spans arrive while
keeping the default deployment simple. Do not use it as a production trace
destination.

## Metrics and tracing boundaries

Prometheus metrics use bounded, low-cardinality labels. They contain aggregate
request, retrieval, provider, safety, handoff, ingestion, and local-inference
signals rather than patient content.

Structured application logs include a request ID and trace ID, but redact
secrets, credentials, patient messages, prompts, responses, source excerpts,
document titles, metadata, and other common content fields. FastAPI tracing is
configured without request/response header or body capture. The collector also
uses a fail-closed span-attribute allowlist. Application spans must follow the
same rule: use IDs, hashes, counts, model/provider names, latency, and
normalized error categories rather than content.

The metrics endpoint is deliberately unauthenticated for in-network scraping.
The Compose overlay binds Prometheus to loopback and does not publish OTLP
ports. In a shared or production environment, enforce network policy and
authenticated TLS ingress before exposing either Prometheus or a trace UI.
Neither this configuration nor Langfuse use establishes regulatory compliance.

## Optional self-hosted Langfuse

Langfuse is intentionally not bundled into this small overlay. A complete
self-hosted Langfuse deployment requires its own web/worker and stateful data
plane (PostgreSQL, ClickHouse, cache, and object storage); use the maintained
Langfuse v3 deployment Compose file and provide independent persistent storage
and backups. Keep its UI private and set `TELEMETRY_ENABLED=false` if the
deployment policy disallows Langfuse's optional aggregate deployment telemetry.

Once a private Langfuse v3 instance is available, replace the local collector
sink with an OTLP/HTTP exporter in a deployment-specific (uncommitted) collector
configuration. The Langfuse OTLP endpoint is
`https://<langfuse-host>/api/public/otel`; it accepts HTTP OTLP and Basic
authentication using a Langfuse public/secret key pair.

```yaml
exporters:
  otlphttp/langfuse:
    endpoint: ${env:LANGFUSE_OTLP_ENDPOINT}
    headers:
      Authorization: ${env:LANGFUSE_OTLP_AUTHORIZATION}
      x-langfuse-ingestion-version: "4"

service:
  pipelines:
    traces:
      exporters: [otlphttp/langfuse]
```

Set `LANGFUSE_OTLP_ENDPOINT` and `LANGFUSE_OTLP_AUTHORIZATION` through the
deployment secret manager, never in Git, Compose files, logs, prompts, or
frontend code. `LANGFUSE_OTLP_AUTHORIZATION` is a `Basic <base64(public:secret)>`
value. Keep raw prompt/response capture disabled unless an explicit, approved
data-handling policy permits it. Langfuse's OTLP endpoint is available in
self-hosted Langfuse v3.22.0 and later; see the [Langfuse OTEL
integration](https://langfuse.com/integrations/native/opentelemetry) and
[self-hosted deployment guide](https://langfuse.com/self-hosting/deployment/docker-compose).

For a managed endpoint, the same collector pattern works only after the privacy
policy explicitly approves sending retrieved healthcare context outside the
private environment. There is no automatic local-to-cloud telemetry fallback.

### Application integration

The backend also has a disabled-by-default direct Langfuse integration for
private deployments. It starts only when all of the following are present:

```text
CURA_LANGFUSE_ENABLED=true
CURA_LANGFUSE_HOST=https://langfuse.private.example
CURA_LANGFUSE_PUBLIC_KEY=<secret-manager reference>
CURA_LANGFUSE_SECRET_KEY=<secret-manager reference>
```

An explicit host is required so enabling tracing cannot silently select the
managed Langfuse endpoint. The keys are `SecretStr` settings and are never
logged or returned through the API. The host must be an absolute HTTP(S) URL
without embedded credentials. Keep a Langfuse deployment inside the approved
telemetry boundary; this setting does not authorize healthcare content to leave
the private environment.

Application code records workflow stages with the narrow helper below rather
than arbitrary OpenTelemetry attributes:

```python
from app.observability import application_stage_span

with application_stage_span(
    "retrieval.dense",
    attributes={
        "cura.provider": provider_name,
        "cura.retrieval_index_version": index_version,
        "cura.candidate_count": candidate_count,
    },
) as span:
    # Perform the stage. `span.set_outcome(...)` and `span.set_attributes(...)`
    # accept only the reviewed operational allowlist.
    span.set_outcome("success")
```

Allowed fields are bounded provider/model identifiers, configuration/index and
prompt versions, counts, booleans, and normalized safety/handoff/error enums.
Unknown keys and free-form values are dropped. On an exception the helper adds
only the exception class name and an error status; it never records the
exception message or stack event.

When enabled, Langfuse exports only these `cura.application` stage spans. Its
SDK-level masking redacts direct SDK payloads as a second safeguard, and a
pre-export filter removes every attribute not on Cura's allowlist. LangChain's
generic callback is intentionally not enabled by default because it can capture
prompt and response content. If an approved deployment later needs callback
telemetry, it must add an independently reviewed redaction policy first.
