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

An anti-abuse escalation gate decides handoff before the temporary LLM intent
router runs. Immediate urgency (self-harm, violence, emergency symptoms) always
hands off, even when the same message includes injection phrasing. A clear,
primary request to speak with a human representative also hands off when it is
short or leads the turn and is not mixed with jailbreak signals. Prompt
injection alone, and muddy human-request/exploit blends, are rejected without
opening a queue slot. Other deterministic safety blocks (diagnosis, dosing,
records, vulnerable populations), blocked model output, and operational
failures can still request the handoff. Missing knowledge-base evidence abstains
without escalating. Urgent risk receives the emergency-oriented response
immediately; it does not wait for an agent queue.

The handoff operation is intentionally an application-owned, policy-gated
"human intervention" typed action/tool boundary rather than a general model
tool. Deterministic safety checks and clear patient requests may invoke it,
and the database state machine performs the transition. A generation model
may label ``urgent_handoff`` for observability, but has no authority to open
the handoff gate, call arbitrary tools, claim a conversation, choose an agent,
or override ownership.

## Ownership guarantees

- Patient messages invoke the AI while the conversation is `AI_ACTIVE`.
- While a handoff is still unclaimed (`ESCALATION_REQUESTED` or `HUMAN_QUEUED`), the patient may dismiss it and continue with the AI: either by calling `POST /conversations/{id}/handoff/continue-with-ai`, or by sending another chat message (implicit continue).
- A queue claim is a conditional SQL update that requires `HUMAN_QUEUED`, no assigned agent, and the expected optimistic-lock version. Exactly one agent wins.
- A claim and every handoff transition are durable audit events with actor, reason, request ID, trace ID, previous/new state, and version.
- Claiming or requesting handoff cancels active in-process AI streams promptly. Database state remains the final authority if cancellation races a provider stream.
- While `HUMAN_ACTIVE`, only the assigned agent can post a patient-visible reply or an internal note. AI generation is blocked until the agent returns ownership.
- Returning to AI after a claim is explicit. The assigned agent transitions through `RETURN_TO_AI_REQUESTED`, refreshes a bounded patient-visible summary, clears ownership, and records the resume event.
- Closing is explicit and makes the conversation read-only unless a future explicit reopen operation is introduced.

Insufficient knowledge-base evidence is a soft abstention: the assistant explains that it cannot answer from the selected sources and stays `AI_ACTIVE`. Immediate urgency, clear human-agent requests, other deterministic safety blocks, blocked model output, and provider failures escalate to a human queue. Prompt-injection attempts and ambiguous “human” mentions buried in exploit dumps are rejected without opening a queue slot, so attackers cannot flood representatives.

## API ownership flow

The patient creates a conversation and streams a message through the `/api/v1/conversations` routes. `POST /api/v1/conversations/{id}/handoff/request` places it in the queue. Agents use `/api/v1/agent/queue`, then claim, reply, add internal notes, return to AI, or close through `/api/v1/agent/conversations/{id}/…` routes. Route and service-layer RBAC both enforce role and ownership checks.

The queue transcript preserves patient-visible history, safety events, ownership changes, and citations. Internal notes remain unavailable to patients and are not included in AI prompt context.
