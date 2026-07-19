# Cura release-gate coverage matrix

This matrix is maintained from `docs/user-workflows.md`,
`docs/workflow-audit.md`, the OpenAPI route manifest, and the current
pytest/Playwright suites. It is deliberately a test map rather than a claim
that a visible screen alone proves authorization. Direct API tests remain the
source of truth for role and state boundaries.

## Baseline and planned additions

The current suite covers ingestion primitives, document membership, retrieval
scope, request processing, user safeguards, provider policy, handoff
ownership, shared conversation memory, the admin LLM playground, and the
principal browser screens. The important regression boundaries are:

- the role matrix had only the two status routes;
- story coverage was not explicitly traceable to the catalogue IDs;
- several invalid-state and cross-role API branches were only implied by UI
  hiding;
- provider catalog-vs-runtime discovery and post-save discovery responses;
- reset/deploy acceptance with a repeatable release-gate record.

The added tests use the names below so a failure points back to a catalogue row
or stakeholder story.  Existing tests are retained and extended rather than
replaced.

## Cross-cutting memory and playground coverage

The catalogue IDs remain focused on patient/staff workflows; these additional
tests cover the shared infrastructure used by those workflows:

| Capability | Automated coverage |
| --- | --- |
| Intent lanes (soft prompt, knowledge query, reject) and legacy greeting/thanks labels | `test_conversation_intent.py`, `test_rag_prompting.py`, `test_safety_rules.py` |
| Token-aware bounded history, recursive summarization, display-text cleaning, concurrency/version conflicts | `test_conversation_memory.py` |
| Admin playground message ordering, persistence, reset, admin-only access | `test_playground.py`, `test_api_contract.py` |
| Playground context preview and SSE token streaming | `test_playground.py`, `app/api/v1/playground.py`, frontend `/admin/playground` component build/typecheck |
| Provider catalog search before load vs loaded-runtime inspection | `test_model_catalog_search.py`, `role-workspaces.spec.ts` provider lifecycle |

## Administrator catalogue

| ID | Screen / API boundary | Automated coverage |
| --- | --- | --- |
| A1 | AI setup provider connection | `test_provider_adapters.py`, `test_provider_connection_settings.py`, `test_provider_deletion.py`, `test_story_journeys.py::test_story_S7_provider_privacy_gate` |
| A2 | AI setup independent model roles | `test_provider_policy.py`, `test_provider_adapters.py`, `role_matrix` in `test_rbac_matrix.py` |
| A3 | Runtime activation/history/rollback | `test_provider_policy.py`, `role-workspaces.spec.ts` provider lifecycle |
| A4 | Embedding index migration | `test_provider_policy.py`, `role-workspaces.spec.ts` embedding lifecycle |
| A5 | Knowledge draft creation | `test_knowledge_base_publish.py`, `test_story_journeys.py::test_story_S10_publish_archive_corner_lattice` |
| A6 | Space metadata/chunk settings | `test_knowledge_base_publish.py`, `role-workspaces.spec.ts` knowledge workspace |
| A7 | Document ingestion/diagnostics | `test_ingestion_*`, `test_document_deduplication.py`, `role-workspaces.spec.ts` document controls |
| A7a | Library memberships | `test_document_assignments.py`, `test_story_journeys.py::test_story_S1_library_publish_chat_scope` |
| A8 | Publish/archive lattice | `test_knowledge_base_publish.py`, `test_story_journeys.py::test_story_S10_publish_archive_corner_lattice` |
| A9 | Restricted membership grant/revoke | `test_document_assignments.py`, PostgreSQL membership integration, `test_story_journeys.py::test_story_S2_membership_revoke_mid_conversation` |
| A10 | Review lifecycle | PostgreSQL request integration, `test_story_journeys.py::test_story_S3_private_request_lifecycle` |
| A11 | Failed processing retry | PostgreSQL request integration, `test_story_journeys.py::test_story_S3_private_request_lifecycle` |
| A12 | User creation | `test_user_management.py`, `role-workspaces.spec.ts` user administration |
| A13 | User profile/access edit | `test_user_management.py`, browser user journey |
| A14 | Access removal | `test_auth.py`, `test_user_management.py`, browser user journey |
| A15 | Audit investigation | `test_user_management.py`, `test_observability.py`, admin browser journey |
| A16 | Direct-route/policy boundaries | `test_rbac_matrix.py`, `test_api_contract.py`, all role browser suites |
| A17 | Public local model catalog search | `test_model_catalog_search.py`, provider browser lifecycle |
| A18 | Local Hugging Face role lanes | `test_provider_policy.py::test_local_framework_roles_are_independent_and_not_mislabeled`, `test_provider_adapters.py`, `test_deployment_model_defaults.py` |

