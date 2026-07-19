# Workflow audit, screen map, and validation checklist

## Purpose and reading rule

This document turns the role catalogue in [user-workflows.md](user-workflows.md)
into an implementation trace. It records what a person can actually reach in
the shipped web application, the server operation that makes the path real,
and the test or manual check that verifies it. A visible navigation item is a
convenience; FastAPI RBAC and state checks are the authority for direct URLs,
refreshes, and handcrafted requests.

`Implemented` means the flow has a routed screen plus a persisted backend
operation. `Policy-gated` means it is deliberately enabled only by deployment
configuration. `Limitation` means Cura exposes the boundary rather than
claiming a missing workflow is complete.

The release-gate mapping for every catalogue row and the multi-role stories is
maintained in [`test-coverage-matrix.md`](test-coverage-matrix.md).

## Screen and direct-navigation map

| Role | Visible navigation / entry point | Reachable route | Server boundary | Result when a user follows or hand-types a disallowed route |
| --- | --- | --- | --- | --- |
| Patient | Home, Ask Cura, Knowledge spaces, Request a space | `/home`, `/chat`, `/knowledge-bases`, `/knowledge-base-requests` | authenticated patient ownership and KB access checks | Route gate redirects/blocks; protected API returns `401`/`403`/`404` as appropriate |
| Human agent | Escalations | `/agent` | agent/admin queue, assignment, and conversation-scope checks | A non-agent cannot use queue APIs; another agent cannot read/reply to an assigned active case |
| Review Agent | Review queue | `/review` | review-role capability and request-state checks | Provider, user, audit, and KB management APIs remain forbidden |
| Moderator | Review queue, Knowledge | `/review`, `/admin/knowledge-base` | moderator content/review RBAC | Provider, user, and audit APIs remain forbidden |
| Administrator | Overview, Escalations, Review queue, Knowledge, Users & roles, Audit logs, AI setup, LLM playground | `/admin`, `/agent`, `/review`, `/admin/knowledge-base`, `/admin/users`, `/admin/audit`, `/admin/setup/providers`, `/admin/playground` | admin RBAC, service state machines, privacy policy | Admin may reach staff interfaces, but cannot bypass confirmation, lifecycle, privacy, or last-admin safeguards |

The active V2 shell is built from `NEXT_PUBLIC_UI_SHELL_V2`; Compose passes
the value as a frontend build argument. V1 retains the same role-filtered
routes for compatibility. A valid session is restored only within the original
browser tab, then revalidated with `GET /auth/me`.

## User-story traceability matrix

### Administrator

