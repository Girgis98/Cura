# Conversation memory and Admin LLM playground

Cura uses a shared, token-aware conversation memory service for patient chat
and the administrator LLM playground. Memory is application-owned: the model
never decides what is retained, summarized, or excluded.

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

## Persistence

Migration `backend/alembic/versions/0008_conversation_memory.py` adds:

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
