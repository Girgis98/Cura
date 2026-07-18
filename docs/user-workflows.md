# Role-based user-workflow catalogue

This is the executable use-case catalogue for Cura. It is intentionally based
on the running application, not on an aspirational design. Every route below
is reachable from visible role-filtered navigation after sign-in; FastAPI
remains the authorization boundary for a direct URL or handcrafted request.

The companion [workflow audit](workflow-audit.md) maps every identifier below
to exact screens, endpoints, current state, tests, and remaining limitations.

## Reading a row

Each row supplies the actor, goal, starting point and preconditions, main and
alternative flow, required permissions, screens, real backend action, final
state, and testable acceptance criteria. `Implemented` means the end state is
backed by a real API operation; `Partial` calls out a deliberately visible
product limit rather than pretending an isolated screen completes a journey.

### Shared safety and session rules

- The browser keeps a valid JWT in **per-tab `sessionStorage`**, restores it
  after refresh, validates it with `GET /auth/me`, and clears it on expiry,
  logout, or a `401`. Conversations, documents, request state, and ownership
  are server-persisted; the token is not the source of truth.
- A conversation has exactly one selected knowledge-base ID. Switching a
  space clears the local active conversation and starts a different persisted
  conversation, so old sessions remain durable but cannot blend KB evidence.
- Human intervention is a **server-owned typed action/tool boundary**: an
  explicit patient request or deterministic safety rule invokes the persisted,
  audited handoff transition. A model may recommend escalation but never owns
  the transition, chooses an agent, or receives ownership authority.
- “Review Agent” is a human application role, not an autonomous model. Its
  deterministic preflight findings are evidence for a human decision, not a
  final approval by themselves.

## Administrator use cases

