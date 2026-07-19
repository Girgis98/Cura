# Conversation memory and Admin LLM Playground

## Previous patient-conversation memory behavior

Before this change, patient chat used a hard-coded recent window:

1. Load the last 8 patient-visible messages.
2. Truncate each to 1,200 characters.
3. Embed that list as JSON text inside a single system prompt, together with a
   truncated `summary_json` dump.
4. Send exactly one system message and one human message to the provider.

`summary_json` was updated after each turn by overwriting a few string fields
(`user_goal`, `questions_answered`, …). It was **not** an LLM-generated
cumulative memory, and it was not token-budgeted against the selected model’s
context window. `ProviderModel.context_window` was discovered for admin UI use
but never consulted at generation time. Concurrent summary writes were not
locked.

## Gaps identified

- No structured multi-turn `user`/`assistant` history for the provider.
- No pre-request token-budget check against the model context window.
- No progressive LLM summarization when history grew.
- No durable cumulative text summary with a “summarized through” pointer.
- No conversation-type discrimination for admin evaluation sessions.
- No admin surface for testing the raw configured LLM.

## Shared memory architecture

`ConversationMemoryManager` (`backend/app/conversations/memory.py`) is the
single history-management component used by:

- Patient RAG generation (`backend/app/rag/workflow.py`)
- Admin LLM playground (`backend/app/conversations/playground.py`)

Before each model call it:

1. Resolves the model context window (provider metadata, else configured fallback).
2. Estimates tokens for system prompt, optional summary, recent turns, and the
   new user message, plus reserved output tokens.
3. If utilization would exceed `context_usage_threshold`, summarizes the oldest
   eligible unsummarized turns with a structured factual-memory prompt.
4. Stores the cumulative summary and advances
   `memory_summarized_through_message_id` so the same turns are not summarized
   twice.
5. Returns structured messages:

```text
system prompt
→ cumulative summary (system), when present
→ recent verbatim user/assistant turns
→ latest user message
```

History and summarization always use the finalized texts shown in the UI:

- completed user/agent messages
- completed assistant replies after application cleaning

Raw provider JSON, citation-schema scaffolding, streaming/pending rows, and
failed generations are excluded. If an assistant row still contains grounded
JSON, memory extracts the `answer` field before packing or summarizing.

## Configuration defaults

| Setting | Env var | Default |
| --- | --- | --- |
| enabled | `CURA_CONVERSATION_MEMORY_ENABLED` | `true` |
| context usage threshold | `CURA_CONVERSATION_MEMORY_CONTEXT_USAGE_THRESHOLD` | `0.85` |
| reserved output tokens | `CURA_CONVERSATION_MEMORY_RESERVED_OUTPUT_TOKENS` | `2048` |
| minimum recent messages | `CURA_CONVERSATION_MEMORY_MINIMUM_RECENT_MESSAGES_TO_KEEP` | `6` |
| summary max tokens | `CURA_CONVERSATION_MEMORY_SUMMARY_MAX_TOKENS` | `1500` |
| fallback context window | `CURA_CONVERSATION_MEMORY_FALLBACK_CONTEXT_WINDOW` | `8192` |

## Database migration

`backend/alembic/versions/0008_conversation_memory.py` adds:

- `conversation_type` (`patient` | `admin_playground`)
- nullable `knowledge_base_id` (playground only)
- `system_prompt`, `memory_summary`, `memory_summarized_through_message_id`,
  `memory_summary_version`
- optional `provider_connection_id` / `provider_model_id` for playground

## Admin playground

UI: `/admin/playground` (admin-only)

API prefix: `/api/v1/admin/playground`

The playground skips RAG, patient safety/RAG orchestration prompts, and
structured JSON answer constraints. Provider privacy policy and platform safety
still apply (`DataUse.SYNTHETIC_DEMO`).

## Example memory stages

### Short conversation (no summarization)

```text
system: <system prompt>
user: Hello
assistant: Hi there
user: How are you?
```

### First summarization

Oldest eligible turns are compressed; recent turns stay verbatim:

```text
system: <system prompt>
system: Summary of the earlier conversation:\n<summary v1>
user: <recent>
assistant: <recent>
user: <latest>
```

### Recursive summarization

When the budget is exceeded again, the previous summary plus the next oldest
batch become summary v2, and the pointer advances. Recent turns remain verbatim.