## Moderator catalogue

| ID | Screen / API boundary | Automated coverage |
| --- | --- | --- |
| M1 | Knowledge operations entry | `test_rbac_matrix.py`, `role-workspaces.spec.ts` moderator route coverage |
| M2 | Moderated draft creation | `test_knowledge_base_publish.py`, moderator browser journey |
| M3 | Metadata edits / archived guard | `test_knowledge_base_publish.py`, moderator browser journey |
| M4 | Upload, preview, document controls | ingestion suites, moderator browser journey |
| M4a | Assigned-source curation | `test_document_assignments.py`, S1/S10 story tests |
| M5 | Retrieval diagnostics | `test_retrieval_scope.py`, `test_rag_fusion_citations.py`, browser diagnostics |
| M6 | Publish ready space | publish tests and S10 |
| M7 | Archive space | state-boundary tests and S10 |
| M8 | Start review / ownership | request integration and S4 |
| M9 | Pending attachment preview | request integration and S3 |
| M10 | Request changes | request integration and S3 |
| M11 | Reject request | request integration and retention tests |
| M12 | Approve request | request integration and review policy tests |
| M13 | Retry failed processing | request integration and S3 |
| M14 | Explicit membership administration | membership integration and S2 |
| M15 | Moderator least privilege | `test_rbac_matrix.py`, role browser suites |

## Patient catalogue

| ID | Screen / API boundary | Automated coverage |
| --- | --- | --- |
| P1 | Login/session refresh/revocation | `test_auth.py`, `shell-v2.spec.ts` |
| P2 | Authorized knowledge catalog | retrieval scope integration, browser catalog journey |
| P3 | Start grounded conversation | conversation integration and browser chat journey |
| P4 | Switch space without blending | conversation integration and S1/S9 |
| P5 | Resume durable conversation | conversation integration, shell/browser refresh tests |
| P6 | Citations/evidence/shortcuts/feedback | RAG tests, browser composer/feedback journey |
| P7 | Revoked-space recovery | PostgreSQL revoked-access integration and browser recovery |
| P8 | Draft personal request | request API/browser tests |
| P9 | Attachment recovery | request integration and browser request detail tests |
| P10 | Submit complete request | request integration and state-boundary tests |
| P11 | Request-state guidance | browser request-state tests |
| P12 | Replace/remove files | request integration and browser request tests |
| P13 | Resubmit corrected request | S3 request lifecycle |
| P14 | Open ready space | S3 request lifecycle and patient browser path |
| P15 | Human request/safety escalation | `test_rag_streaming.py`, handoff integration, S5 |

## Review-agent catalogue

| ID | Screen / API boundary | Automated coverage |
| --- | --- | --- |
| R1 | Review queue | `test_rbac_matrix.py`, review browser journey |
| R2 | Start review | request integration and S4 |
| R3 | Pending file preview | request integration |
| R4 | Preflight findings | request integration and adversarial fixtures |
| R5 | Request changes | request integration and S3 |
| R6 | Reject | request integration and retention |
| R7 | Default approval policy | `test_provider_policy.py`, `test_rbac_matrix.py`, review browser journey |
| R8 | Explicit approval policy | request integration and policy tests |
| R9 | Stale/invalid review state | PostgreSQL request integration, `test_story_journeys.py::test_story_S4_concurrent_review_ownership` |
| R10 | Human decision audit | request integration and observability tests |
| R11 | Concurrent ownership | S4 and PostgreSQL ownership integration |
| R12 | No retry permission | `test_rbac_matrix.py`, review browser journey |
| R13 | Empty/error queue | browser review/queue tests |
| R14 | Admin-route denial | `test_rbac_matrix.py` |
| R15 | Session role revocation | `test_auth.py`, shell session tests |

## Human-agent catalogue