| ID | Actor and goal | Start / preconditions | Main flow → backend action | Alternative / failure path | Permission, screens, final state, and acceptance |
| --- | --- | --- | --- | --- | --- |
| A1 | Admin connects a generation provider. | Sign in → **Overview** → **AI setup**; an encrypted credential key is configured. | Add connection, test it, save it, discover models: `/admin/setup/providers` → `POST /provider-connections/test`, `POST /provider-connections`, `POST /provider-connections/{id}/discover-models`. | Bad credentials/network/model access returns a safe validation error; no secret is returned. | Admin only. Connection is persisted with masked secret hint. Acceptance: reload lists the connection and no credential appears in UI/log response. |
| A2 | Admin validates and assigns model roles. | A valid provider connection and discovered model exist. | Validate a model, create generation/embedding/reranking profiles, then validate runtime configuration. | Unsupported capability or privacy policy blocks activation. | Admin only, same screen → `POST .../models/{model}/validate`, `POST /model-profiles`, `POST /runtime-configurations/validate`. Acceptance: roles are independently stored. |
| A3 | Admin activates or rolls back a runtime configuration. | Valid profiles and, for embeddings, a ready compatible index. | Review privacy, activate immutable version; use history to roll back. | Local-to-cloud fallback remains blocked unless an explicit privacy setting permits it. | Admin only → `POST /runtime-configurations/activate`, `GET .../history`, `POST .../{version}/rollback`. Acceptance: new messages record the active version. |
| A4 | Admin changes the embedding model safely. | New embedding profile/model has been validated. | Start/review index rebuild, wait for ready, activate it. | Dimension/evaluation failure leaves the old active index unchanged. | Admin only → `POST /embedding-indexes/rebuild`, `POST /embedding-indexes/{version}/activate`. Acceptance: incompatible vectors are never mixed in an active index. |
| A5 | Admin creates a shared space. | **Knowledge** is reachable from Overview; admin supplies name/description/visibility. | Create a draft with public, restricted, or private visibility and chunk settings. | Invalid chunk window/overlap is blocked in UI and schema validation. | Admin/moderator workspace, admin owns global provider controls → `POST /knowledge-bases`. Acceptance: new draft appears in the selector and is not patient-visible. |
| A6 | Admin configures space metadata and retrieval preparation. | A non-archived draft is selected. | Edit name/description/visibility, set chunk window, overlap, and minimum chunk. | An archived space renders the form disabled; a crafted patch is rejected by service state rules. | Admin/moderator → `PATCH /knowledge-bases/{id}`. Acceptance: refreshed space shows persisted values; chunk overlap stays below the window. |
| A7 | Admin ingests and diagnoses a source document. | Select a non-archived space and supported file. | Upload, watch queued/processing/ready status, preview chunks/failures, reindex a failed document if appropriate. | MIME/size/duplicate/parser failure shows a safe error; pending user attachments cannot be reindexed. | Admin/moderator → `POST/GET /documents`, `GET /documents/{id}/preview`, `POST .../reindex`. Acceptance: document status comes from worker-backed state, not mock data. |
| A8 | Admin publishes or archives a space. | Every active document is ready for publish. | Use **Publish when documents are ready**; archive requires confirmation. | Publish with no/failed/processing documents returns `409`; archived spaces reject uploads. | Admin/moderator → `POST /knowledge-bases/{id}/publish` or `/archive`. Acceptance: only a published authorized space appears in patient selection. |
| A9 | Admin grants/revokes restricted-space access. | Select a restricted/private space and know a registered user email. | Add explicit member by email; remove a grant with confirmation. | Unknown email, duplicate grant, or wrong space returns a safe error; revocation immediately removes selection access. | Admin/moderator → `GET/POST /knowledge-bases/{id}/memberships`, `DELETE .../{membershipId}`. Acceptance: membership changes are audited and server-enforced. |
| A10 | Admin reviews a personal KB request. | **Review queue** shows submitted item. | Start review, inspect preflight/parsed text/history, approve/reject/request changes with reason. | Invalid validation or missing reason blocks decision; approval cannot create a second space on retry. | Admin/moderator/review-agent policy → review endpoints. Acceptance: request transition and audit event persist. |
| A11 | Admin recovers a processing failure. | Review queue has `processing_failed`; failed attachment and approved space still exist. | Inspect failure, choose **Retry processing** to requeue only failed approved files. | No failed file/missing/altered space gives `409`; request stays unavailable to patient. | Admin/moderator → `POST /knowledge-base-requests/{id}/retry-processing`. Acceptance: `processing_failed → processing → ready` publishes only after all files are ready. |
| A12 | Admin changes another user’s role/status. | **Users & roles**, target is not self; checkbox confirmation is checked. | Choose fixed role/status and save `CONFIRM`. | Self-edit is denied; missing confirmation is validation failure; last active admin is protected. | Admin only → `GET /users`, `PATCH /users/{id}`. Acceptance: database role/status applies on target’s next request despite its old JWT. |
| A13 | Admin removes compromised access. | Target has an existing valid token. | Disable target in **Users & roles**. | Disabled target cannot call `/auth/me` or protected API; reactivation is explicit. | Admin only → `PATCH /users/{id}`. Acceptance: existing-token request receives `401`. |
| A14 | Admin investigates an operational/access decision. | **Audit logs** is visible from Admin navigation. | Filter redacted events by resource type/ID and correlate action, actor, trace. | Empty filter has a useful empty state; raw health content/secrets are never displayed. | Admin only → `GET /audit-events`. Acceptance: user, review, membership, and retry actions are auditable. |
| A15 | Admin verifies direct-route and policy boundaries. | A second browser role/session is available. | Attempt provider/user/audit routes as non-admin and local/cloud fallback without approval. | Backend returns `403`/privacy error regardless of hidden UI. | FastAPI RBAC/policy, all screens. Acceptance: UI hiding is never relied on for authorization. |

## Moderator use cases