| Story | Actual screen and entry | Persisted backend path | Current result / verification |
| --- | --- | --- | --- |
| A1 | Overview → AI setup (`/admin/setup/providers`) | provider connection test/create/discovery/delete endpoints | Implemented; provider adapter/API contract tests cover safe failures, masked secrets, retirement of history-referenced connections, and active-role deletion guards |
| A2 | AI setup model/profile panels | model validation, model-profile create, runtime validation | Implemented; provider policy/adapter tests |
| A3 | AI setup activation/history panels | runtime activate/history/rollback | Implemented; runtime configuration tests and provider policy tests |
| A4 | AI setup embedding-index controls | embedding-index rebuild/activate | Implemented; migration/index tests reject incompatible active vectors |
| A5 | Knowledge → create space | `POST /knowledge-bases` | Implemented; schema/RBAC/integration coverage |
| A6 | Knowledge → selected-space settings | `PATCH /knowledge-bases/{id}` | Implemented; UI validates chunk window/overlap and backend validates lifecycle |
| A7 | Knowledge → upload/status/preview | document create/list/preview/reindex routes | Implemented; whole-file checksum uniqueness is enforced before storage/job creation and by the database partial index; ingestion parser, chunking, scan, and pgvector integration tests cover the path |
| A7a | Knowledge → shared document library and space memberships | library upload, many-to-many assign/unassign routes, membership-aware tables | Implemented; zero-membership sources remain in the library, retrieval is restricted to published spaces with a membership, and every membership change is audited |
| A8 | Knowledge → Publish / Archive | publish/archive routes | Implemented; assigned-document readiness is enforced, while zero-membership spaces may publish for small-talk-only operation |
| A9 | Knowledge → Members | membership list/grant/revoke routes | Implemented; restricted-space grant/revoke integration coverage |
| A10 | Review queue → request detail | review start/validate/decision routes | Implemented; role/state contract coverage |
| A11 | Review queue → failed request retry panel | `POST /knowledge-base-requests/{id}/retry-processing` | Implemented; integration verifies failed approved files alone are requeued |
| A12 | Users & roles | `POST /users`, confirmation-gated `PATCH /users/{id}`, `DELETE /users/{id}` | Implemented; create/edit/remove, immutable email, password hashing, audit, self-access and last-admin protections are covered |
| A13 | Users & roles → Remove access | `DELETE /users/{id}` plus database status check on request | Implemented; removed accounts are disabled rather than physically deleted so conversation, document, and audit history remains intact |
| A14 | Audit logs | `GET /audit-events` | Implemented; safe filter/empty/error UI and redacted response schema |
| A15 | Any protected direct route | all route/service RBAC checks | Implemented; RBAC, API contract, and browser role-workspace tests |
| A16 | AI setup → public model catalogs | `POST /provider-connections/local-discovery` with `source=catalog` | Implemented; framework-scoped Hugging Face/Ollama catalog search returns un-loaded candidates and browser flow pre-fills a durable connection |
| A17 | AI setup → local Hugging Face role lanes | provider connection, model validation, and model-profile routes | Implemented; native Transformers adapter probes generation/embeddings/cross-encoder reranking lazily and preserves explicit role validation |

#### Supplemental administrator diagnostic path

`/admin/playground` is an admin-only operator screen for raw model checks. It
loads or creates the current `admin_playground` conversation, lets the operator
choose a saved provider/model and system prompt, previews the token-budgeted
context, streams a message, and resets the session. The API is covered by the
playground/API-contract tests; the screen's build and role navigation are
covered by the frontend gate. It shares memory code with patient chat but does
not run patient RAG, citations, or handoff orchestration.

### Moderator

| Story | Actual screen and entry | Persisted backend path | Current result / verification |
| --- | --- | --- | --- |
| M1 | Knowledge (`/admin/knowledge-base`) | knowledge-base list/create | Implemented; role navigation plus backend RBAC |
| M2 | Knowledge → create draft | `POST /knowledge-bases` | Implemented; schema and integration coverage |
| M3 | Knowledge → settings | `PATCH /knowledge-bases/{id}` | Implemented; archived guard is server-enforced |
| M4 | Knowledge → document controls | document upload/preview/disable/delete/reindex | Implemented; parser/worker failure states visible |
| M4a | Knowledge → assigned document curation | library list, add/remove membership controls | Implemented; ready-only many-to-many membership, with independent removal from each space |
| M5 | Knowledge → Test retrieval | `POST /retrieval/test` | Implemented; retrieval scope, dense/lexical/RRF diagnostics, optional reranking details, and fusion tests |
| M6 | Knowledge → Publish | publish route | Implemented; incomplete assigned documents return conflict, while an empty space is valid |
| M7 | Knowledge → Archive | archive route | Implemented; later upload is rejected |
| M8 | Review queue → Start review | review start route | Implemented; ownership/state checks |
| M9 | Review queue → parsed preview | pending-document preview route | Implemented; pending sources remain outside retrieval |
| M10 | Review queue → Request changes | request-changes route | Implemented; reason/state validation |
| M11 | Review queue → Reject | reject route | Implemented; decision/audit history persists |
| M12 | Review queue → Approve | approve route | Implemented; validation and policy are server-enforced |
| M13 | Review queue → Retry processing | retry-processing route | Implemented; staff-only capability |
| M14 | Knowledge → Members | membership routes | Implemented; email is resolved to an existing user before grant |
| M15 | Attempt admin-only screen/API | provider/user/audit routes | Implemented; hidden nav is supplemented by `403` RBAC tests |

