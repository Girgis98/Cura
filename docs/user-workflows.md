# Role-based user workflows

This guide defines the product use cases for every Cura role and links each
step to the local demo screen that implements it. The URLs use the Compose
default host (`http://localhost:3000`); substitute the deployed frontend host
in another environment. Route guards improve the browser experience, while
FastAPI is the authorization boundary for every operation.

## Patient

### Ask a question from one approved knowledge space

1. Sign in at [Login](http://localhost:3000/login) with the synthetic patient account.
2. Open [Knowledge spaces](http://localhost:3000/knowledge-bases), choose a published space, and select **Start new conversation**.
3. Cura opens [Chat](http://localhost:3000/chat) with that exact space selected. Ask a general-information question; the response either streams with validated citations and evidence strength or abstains/escalates.
4. Return to [Chat](http://localhost:3000/chat) to continue that conversation. To use another space, return to [Knowledge spaces](http://localhost:3000/knowledge-bases) and start a separate conversation; prior transcripts remain separate.

### Request a private knowledge space

1. Open [Request a space](http://localhost:3000/knowledge-base-requests).
2. Save a draft, attach supported documents, then submit the request for review.
3. Revisit the same screen to see review feedback and processing status. Attachments remain private and are not indexed until a reviewer approves them.

### Ask for a person when AI is unsuitable

1. In [Chat](http://localhost:3000/chat), use **Talk to a representative** or describe a safety-sensitive issue.
2. Cura shows the safety/handoff status and stops substantive AI advice while human ownership is active.
3. Read the representative's reply in the same conversation. The agent may explicitly return the conversation to AI when appropriate.

## Human agent

### Claim and resolve an escalation

1. Sign in as an agent, which opens the [Escalation console](http://localhost:3000/agent).
2. Select a queued conversation and inspect the permitted transcript, safety context, and source information.
3. Select **Claim conversation**. The server performs an atomic claim; only the assigned agent can continue.
4. Send a patient-visible reply and, if useful, record an internal note. Then use **Return to AI** or **Close conversation**.

## Moderator

### Curate and publish a staff knowledge space

1. Sign in as a moderator to open [Knowledge administration](http://localhost:3000/admin/knowledge-base).
2. Create a draft space, choose its chunk window, overlap ratio, and retrieval settings, then upload source documents.
3. Inspect ingestion status, extracted/chunk previews, and the retrieval test. Publish only after the documents are ready.

### Review a patient-requested space

1. Open the [Review queue](http://localhost:3000/review).
2. Start validation, preview the parsed pending files, and inspect automated validation and event history.
3. Approve to queue indexing, request changes with feedback, or reject with a reason. Approval is server-audited and creates the space only after the review policy permits it.

## Review agent

### Perform delegated review without unilateral approval

1. Sign in as a review agent, which opens the [Review queue](http://localhost:3000/review).
2. Inspect a submitted request, validate files, and review the parsed preview and safety/injection signals.
3. Request changes or reject with an auditable reason. By default the screen does not offer approval; an administrator must explicitly enable review-agent approval for the deployment before that capability appears.

## Administrator

### Activate a governed model configuration

1. Sign in to the [Admin overview](http://localhost:3000/admin).
2. Open [AI setup](http://localhost:3000/admin/setup/providers), create and test a provider connection, discover/validate models, and create separate generation and embedding profiles.
3. Review privacy implications, validate the runtime configuration, and activate an immutable configuration version. Use configuration history to roll back when necessary.
4. If embeddings change, use the embedding-index lifecycle on the same screen to rebuild and validate a new index before activation.

### Operate across safety, content, and escalation boundaries

1. Use [Knowledge administration](http://localhost:3000/admin/knowledge-base) to manage staff-owned sources and [Review queue](http://localhost:3000/review) to review patient requests.
2. Use the [Escalation console](http://localhost:3000/agent) to supervise or take ownership of queued conversations.
3. Each screen shows only actions permitted for the signed-in role; API authorization and audits remain authoritative even when a route is opened directly.

## Screen and authorization matrix

| Screen | Route | Patient | Agent | Moderator | Review agent | Administrator |
| --- | --- | :---: | :---: | :---: | :---: | :---: |
| Login | [`/login`](http://localhost:3000/login) | ✓ | ✓ | ✓ | ✓ | ✓ |
| Chat | [`/chat`](http://localhost:3000/chat) | ✓ | — | — | — | — |
| Knowledge spaces | [`/knowledge-bases`](http://localhost:3000/knowledge-bases) | ✓ | — | — | — | — |
| Request a space | [`/knowledge-base-requests`](http://localhost:3000/knowledge-base-requests) | ✓ | — | — | — | — |
| Escalation console | [`/agent`](http://localhost:3000/agent) | — | ✓ | — | — | ✓ |
| Knowledge administration | [`/admin/knowledge-base`](http://localhost:3000/admin/knowledge-base) | — | — | ✓ | — | ✓ |
| Review queue | [`/review`](http://localhost:3000/review) | — | — | ✓ | ✓ | ✓ |
| Provider setup | [`/admin/setup/providers`](http://localhost:3000/admin/setup/providers) | — | — | — | — | ✓ |

The matrix documents UI access; it is not a substitute for the API RBAC
checks. A direct URL must never grant an unlisted action.