| ID | Actor and goal | Start / preconditions | Main flow → backend action | Alternative / failure path | Permission, screens, final state, and acceptance |
| --- | --- | --- | --- | --- | --- |
| M1 | Moderator opens content operations. | Sign in; visible **Knowledge** route. | Navigate `/admin/knowledge-base`, select/create a space. | Direct `/admin/setup/providers` is blocked. | Moderator only has content/review routes, not provider/users/audit. Acceptance: no provider-secret UI is visible. |
| M2 | Moderator creates a moderated KB. | New name, purpose, visibility, chunk inputs. | Create draft, set public/restricted/private visibility and chunking. | Invalid values are blocked before/at API. | Moderator → `POST /knowledge-bases`. Acceptance: draft is durable and unpublished. |
| M3 | Moderator changes allowed metadata. | Non-archived space selected. | Save name, description, visibility, and chunk controls. | Archived space cannot be edited. | Moderator → `PATCH /knowledge-bases/{id}`. Acceptance: current settings rehydrate after refresh. |
| M4 | Moderator uploads and checks documents. | Supported source and selected non-archived space. | Upload, inspect status, preview chunks, disable/delete/reindex as appropriate. | Duplicate, parser, and worker errors stay visible at document level. | Moderator → document APIs. Acceptance: published space cannot contain a non-ready active source. |
| M5 | Moderator tests retrieval before publication. | At least one ready document and query text. | Use **Test retrieval** against selected space. | No result is an evidence signal, not an invented answer. | Moderator → `POST /retrieval/test`. Acceptance: ranked results are scoped to that space. |
| M6 | Moderator publishes a ready space. | All documents ready. | Choose publish. | Backend rejects incomplete ingestion. | Moderator → `POST /knowledge-bases/{id}/publish`. Acceptance: authorized patients see it only after publication. |
| M7 | Moderator removes an inappropriate space. | Selected non-archived space. | Confirm archive. | Upload/edit controls disable afterward. | Moderator → `POST /knowledge-bases/{id}/archive`. Acceptance: it disappears from patient catalog. |
| M8 | Moderator claims a submitted review. | **Review queue** contains `submitted`. | Start review to persist reviewer assignment and preflight results. | Another reviewer’s assignment causes an authorization conflict. | Moderator → `POST /knowledge-base-requests/{id}/review/start`. Acceptance: state becomes `under_review`. |
| M9 | Moderator evaluates pending attachments. | Active review. | Inspect bounded extracted-text preview, parser/page/injection findings. | Unrenderable file shows safe validation failure; no raw browser download is needed. | Moderator → preview endpoint. Acceptance: review material stays pending, outside retrieval. |
| M10 | Moderator requests corrections. | Active review and a non-empty reason. | Send **Request changes**. Patient edits attachments/metadata and resubmits. | Empty reason/invalid state is blocked. | Moderator → `/review/request-changes`. Acceptance: `changes_requested` and reason/history persist. |
| M11 | Moderator rejects unsuitable request. | Active review and reason. | Send **Reject**. | User sees a safe reason and can make a new request. | Moderator → `/review/reject`. Acceptance: pending files remain isolated and later follow retention cleanup. |
| M12 | Moderator approves valid request. | Active review and `validation.valid=true`. | Approve and queue indexing. | Invalid preflight cannot be overridden; approval is idempotent once processing starts. | Moderator → `/review/approve`. Acceptance: approval creates one processing space, not a patient-visible space yet. |
| M13 | Moderator retries failed approved processing. | `processing_failed` selected. | Review failure and choose **Retry processing**. | Missing/disabled/deleted source blocks retry for investigation. | Moderator → `/retry-processing`. Acceptance: only failed jobs are requeued and event is audited. |
| M14 | Moderator manages explicit members. | Restricted/private space selected, registered email available. | Grant/remove an email member. | Public space does not need grants; unknown email fails safely. | Moderator → memberships routes. Acceptance: `accessible_spaces` changes immediately for that user. |
| M15 | Moderator respects system boundaries. | Attempts direct admin/provider/user/audit URL. | Backend rejects, while normal content/review operation continues. | No role escalation path exists in UI or API. | Fixed RBAC. Acceptance: moderator cannot edit global providers, users, or audit logs. |

## Patient / regular-user use cases

