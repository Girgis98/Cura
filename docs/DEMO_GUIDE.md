# Demonstration guide

Approximate time: 5–10 minutes after the stack is healthy.

> Cura provides general information from its configured knowledge base. It is
> not a diagnostic, prescribing, emergency, or regulatory-compliant healthcare
> system. Use only synthetic demo data.

## Before you start

1. Copy `.env.example` to `.env` if you need overrides, then run `make deploy`
   or `docker compose up --build`.
2. Wait until http://localhost:8000/health/ready succeeds and open
   http://localhost:3000.
3. Use the development-only demo accounts from the root README (seeded when
   `CURA_ENVIRONMENT=development` and `CURA_SEED_DEMO_USERS=true`).

## Walkthrough

1. **Sign in as administrator** and open **Admin → Provider setup**.
   Configure an approved local or cloud connection, assign generation and
   embedding profiles, complete the privacy acknowledgement, and activate the
   runtime. Until a runtime is active, patient knowledge questions show
   **Assistant not ready**.
2. **Open Admin → Knowledge base**. Create a space, upload one or more synthetic
   guides from `evaluation/knowledge_base/`, wait until documents are ready,
   then publish the space. Optionally run the space-scoped retrieval test.
3. **Sign in as the patient**. Choose the published space (this starts a
   conversation permanently bound to that space). Ask a question covered by
   the uploaded guide. Confirm the SSE answer, evidence label, and expandable
   citations.
4. **Ask a contextual follow-up** in the same conversation to show multi-turn
   memory.
5. **Ask an unsupported or risky question**, or request a human representative.
   Confirm abstention or safety messaging and that a handoff is queued rather
   than fabricated.
6. **Sign in as the agent** in a second browser session. Open **Agent**, claim
   the conversation, send a patient-visible reply (and optionally a private
   note), then return ownership to the AI. AI generation stays blocked while
   `HUMAN_ACTIVE`.
7. **As the patient**, continue the conversation and confirm the AI resumes
   with preserved history.
8. **Optional:** inspect `/metrics`, the observability overlay, **Admin → Audit
   logs**, or **Admin → LLM playground** (raw model stream without patient RAG).

## Synthetic sources

Versioned demo content lives under `evaluation/knowledge_base/`. Larger PDFs
under `data/sample_docs/` are local fixtures and are gitignored; they are not
required for the portable evaluator path.
