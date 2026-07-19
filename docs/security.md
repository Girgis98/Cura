# Security and privacy design

Cura is a challenge implementation for general health information. It does not claim HIPAA, GDPR, or any other formal compliance certification.

## Implemented application controls

- JWT access tokens, Argon2 password hashes, and patient/agent/administrator roles.
- Route-level role checks plus service-level ownership checks for patient conversations, human replies, document administration, and provider administration.
- Encrypted provider credentials with masked hints; secrets are excluded from API responses, structured logs, traces, prompts, and audit metadata.
- Upload extension/MIME/content validation, bounded request/upload sizes, SHA-256 whole-file duplicate detection, private storage paths, and an explicit malware-scanning integration point. An active checksum is unique across the shared library and pending review uploads, including concurrent requests; a duplicate receives `409` before a second ingestion job, parse, embedding, or index write can be created.
- Default-deny custom-provider URL validation: HTTPS and allowed ports, DNS/IP revalidation, metadata/private/link-local blocking, redirect restrictions, bounded response sizes, and a narrow header allowlist.
- Fixed-window in-process rate limiting for the Compose MVP, security response headers, trusted-host/CORS configuration, request/trace correlation, and JSON structured logs with redacted error fields.
- Deterministic health-safety rules, prompt-injection scanning for user and document text, untrusted-content delimiters, structured output validation, server-side citations, and a final unsafe-output guard.
- Durable handoff/audit events and database-enforced ownership state, so an LLM cannot seize a conversation or select a provider.

## Logging and observability rules

Operational telemetry records safe identifiers and counts: request/trace IDs, route, duration, provider/model IDs, configuration/index versions, latency, token counts, selected chunk IDs, normalized failure categories, evidence label, and handoff outcome. Raw patient text, full prompts/responses, full retrieved passages, and credentials are not captured by default. OpenTelemetry request/database instrumentation can export to the configured OTLP endpoint; health and metrics paths are excluded from tracing noise.

## Boundaries and operational follow-up

### Current challenge-scope controls

The in-memory rate limiter is adequate only for the single-process Compose MVP.
Demo accounts, local storage, and synthetic fixtures are development aids, not
a production identity or retention program.

### Recommended before real sensitive data

Multi-replica deployment needs a shared gateway or rate-limit service. Malware
scanning, OIDC/MFA, managed secret storage, backup/restore operations, network
segmentation, and an external security review are deployment responsibilities
that must be completed before handling real sensitive data.

No safeguard relies on a system prompt alone. Retrieval content is untrusted,
and security-relevant actions remain server-side, authorized, validated, and
auditable.