| ID | Actor and goal | Start / preconditions | Main flow → backend action | Alternative / failure path | Permission, screens, final state, and acceptance |
| --- | --- | --- | --- | --- | --- |
| P1 | Patient signs in and restores a valid tab. | `/login`; valid patient account. | Sign in to `/home`; refresh rehydrates session and validates `/auth/me`. | Expired/revoked token clears safely and shows sign-in gate. | Patient → `/auth/login`, `/auth/me`. Acceptance: refresh does not lose a valid session. |
| P2 | Patient browses authorized spaces. | **Knowledge spaces** visible in navigation. | Open Available tab; server returns published public/owner/member spaces only. | Empty catalog explains no approved space; crafted ID is denied. | Patient → `GET /knowledge-bases`. Acceptance: no admin page/hidden URL is needed. |
| P3 | Patient starts grounded chat from space. | Published card selected. | **Start new conversation** stores selection and opens `/chat`. | Processing/archived choices are disabled/not returned. | Patient → `POST /conversations` when first message is sent. Acceptance: conversation stores that exact KB ID. |
| P4 | Patient switches spaces without mixing history. | Chat has a selected allowed space. | Choose another KB, then start/send a new conversation. | Current local conversation/messages clear before new one starts. | Patient → conversations APIs. Acceptance: prior session stays persisted but separate. |
| P5 | Patient continues an old conversation. | `/home` shows a recent authorized conversation. | Select it; `/chat?conversation={id}` loads its exact transcript. | Missing/stale conversation gives actionable unavailable message. | Patient → `GET /conversations`, `GET /conversations/{id}/messages`. Acceptance: the link resumes rather than starting a fresh chat. |
| P6 | Patient understands active KB provenance. | Chat loaded. | Header identifies active space and private/restricted/public scope; answers show validated citation chips/evidence. | Inadequate evidence abstains or recommends handoff. | Patient → SSE message endpoint/citations. Acceptance: no invented source/page is presented. |
| P7 | Patient handles revoked/unavailable KB. | Saved selection or historic conversation loses access. | Chat removes stale selection and explains how to choose another space. | Transcript, message, stop, and handoff routes all recheck server access and are denied safely; durable records return only if a grant is restored. | Patient → `GET /knowledge-bases`, conversation/message endpoints. Acceptance: no broken composer, historic-content leak, or cross-space fallback. |
| P8 | Patient drafts a personal KB request. | **Request a space** visible. | Set name, purpose/description, private/restricted visibility, optional files, save draft. | Public visibility is schema-rejected even if handcrafted. | Patient → `POST /knowledge-base-requests`. Acceptance: no active searchable KB is created yet. |
| P9 | Patient handles multi-file upload recovery. | Draft save with one or more supported files. | Files attach sequentially; UI names them and refreshes persisted draft. | A partial failure says draft was saved and identifies recovery path. | Patient → `POST .../documents`. Acceptance: no duplicate blind re-submission is required. |
| P10 | Patient submits only a complete request. | Editable draft. | View files/history; submit after at least one active file. | UI gives “Add at least one document”; backend also rejects zero-file submit. | Patient → `GET request detail`, `POST .../submit`. Acceptance: request enters `submitted`, attachments remain unindexed. |
| P11 | Patient tracks every request state. | **Request a space** list. | Refresh to view state-specific explanation/next action for draft, submitted, under review, changes requested, approved, processing, ready, rejected, failed, archived. | Processing failure advises staff investigation; archived is read-only. | Patient → `GET /knowledge-base-requests/mine`. Acceptance: each badge has plain-language meaning. |
| P12 | Patient responds to requested changes. | `changes_requested` with reviewer feedback. | Open files/history, edit metadata, remove bad file, attach replacement. | Non-editable state denies modification. | Patient → `GET/PATCH request`, `DELETE/POST documents`. Acceptance: old removal is auditable and only active attachments are resubmitted. |
| P13 | Patient resubmits corrected request. | At least one active replacement file. | Submit revised draft. | Duplicate/unsupported file gets safe error and draft remains editable. | Patient → `POST .../submit`. Acceptance: it returns to review without creating another KB. |
| P14 | Patient uses ready personal space. | Request is `ready` and linked space is published/authorized. | Click **Open knowledge space** directly from request row. | If no longer available, UI explains refresh/contact path. | Patient → same selected-space chat flow. Acceptance: ready request has no dead-end tab hunt. |
| P15 | Patient escalates a risky/unsupported chat. | Active conversation. | Use **Talk to a representative** or trigger safety escalation. | Urgent UI is shown immediately; human ownership disables AI. | Patient → `POST /conversations/{id}/handoff/request`. Acceptance: history is preserved for the assigned human and AI cannot reply during `HUMAN_ACTIVE`. |

## Review-agent use cases