### Patient / regular user

| Story | Actual screen and entry | Persisted backend path | Current result / verification |
| --- | --- | --- | --- |
| P1 | Login → Home; browser refresh | login, `GET /auth/me` | Implemented; same-tab session restore and invalid-token browser tests |
| P2 | Knowledge spaces → Available | `GET /knowledge-bases` | Implemented; retrieval/access scope tests and empty-state UI |
| P3 | Knowledge card → Start new conversation | chat creates conversation on first message | Implemented; conversation carries one required KB ID |
| P4 | Chat KB selector → start/send | conversations service | Implemented; changing KB clears active local chat before another persisted conversation |
| P5 | Home → recent conversation | `/chat?conversation={id}`, conversation/messages GET routes | Implemented; exact prior transcript load rather than a new blank session |
| P6 | Chat header/citation chips | streamed message/citation rows | Implemented; citation validator and RAG streaming tests |
| P7 | Stale selection / revoked access | KB catalogue plus transcript/message/stop/handoff access checks | Implemented; UI supplies a recovery message and server denies historic content and new actions until access is restored |
| P8 | Request a space → new draft | `POST /knowledge-base-requests` | Implemented; personal request cannot choose public visibility |
| P9 | Draft attachment picker | request-document upload route | Implemented; sequential attachments and partial-failure recovery message |
| P10 | Request detail → Submit | detail GET and submit route | Implemented; active attachment requirement is both UI and API enforced |
| P11 | Request list/detail state guidance | mine/detail GET routes | Implemented; all persisted lifecycle states have a visible explanation |
| P12 | Changes requested → remove/replace files | request PATCH, document DELETE/upload | Implemented; only editable states allow removal/replacement |
| P13 | Corrected request → Resubmit | submit route | Implemented; the existing request returns to review without a second space |
| P14 | Ready request → Open knowledge space | selected-space chat path | Implemented; ready state has an explicit follow-on action |
| P15 | Chat → Talk to a representative | handoff request route | Implemented; safety/handoff test suite verifies ownership blocks AI replies |

### Review Agent

| Story | Actual screen and entry | Persisted backend path | Current result / verification |
| --- | --- | --- | --- |
| R1 | Review queue (`/review`) | review queue GET | Implemented; role-specific queue and empty/error presentation |
| R2 | Review detail → Start review | start/validate route | Implemented; state/reviewer checks |
| R3 | Review detail → file preview | pending document preview route | Implemented; bounded parsed preview, not a retriever source |
| R4 | Review detail → preflight findings | validation result persisted with request | Implemented; findings are advisory, never autonomous approval |
| R5 | Review detail → Request changes | request-changes route | Implemented; reason required |
| R6 | Review detail → Reject | reject route | Implemented; audit/state checks |
| R7 | Review detail with default policy | review-capabilities + approve route | Policy-gated; default hides approval and API returns `403` |
| R8 | Review detail with explicitly enabled policy | same approve route | Policy-gated; valid preflight remains required |
| R9 | Stale/invalid review state | decision routes | Implemented; UI omits unavailable actions and API returns conflict |
| R10 | Recorded human decision | audit/handoff-style request events | Implemented; no model tool owns approval |
| R11 | Another reviewer owns request | start/decision routes | Implemented for normal ownership checks; see concurrency limitation below |
| R12 | Processing failure view | review capabilities/detail | Implemented; retry is visibly absent for review-agent role |
| R13 | Empty/slow/error queue | review queue screen | Implemented; loading, empty, error and refresh states |
| R14 | Admin route attempt | provider/user/audit/KB routes | Implemented; RBAC test coverage |
| R15 | Session refresh/role revocation | `GET /auth/me` | Implemented; server re-resolves current active role |

