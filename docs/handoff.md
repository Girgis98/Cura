# Human handoff

Human ownership is a persisted conversation state machine, not an instruction in a model prompt:

```text
AI_ACTIVE
  -> ESCALATION_REQUESTED
  -> HUMAN_QUEUED
  -> HUMAN_ACTIVE
  -> RETURN_TO_AI_REQUESTED
  -> AI_ACTIVE

any state -> CLOSED
```

Safety rules, unsupported evidence, a direct request for a person, and operational failures can request the handoff. Urgent risk receives the emergency-oriented response immediately; it does not wait for an agent queue.

The handoff operation is intentionally an application-owned, policy-gated
"human intervention" typed action/tool boundary rather than a general model
tool. Deterministic safety checks and explicit patient requests may invoke it,
and the database state machine performs the transition. A generation model
may recommend escalation, but has no authority to call arbitrary tools, claim
a conversation, choose an agent, or override ownership.

## Ownership guarantees

- Patient messages can invoke the AI only while the conversation is `AI_ACTIVE`.
- A queue claim is a conditional SQL update that requires `HUMAN_QUEUED`, no assigned agent, and the expected optimistic-lock version. Exactly one agent wins.
- A claim and every handoff transition are durable audit events with actor, reason, request ID, trace ID, previous/new state, and version.
- Claiming or requesting handoff cancels active in-process AI streams promptly. Database state remains the final authority if cancellation races a provider stream.
- While `HUMAN_ACTIVE`, only the assigned agent can post a patient-visible reply or an internal note. AI generation is blocked.
- Returning to AI is explicit. The assigned agent transitions through `RETURN_TO_AI_REQUESTED`, refreshes a bounded patient-visible summary, clears ownership, and records the resume event.
- Closing is explicit and makes the conversation read-only unless a future explicit reopen operation is introduced.

## API ownership flow

The patient creates a conversation and streams a message through the `/api/v1/conversations` routes. `POST /api/v1/conversations/{id}/handoff/request` places it in the queue. Agents use `/api/v1/agent/queue`, then claim, reply, add internal notes, return to AI, or close through `/api/v1/agent/conversations/{id}/…` routes. Route and service-layer RBAC both enforce role and ownership checks.

The queue transcript preserves patient-visible history, safety events, ownership changes, and citations. Internal notes remain unavailable to patients and are not included in AI prompt context.