| ID | Actor and goal | Start / preconditions | Main flow → backend action | Alternative / failure path | Permission, screens, final state, and acceptance |
| --- | --- | --- | --- | --- | --- |
| R1 | Review Agent sees work requiring human review. | Sign in → **Review queue**. | Load submitted/under-review/processing/failed queue. | Empty state says no active submissions. | Review-agent role → `GET /review-queue`. Acceptance: provider/admin menus are absent. |
| R2 | Review Agent begins deterministic preflight. | Submitted request selected. | Choose **Start review and validate files**. | Another reviewer assignment is rejected; invalid state is blocked. | Review-agent → `/review/start`. Acceptance: reviewer and validation persist. |
| R3 | Review Agent inspects file material. | Request detail open. | Use bounded parsed-text preview, see filename/type/page/parser and injection score. | Corrupt/unextractable file returns safe render/validation error. | Review-agent → preview route. Acceptance: no pending file becomes a retrieval source. |
| R4 | Review Agent interprets automated findings correctly. | Preflight complete. | Read validation payload and scanner findings as advisory evidence. | High risk/invalid parse leads to change/reject rather than auto approval. | Human role; deterministic parser/scanner only. Acceptance: UI does not label automated output as final authority. |
| R5 | Review Agent requests a correction. | `under_review`, feedback written. | Submit **Request changes**. | Blank reason is disabled/blocked. | Review-agent → `/review/request-changes`. Acceptance: patient sees feedback and editable state. |
| R6 | Review Agent rejects a request. | `under_review`, reason written. | Submit **Reject**. | Invalid transition is a `409`; decision is audited. | Review-agent → `/review/reject`. Acceptance: rejected files remain outside KB retrieval. |
| R7 | Review Agent is prevented from ungoverned approval. | Default `CURA_REVIEW_AGENT_CAN_APPROVE=false`. | Capability endpoint hides approval while retaining validate/change/reject actions. | Handcrafted approve returns `403`. | Review-agent → `GET review-capabilities`, approve endpoint policy. Acceptance: UI and backend agree. |
| R8 | Review Agent approves only if policy explicitly permits it. | Deployment setting enables review-agent approval; validation passes. | Approval button appears and queues indexing. | Invalid validation still blocks approval. | Policy-gated review-agent → `/review/approve`. Acceptance: configuration, not model output, controls authority. |
| R9 | Review Agent handles invalid lifecycle actions. | Any non-submitted/non-under-review state. | UI omits actions that do not apply. | API rejects a stale direct request. | Review-agent constrained by service state machine. Acceptance: no skipped review transition. |
| R10 | Review Agent distinguishes human decision from model tooling. | Review view shows preflight results. | Records a human request-changes/reject decision with reason. | No autonomous LLM call or implicit “approve” exists. | Human actor events. Acceptance: audit history names actor type and state transition. |
| R11 | Review Agent handles another reviewer’s assignment. | Request has another reviewer. | View queue/detail only as policy permits; start/decision is refused unless admin override rules apply. | Error is safe and work is not silently reassigned. | Service reviewer ownership check. Acceptance: no concurrent reviewer can overwrite decision. |
| R12 | Review Agent observes processing failure without retry power. | Selected request is `processing_failed`. | UI shows failure state and directs staff recovery. | Retry button is hidden for review-agent. | Review-agent capabilities. Acceptance: only admin/moderator can requeue ingestion. |
| R13 | Review Agent safely handles empty/slow queue. | Queue has no entries or load is pending. | Visible empty/loading/error state and refresh action. | Safe API error does not expose attachments. | Review-agent → queue API. Acceptance: no dead-end blank screen. |
| R14 | Review Agent is blocked from unrelated administration. | Attempts providers, users, audit or KB management direct route. | Role gate and FastAPI reject. | Existing review state remains accessible. | Fixed RBAC. Acceptance: no privilege escalation route exists. |
| R15 | Review Agent refreshes a valid session safely. | Valid JWT in same tab. | Browser restores token and `/auth/me`; role remains current from database. | Disable/role change clears or blocks next protected request. | Session/auth API. Acceptance: refresh never grants a stale role. |

## Human-agent use cases