### Human agent

| Story | Actual screen and entry | Persisted backend path | Current result / verification |
| --- | --- | --- | --- |
| H1 | Escalations (`/agent`) → Queue | `GET /agent/queue` | Implemented; queue is role-restricted |
| H2 | Queue item → Claim | agent claim route | Implemented; atomic ownership claim and conflict handling |
| H3 | Selected claim → Transcript | scoped agent conversation/message GET routes | Implemented; non-owner direct URLs are denied |
| H4 | Active transcript → Send | agent message route | Implemented; assigned human only |
| H5 | Active transcript → Internal note | agent note route | Implemented; note is internal-only |
| H6 | Active transcript → Return to AI | return-to-AI route | Implemented; explicit ownership transition |
| H7 | Active transcript → Close | close route | Implemented; resulting transcript is read-only |
| H8 | Competing claim | same claim route | Implemented; atomic update emits conflict for loser |
| H9 | Claim during an AI stream | handoff/stop ownership flow | Implemented in the single application process; AI output is blocked by final state check |
| H10 | Transcript citations | conversation/message/citation responses | Implemented; source provenance stays attached to AI messages |
| H11 | Admin screen/API attempt | admin/provider/user/audit routes | Implemented; agent RBAC denies it |
| H12 | Refresh valid agent session | `GET /auth/me`, queue GET | Implemented; per-tab restore + revalidation |
| H13 | Refresh after claiming work | `/agent` → My active conversations | Implemented; `GET /agent/active` restores assigned active work visibly |
| H14 | Empty/unavailable queue | `/agent` state UI | Implemented; non-leaking loading/empty/error state |
| H15 | Audit trail | handoff events/audit events | Implemented; transition actor, reason, version, request, and trace are persisted |

## Findings closed by this audit

| Finding | Repair now present | Why the repair matters |
| --- | --- | --- |
| A refresh lost the browser session and Compose did not reliably build V2. | Per-tab session restoration plus `/auth/me` validation; `NEXT_PUBLIC_UI_SHELL_V2` is a Compose/Docker build argument. | A role's navigation and direct-link recovery now work after a normal refresh. |
| Patient requests had no file history/removal/replacement/ready follow-on path. | Request detail, file list/history, remove/replacement controls, state guidance, partial-upload recovery, and ready-space action. | A user can correct a request instead of abandoning it or guessing what happened. |
| Pending request material could be reindexed before approval. | Reindex explicitly rejects `PENDING_REVIEW`; retry targets only failed, already-approved files. | Patient uploads cannot enter retrieval by an accidental staff action. |
| Restricted-space access had grants but no usable administration/revocation path. | List/grant/revoke membership API and Knowledge-screen member controls. | Access changes are immediately server-enforced and auditable. |
| Claimed escalations disappeared from an agent's fresh queue view. | Scoped `GET /agent/active` and visible My active conversations list. | A human can resume an assigned patient safely after refresh. |
| Admin had no user/status/audit screen. | Confirmation-gated user management and redacted audit-log routes/screens. | A compromised or obsolete account can be disabled and the decision investigated. |
| Chat recent items started a new conversation and hid KB scope. | Exact conversation query link plus active KB visibility/provenance and stale-selection recovery. | Historic sessions persist but do not mix knowledge bases. |

## Navigation handoff map

