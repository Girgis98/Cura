# API guide

The development server exposes live OpenAPI at `/openapi.json` and interactive documentation at `/docs`. Those generated documents are authoritative for request/response schemas; this guide describes the stable route groups and expected transport behavior.

Document responses include `knowledge_base_ids`, the complete list of space
memberships. The older singular `knowledge_base_id` field is retained as a
compatibility projection only. Uploading creates a reusable library source;
`assign` and `unassign` add or remove one space membership without moving,
duplicating, or deleting the source.

The complete uploaded-byte SHA-256 checksum is unique across active library
and pending-review documents. Re-uploading an existing source returns `409`
before storage, parsing, ingestion-job creation, embedding, or indexing; use
the existing document ID and assign it to the desired space instead.

All API routes below are rooted at `/api/v1` and require a bearer token unless noted otherwise. The API returns a safe `X-Request-ID` and `X-Trace-ID` correlation pair on normal responses.

## Route groups

| Group | Principal | Selected routes |
| --- | --- | --- |
| Authentication | anonymous | `POST /auth/login`, `GET /auth/me` |
| Assistant readiness | authenticated | `GET /assistant/status` (patient-safe ready/privacy flags for chat UI) |
| Patient conversations | patient | `GET/POST /conversations` (POST requires `knowledge_base_id`), `GET /conversations/{id}`, `GET /conversations/{id}/messages`, `POST /conversations/{id}/messages`, `POST /conversations/{id}/stop` |
| Handoff | patient/agent/admin | `POST /conversations/{id}/handoff/request`, `POST /conversations/{id}/handoff/continue-with-ai`, `GET /agent/queue`, `GET /agent/active`, and scoped agent claim/reply/note/return/close routes |
| Staff spaces | admin/moderator | `GET/POST/PATCH /knowledge-bases`, publish/archive routes, memberships, `POST /documents` (shared ingested document library), `POST /documents/{id}/assign`, `POST /documents/{id}/unassign`, document management, and `POST /retrieval/test` |
| Patient KB requests | patient | `GET /knowledge-bases`, `GET /knowledge-base-requests/mine`, request detail/create/patch, attach or delete pending files, and submit |
| Request review | admin/moderator/review agent | review queue/detail, bounded parsed pending-file preview, validate/start-review, request-changes/reject; `GET /knowledge-base-requests/review-capabilities` exposes approval/retry policy, `POST /knowledge-base-requests/{id}/retry-processing` is staff-only, while the server still enforces every policy |
| Provider setup | administrator | catalog, connection test/discovery/CRUD, model profiles (including optional reranker enable/disable), embedding-index rebuild/activation, runtime configuration validation/activation/history/rollback |
| LLM playground | administrator | `POST /admin/playground/conversations`, `GET /admin/playground/conversations/active`, conversation settings/read/reset, message SSE, and request-context preview for raw model testing with shared conversation memory |
| User administration | administrator | `GET/POST /users`, confirmation-gated `PATCH /users/{id}` for name/password/role/status edits, and `DELETE /users/{id}` to remove access; email is immutable, and removal retains the account for audit/history |
| Audit history | administrator | `GET /audit-events` with safe resource-type/resource-ID filters; persisted metadata is redacted before return |
| Operations | anonymous | `GET /health/live`, `GET /health/ready`, `GET /metrics` |

### Administrator LLM playground

All playground routes are under `/admin/playground` and require the `admin`
role. `GET /conversations/active` creates or resumes the current administrator
session; `POST /conversations` creates one with optional system prompt/provider
and model overrides. `PATCH /conversations/{id}` saves those settings,
`GET /conversations/{id}` and `GET /conversations/{id}/messages` reload the
durable state, `POST /conversations/{id}/preview` returns the exact
token-budgeted request context without persisting a turn, and
`POST /conversations/{id}/reset` starts a fresh playground conversation.

`POST /conversations/{id}/messages` is an SSE stream with
`request.context`, `message.started`, `token.delta`, `message.completed`, and
`error` events. Playground messages are raw model tests: they do not perform
patient RAG retrieval or emit patient citations, but they use the shared
token-aware memory manager and preserve provider/model metadata for repeatable
diagnostics. Internal provider failures are returned as normalized error codes;
credentials and raw provider payloads are not exposed.

## Streamed chat

`POST /conversations/{id}/messages` returns Server-Sent Events. Client code should parse the event type and JSON `data`, rather than treating the body as a single response. Typical events are:

```text
message.started
safety.completed
retrieval.started
retrieval.completed
intent.completed
token.delta
citation
message.completed
handoff.requested
handoff.continued_with_ai
error
```

The client may call the stop endpoint with the streaming assistant message ID. A handoff/claim also cancels active in-process streams, but the persistent conversation state is the final ownership check.

The `retrieval.completed` SSE event includes `candidate_count` (the ranked
post-retrieval set), `context_source_count` (the source chunks actually placed
in the LLM prompt), and the enforced context bounds (`context_source_minimum`
and `context_source_maximum`). The normal prompt bounds are 3–6 when enough
usable evidence exists; fewer real results are passed through unchanged.

## Minimal evaluator API flow

The following uses the seeded development patient account and illustrates the
real HTTP contract. Replace the knowledge-base ID with one returned by
`GET /api/v1/knowledge-bases`.

```bash
TOKEN=$(curl -s http://localhost:8000/api/v1/auth/login \
  -H 'content-type: application/json' \
  -d '{"email":"patient@cura.example.com","password":"demo-password-2026"}' \
  | jq -r .access_token)

CONVERSATION=$(curl -s http://localhost:8000/api/v1/conversations \
  -H "authorization: Bearer $TOKEN" \
  -H 'content-type: application/json' \
  -d '{"knowledge_base_id":"<published-space-id>"}' \
  | jq -r .conversation.id)

curl -N -X POST "http://localhost:8000/api/v1/conversations/$CONVERSATION/messages" \
  -H "authorization: Bearer $TOKEN" \
  -H 'content-type: application/json' \
  -d '{"content":"What does the approved guide say about this topic?"}'
```

The last request is an SSE stream. A client should parse each `event` and its
JSON `data`; the final `message.completed` event contains the persisted
assistant message and validated citations. The browser implementation in
`frontend/lib/sse.ts` is the reference client.

## Retrieval test diagnostics

Staff can call `POST /retrieval/test` for an authorized knowledge-base space to
inspect the same retrieval stages used by chat. The response contains the
final ranked `items` plus stage summaries:

* `dense` — pgvector semantic candidates, embedding index version, provider,
  model, candidate count, and any skip reason.
* `lexical` — PostgreSQL `tsvector`/full-text candidates and candidate count.
* `fusion` — dense plus lexical input count and deduplicated RRF output count
  (`k=60`).
* `reranking` — optional cross-encoder output, provider/model, and a reason
  when the configured reranker was skipped or unavailable.

Each returned item includes its dense and lexical ranks/scores, RRF score, and
reranker rank/score when present. Scores are retrieval diagnostics, not a
confidence percentage. An empty stage is a valid result and indicates that the
selected space or configured index produced no candidates.

## Error contract

Validation failures use `422`; invalid credentials use `401`; forbidden roles/ownership use `403`; missing resources use `404`; stale handoff claims or state changes use `409`; rate limiting uses `429`; and unexpected failures return a generic `500` response. Provider failures are normalized to safe codes and must not include a provider credential or raw provider response.