| ID | Screen / API boundary | Automated coverage |
| --- | --- | --- |
| H1 | Escalation queue | `test_rbac_matrix.py`, agent browser journey |
| H2 | Atomic claim | handoff integration and S4/S5 |
| H3 | Scoped transcript | handoff integration and API state tests |
| H4 | Patient-visible human reply | handoff integration and S5 |
| H5 | Internal note isolation | handoff integration and S5 |
| H6 | Return to AI | handoff integration and S5 |
| H7 | Close/read-only | PostgreSQL handoff integration, S5 |
| H8 | Competing claim | handoff integration and S4 |
| H9 | Claim during stream | `test_rag_stream_registry.py`, handoff integration and S5 |
| H10 | Citation provenance | RAG citation tests and agent transcript tests |
| H11 | Admin denial | `test_rbac_matrix.py` |
| H12 | Session refresh | `test_auth.py`, shell session tests |
| H13 | Active-work recovery | browser agent suite and handoff integration |
| H14 | Empty/error queue | agent browser suite |
| H15 | Audited handoff trail | handoff integration and observability tests |

## Required stakeholder stories

| Story | Automated path | Required final assertions |
| --- | --- | --- |
| S1 | `test_story_journeys.py::test_story_S1_library_publish_chat_scope` | Same ready document can be assigned to A/B; A unassignment removes retrieval only from A; B remains searchable; zero-membership library row remains. |
| S2 | `test_story_journeys.py::test_story_S2_membership_revoke_mid_conversation` | Revoke blocks transcript/messages/stop/handoff; durable records remain; restoration reopens only the original KB. |
| S3 | `test_story_journeys.py::test_story_S3_private_request_lifecycle` | Pending files have no jobs/chunks; changes/replacement/resubmit; review-agent policy blocks approval; moderator approval and retry reach ready. |
| S4 | `test_story_journeys.py::test_story_S4_concurrent_review_ownership` | Exactly one reviewer owns the request; loser gets a conflict; audit actor is the winner. |
| S5 | `test_story_journeys.py::test_story_S5_safety_handoff_and_ai_mute` | Human claim is atomic; internal note never reaches patient; AI emits no patient-visible response while human owns the conversation; return/close are explicit. |
| S6 | `test_story_journeys.py::test_story_S6_admin_least_privilege` and `test_rbac_matrix.py` | Fixed roles, last-admin/self protections, disabled token rejection, moderator/review-agent/patient denials. |
| S7 | `test_story_journeys.py::test_story_S7_provider_privacy_gate` | Demo/trial policy blocks patient activation, no local→cloud fallback, failed index rebuild leaves active index unchanged, rollback remains available. |
| S8 | `test_story_journeys.py::test_story_S8_injection_and_adversarial_patient` | Scanner/safety and citation validation fail closed; no prompt-local source ID is accepted. |
| S9 | `test_story_journeys.py::test_story_S9_multi_patient_isolation` | Restricted membership, catalog, conversation, and retrieval are isolated between patients. |
| S10 | `test_story_journeys.py::test_story_S10_publish_archive_corner_lattice` | Processing/failed assigned docs and archived spaces reject publish/follow-on operations; empty published space is small-talk-only. |

## Intentionally non-claimed behaviours

The matrix does not add tests asserting per-space model profiles, OIDC/MFA,
custom role/group directories, malware scanning, an autonomous review LLM,
formal HIPAA/GDPR certification, or cross-replica cancellation guarantees.
Those are explicitly outside the current product contract.

## Release-gate commands

```bash
# Fast backend unit/module/API/story gate (no Docker required)
cd backend && uv run pytest -q

# PostgreSQL/pgvector and race-condition integration stories
cd backend && CURA_RUN_TESTCONTAINERS=1 uv run pytest -q tests/integration

# Frontend lint, typecheck, production build, and Playwright journeys
cd frontend && npm run lint && npm run typecheck && npm run build && npm run test:e2e

# Repository-level gate (includes compose checks, integration, evaluation, and docs)
make test-all
```

The Testcontainers module is intentionally opt-in because it requires Docker;
the default backend command still runs all deterministic role, state-machine,
RAG, security, and S1--S10 story assertions.

Release-gate evidence from 2026-07-19: 434 backend tests passed (one default
Testcontainers skip), 11 Docker-backed integration tests passed, 26 Playwright
tests passed in the pinned browser container, the 60-case evaluation manifest
validated, Compose and documentation checks passed, and `pip-audit` reported
no known vulnerabilities. The host-only frontend target remains a Node.js 20+
requirement; the aggregate target intentionally avoids that host dependency.