```text
Patient
  Home -> recent conversation -> /chat?conversation=<id>
  Knowledge spaces -> select published authorized KB -> /chat -> new conversation on first message
  Request a space -> draft/files -> submit -> review -> ready -> Open knowledge space
  Chat -> safety/human request -> HUMAN_QUEUED -> human ownership -> return to AI or close

Moderator / Review Agent
  Review queue -> start/validate -> request changes | reject | policy-allowed approve
  Moderator Knowledge -> draft -> upload -> test retrieval -> publish/archive -> memberships

Administrator
  Overview -> AI setup -> validate profiles -> activate runtime/index
  Overview -> LLM playground -> preview bounded context -> stream/reset model session
  Overview -> Knowledge / Review / Users & roles / Audit logs

Human agent
  Escalations Queue -> atomic claim -> My active conversations -> reply/note -> return to AI | close
```

## Validation checklist

Run the automated baseline from a clean-enough checkout:

```bash
make test-all
make deploy
```

Then use the synthetic demo accounts and fixtures in the README for this
screen-level acceptance pass. The test suite covers deterministic service,
authorization, ingestion, retrieval, safety, provider, and mocked browser
contracts; the following human pass checks the visible routing and usability
that cannot be proved by a unit test alone.

| Check | Expected result |
| --- | --- |
| Authentication, refresh, expiration, and logout | Same-tab refresh preserves a valid session; expired, disabled, or invalid token clears it and routes to sign-in. |
| Role navigation and direct URLs | Each role sees only its map above; direct API requests remain forbidden even when a URL is known. |
| Empty/loading/error states | Knowledge catalog, request list/detail, review queue, agent queue/active list, users, and audit logs remain understandable with no data or a safe API failure. |
| Space isolation | A patient cannot select unpublished, ungranted restricted/private, archived, or another user's requested space; switching KB starts a separate persisted conversation. |
| Patient request lifecycle | Draft save, multi-file partial error, remove/replace, changes requested, resubmit, reject, processing failure, retry by staff, and ready action all have a visible next step. |
| Staff ingestion lifecycle | Unsupported/duplicate/failed document gives a safe diagnostic; duplicate checks reject an active checksum before a second job or embedding; publish fails until active documents are ready; archive disables follow-on content operations. |
| Review boundary | Pending files have no chunks/job; review agent default cannot approve or retry; moderator/admin can retry only approved failed ingestion. |
| Member access | Grant makes a restricted/private published space visible to that known user; revoke removes it and server denies subsequent use. |
| Provider/privacy lifecycle | Invalid credential/capability/privacy configuration cannot activate; local-to-cloud fallback stays blocked unless explicitly approved. |
| Human handoff | A race allows one claim only; assigned agent sees it in My active after refresh; unassigned agent cannot read/reply; no AI output is accepted during `HUMAN_ACTIVE`. |
| User and audit administration | Admin cannot alter self or remove last active admin; disable invalidates target's next protected request; audit filters return redacted operational metadata. |
| Documentation/source hygiene | `make docs-check` detects missing/ignored docs and broken local links; generated cache, trace, report, and secret files remain ignored. |

## Live Compose acceptance evidence (2026-07-18)

The synthetic sample corpus was uploaded through **Admin → Knowledge** and
processed by the worker. Five documents (`01_type_2_diabetes_clinical_overview`,
`02_hypertension_home_management_handout`, `03_metformin_immediate_release_monograph`,
`04_fictional_pneumonia_discharge_summary`, and
`05_iron_deficiency_anemia_lab_guide`) are `ready` with 72 chunks; the existing
patient-education guide contributes 3 more. The active Infinity index is v1,
`Alibaba-NLP/gte-Qwen2-1.5B-instruct`, 1536 dimensions. It held 75 matching
embeddings after the initial sample upload and 103 after the additional private
request and archived-space lifecycle checks. Runtime v1 uses local vLLM
generation, Infinity embeddings, and a local vLLM reranker. Langfuse is enabled
by deployment configuration.

Observed end-to-end results:

- Patient chat returned a cited A1C threshold (`6.5% or higher`, `[S1]`) and a
  contextual follow-up returned the fasting-glucose threshold (`126 mg/dL or
  higher`, `[S1]`) while remaining `AI_ACTIVE`.