| ID | Actor and goal | Start / preconditions | Main flow → backend action | Alternative / failure path | Permission, screens, final state, and acceptance |
| --- | --- | --- | --- | --- | --- |
| H1 | Human agent sees queued escalation. | Sign in → **Escalations**. | Load queue and open a patient conversation. | Empty state explains no claimable work. | Agent/admin → `GET /agent/queue`. Acceptance: ordinary patients never see agent queue. |
| H2 | Human agent atomically claims one conversation. | Item is `HUMAN_QUEUED`. | Click claim. | Competing claim returns conflict/stale state. | Agent/admin → `POST /agent/conversations/{id}/claim`. Acceptance: exactly one assigned agent exists. |
| H3 | Human agent reviews context before responding. | Claim succeeded. | Read transcript, safety events, citations, and handoff reason. | Unauthorized direct agent detail is denied. | Assigned agent/detail API. Acceptance: patient identity/history is scoped to the proper conversation. |
| H4 | Human agent sends patient-visible reply. | Agent owns `HUMAN_ACTIVE`. | Send response. | Unassigned agent cannot send; closed conversation is read-only. | Assigned agent → `/agent/conversations/{id}/messages`. Acceptance: message is distinguished from AI response. |
| H5 | Human agent records an internal note. | Claimed conversation. | Add note without showing it to patient. | Patient endpoint never returns internal note. | Assigned agent → `/notes`. Acceptance: note visibility stays internal. |
| H6 | Human agent returns control to AI. | Human assessment complete. | Use **Return to AI**; summary/ownership event updates. | Explicit action required; no automatic fallback. | Assigned agent → `/return-to-ai`. Acceptance: later AI reply is allowed only after state change. |
| H7 | Human agent closes conversation. | Resolution complete. | Use **Close**. | Subsequent AI/human send rejected. | Assigned agent → `/close`. Acceptance: persistent `CLOSED` transcript is read-only. |
| H8 | Human agent handles concurrent/stale claim. | Two agents open same queue item. | First claim succeeds; second sees conflict and refreshes. | No duplicate owner/reply appears. | Atomic SQL handoff service. Acceptance: test verifies one claim. |
| H9 | Human agent handles streaming cancellation. | AI stream active when handoff is claimed. | Claim cancels/blocks AI completion; human sends instead. | Disconnect/error does not restore AI ownership implicitly. | Handoff service/SSE. Acceptance: zero AI patient-visible messages during `HUMAN_ACTIVE`. |
| H10 | Human agent preserves citations in transcript. | Cited AI answer exists. | Inspect transcript/context before reply. | Agent does not need to invent or alter citation provenance. | Agent detail APIs. Acceptance: citation/source distinction remains visible. |
| H11 | Human agent cannot use admin-only systems. | Attempts `/admin`, providers, users, audit. | UI/API deny. | Agent queue remains normal. | RBAC. Acceptance: direct URL does not grant configuration power. |
| H12 | Human agent refreshes valid session. | Signed in same browser tab. | Token/session restores; queue can refresh. | Expired/disabled token clears and requires sign-in. | Auth/session behavior. Acceptance: refresh does not lose valid login. |
| H13 | Human agent resumes a claimed case after refresh. | Conversation has been claimed. | **My active conversations** loads beside the claimable queue and opens the assigned transcript after refresh. | Missing/stale assignment gives a safe empty state; another agent’s direct URL is denied. | Agent/admin → `GET /agent/active`, scoped detail/messages routes. Acceptance: a claimed case remains visibly recoverable without relying on a remembered URL. |
| H14 | Human agent receives safe no-work/error feedback. | Queue empty or API unavailable. | Empty/loading/error state and refresh. | No patient content leaks in error. | Agent queue API. Acceptance: screen remains usable. |
| H15 | Human agent creates auditable handoff trail. | Claim/reply/note/return/close actions. | Each transition persists event/version/actor. | Invalid transition is rejected. | Handoff/audit services. Acceptance: admin can correlate safe audit/trace data. |

## Coverage policy

Every catalogue item is represented in the [workflow matrix](workflow-audit.md)
and checked through a combination of backend RBAC/state tests, PostgreSQL/
pgvector integration tests, mocked browser contract tests, and targeted live
Compose validation. The test command and caveats are listed in the matrix so a
reviewer can reproduce each claim.
