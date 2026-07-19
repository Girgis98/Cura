# RAG design

## Boundary and ownership

The chat workflow uses LangChain prompt/runnable composition and provider abstractions. PostgreSQL remains authoritative for messages, chunks, retrieval-index versions, citation rows, ownership, and audits. A model is never authorized to change handoff state, provider privacy policy, credentials, or database records.

## Ingestion and provenance

Supported uploads are PDF, DOCX, Markdown, HTML, and TXT. PDF extraction retains Markdown for structure-aware chunking and page-level provenance. Every chunk keeps the document/version, checksum, parser metadata, page range, heading/section, token count, and active embedding-index version.

Staff-space uploads perform MIME/extension/size validation and whole-file
SHA-256 duplicate checking, store the document privately, then the worker
parses, normalizes, scans untrusted text for prompt-injection patterns,
chunks, and indexes it. The database enforces one active document row per
checksum, so duplicate uploads return `409` before a second ingestion job,
parse, embedding, or retrieval-index entry can be created. The same rule
applies to pending review attachments; once a source exists, spaces reuse its
membership rather than re-uploading it.
Patient-request uploads are a separate `PENDING_REVIEW` path: they have no
space, job, chunks, or embeddings until an authorized approval atomically
associates them with a processing space. Failed jobs retain a diagnostic
status; they are not silently marked ready.

## Retrieval

For a knowledge question, the workflow performs:

```text
deterministic safety pre-check
  -> compact contextual rewrite
  -> bounded LLM query decomposition (semantic + exact search phrases)
  -> pgvector dense retrieval + PostgreSQL lexical FTS for each phrase
  -> per-query reciprocal rank fusion and summed multi-query RRF
  -> checksum/fuzzy/section-aware deduplication
  -> optional reranking when configured
  -> bounded, untrusted evidence prompt
  -> structured generation
  -> citation and output-safety validation
```

Dense and lexical ranks are not added directly. They are fused with Reciprocal Rank Fusion:

```text
RRF(d) = sum(1 / (k + rank_i(d)))
```

The default starting constant is 60. Exact lexical matches remain valuable for rare terminology, names, codes, and numerical details. Reranking is optional: its outage preserves the RRF ordering and records that it was skipped.

The chat path first asks the configured generation model for 1–6 short search
phrases. The planner receives no retrieved evidence and is not authoritative;
malformed output or a provider failure falls back to the deterministic
contextual rewrite. Each phrase requests up to 20 dense and 20 lexical
candidates, fuses them with RRF, and the resulting lists are merged by summed
RRF score before checksum/fuzzy/section-aware deduplication. At most 15 merged
candidates are optionally reranked. The final generation prompt receives at most 6 validated source chunks. Its
configured budget is clamped to a minimum of 3 whenever at least three usable
chunks exist; if retrieval produces only one or two usable chunks, only those
real chunks are supplied. No placeholder evidence is created to meet the
minimum. The `retrieval.completed` event reports both the ranked candidate
count, the planner `query_count`, and the final `context_source_count` supplied
to the model. The final answer prompt still receives the original user
question, bounded conversation history, and summary; decomposed phrases are
used only for retrieval.

Provider token streams are parsed as structured JSON server-side. To keep raw
JSON and uncited claims out of the browser, the backend releases only complete
citation-bounded answer sentences while generation is in progress. The web
client yields between SSE frames so each released sentence can be painted
immediately instead of React batching the entire stream into one update.

Every chat retrieval scope contains the conversation's one persisted
knowledge-base ID. PostgreSQL joins the space record and admits only published
spaces, so a user-controlled frontend filter cannot retrieve content from a
different request, space, or historic conversation.

## Grounding and citations

The context formatter assigns only prompt-local IDs (`S1`, `S2`, …). The model must return structured JSON and may cite only those IDs. Backend validation rejects unknown IDs, deduplicates citations, requires citations for non-abstaining factual answers, and snapshots the cited chunk/title/page/section/excerpt for presentation. The model is never trusted to invent filenames, URLs, or page numbers.

Clear conversational messages are classified by the active generation LLM
before retrieval (temporary stand-in for a dedicated routing model). The model
returns one of four allowlisted lanes:

- `soft_prompt` — greetings, thanks, capability questions, and other harmless
  general soft prompts are answered directly by the LLM without retrieval
- `knowledge_query` — medical or health-information questions continue into RAG
- `reject` — off-topic, abusive, or instruction-override prompts receive a
  server-owned scope rejection that explains what Cura can help with
- `urgent_handoff` — observational only for clear immediate-danger or human
  representative requests; the deterministic escalation gate remains the only
  authority that can open a handoff

Soft and reject replies remain in `AI_ACTIVE` and do not receive an evidence
label. Ambiguous or health-related messages, and any classification failure,
remain knowledge queries; a message such as `Hi, what are the warning signs of
pneumonia?` is therefore retrieved normally. Prompt-injection attempts are
audited and rejected without creating a representative queue item unless a
true immediate-danger category is also present.

For knowledge queries, insufficient evidence is not a simple retrieval-count threshold. The server uses the `Insufficient` label when there are no candidates, the answer is explicitly unanswerable, sources materially conflict, or citations remain invalid after one controlled repair. Soft abstentions stay in `AI_ACTIVE` so the patient can rephrase or continue; they do not auto-request a representative. Output safety blocks and provider failures still escalate. A cited tentative answer is softened into `Limited` rather than discarded, unless it is an explicit abstention or the citations are invalid. A single usable, validly cited source is `Limited`; limited answers include a clear uncertainty note and offer a healthcare-representative conversation. Multiple independent or jointly dense/lexical-supported valid citations are `Strong`. The UI presents these labels instead of an uncalibrated model-generated confidence percentage.

## Memory and prompt safety

Only a bounded recent patient-visible history and a progressive conversation
summary are supplied to generation. When the selected model context budget would
be exceeded, older turns are summarized before the request is sent; recent turns
remain verbatim. Internal human-agent notes, provider credentials, audit
metadata, and fully summarized historic transcripts are excluded from the live
prompt (raw messages remain stored for audit). User text and retrieved documents
are explicitly delimited as untrusted data. Prompt injection scanning is a
defense-in-depth signal; server-side RBAC, output validation, citation
validation, and restricted text-only model actions remain enforcement points.

## Embeddings

The default local model is `Alibaba-NLP/gte-Qwen2-1.5B-instruct`. Native
Sentence Transformers uses the model's server-owned query prompt for queries
and unprompted documents; Infinity v2's native root-level embedding endpoint
is an equivalent dedicated-service option. Cura defaults to an 8,192-token input
ceiling, configurable up to the model window. Provider/model/revision,
dimension, normalization, prefixes, and the input ceiling are tracked through
the embedding-index lifecycle, so changing any of them triggers reindexing
rather than mixing vectors.