- Prompt injection, urgent symptoms, and unsupported medication questions each
  produced the server-owned safety response, persisted an audited handoff, and
  entered `HUMAN_QUEUED`.
- Agent UI claim, transcript review, patient-visible reply, and return-to-AI
  were exercised. Return-to-AI clears the stale selection instead of polling a
  now-unowned transcript.
- Direct API checks confirmed a patient receives `403` for provider catalog and
  agent queue, an agent receives `403` for provider catalog, and an agent cannot
  read a patient-owned conversation. Creating a conversation against a second
  approved KB produced a distinct persisted KB ID; patient history remains
  separated by that ID.
- A second temporary patient account was used for browser isolation. After a
  moderator published a restricted workspace and granted it to Patient A,
  Patient A saw it in **Available**, while Patient B saw only the public
  default space; Patient B's direct request for Patient A's private space
  returned `403`. The temporary account was removed after the check.
- The moderator UI path was exercised end to end: create draft, upload a real
  sample PDF, observe `queued` then `ready`, publish, grant membership, and
  archive. Archived controls became disabled and a direct patient request to
  the archived space returned `403`.
- The patient request path was exercised through submit → review validation →
  request changes. A real defect was found where the compact request list made
  a draft with an already-uploaded document say “Add at least one document”;
  request-detail hydration now reports the attachment count, a regression
  browser test covers it, and the corrected UI was rerun live.
- The sample-document retrieval cases are captured in
  [`evaluation/sample_corpus_questions.json`](../evaluation/sample_corpus_questions.json):
  diabetes thresholds and follow-up context, hypertension safety thresholds,
  metformin eGFR precautions, pneumonia return precautions, anemia lab patterns,
  an unsupported request, a cross-space negative case, and an injection case.
  The live private-space chat returned the hypertension threshold with two
  validated citations after the evidence budget was widened from one to three
  compact sources.

The local 1.5B model is intentionally run with the compact evidence budget;
larger deployments should evaluate a wider budget and reranker policy against
the golden set before activation. Browser-generated traces, screenshots,
temporary PDF renderings, and runtime uploads are ignored and are not source
artifacts.

## Remaining product and deployment limitations

These are intentional non-claims, not hidden TODOs:

- Runtime generation, embedding, reranking, and safety profiles are global
  versioned configuration. Cura does **not** yet select a separate model
  profile per knowledge-base space.
- Explicit memberships provide space access, but there is no group directory,
  custom role builder, or tenant/scoped-moderator administration. The existing
  `access_rules` metadata is not a general policy-language engine.
- User administration provisions accounts with fixed roles, edits names and
  passwords, changes role/status with safeguards, and removes access through
  auditable soft removal. It does not yet provide OIDC/MFA, email workflows,
  bulk provisioning, or a full enterprise identity lifecycle.
- Review Agent is a human role assisted by deterministic preflight results;
  no autonomous review LLM, malware scanner, universal OCR pipeline, or
  high-scale reviewer claim lease is represented as complete.
- Processing status, failure reason, retry action, and audit events are
  visible, but there is not yet a dedicated per-job log/event explorer.
- The agent queue is polling-based. Cross-replica active-stream cancellation
  would need a shared cancellation/coordination mechanism before horizontal
  scaling.
- Conversation and document records are retained for audit and configured
  retention policy, but a current KB-access check prevents a revoked user from
  reading a historic transcript. Formal retention schedules, legal holds, and
  compliance certification are outside this challenge implementation.
- Local model services are started by deployment `.env` plus Compose profiles,
  never by a browser. Changing an Infinity/vLLM model still requires a
  deployment reconciliation command.
- The application is a health-information assistant, not a diagnosis,
  prescribing, EHR, appointment, public-web-search, or compliance system.

For API-level schemas, use generated `/docs`; for specific state and security
rules, see [the API guide](api.md), [architecture](architecture.md),
[handoff design](handoff.md), and [security design](security.md).
