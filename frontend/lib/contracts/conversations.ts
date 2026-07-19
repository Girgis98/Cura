import type { IsoDateTime, PaginatedResponse } from "@/lib/contracts/common";

export type ConversationState =
  | "AI_ACTIVE"
  | "ESCALATION_REQUESTED"
  | "HUMAN_QUEUED"
  | "HUMAN_ACTIVE"
  | "RETURN_TO_AI_REQUESTED"
  | "CLOSED";

export type MessageSenderType = "patient" | "assistant" | "agent" | "system";
export type MessageStatus = "pending" | "streaming" | "completed" | "cancelled" | "failed";
export type EvidenceLabel = "strong" | "limited" | "insufficient";
export type MessageResponseKind =
  | "provider_not_configured"
  | "provider_unavailable"
  | "safety_refusal"
  | "insufficient_evidence";

export interface ConversationAgent {
  id: string;
  display_name: string;
}

export interface Conversation {
  id: string;
  knowledge_base_id: string;
  state: ConversationState;
  assigned_agent: ConversationAgent | null;
  handoff_reason: string | null;
  safety_level: string | null;
  runtime_configuration_version: number | null;
  version: number;
  created_at: IsoDateTime;
  updated_at: IsoDateTime;
  closed_at: IsoDateTime | null;
}

export interface Citation {
  id: string;
  chunk_id: string;
  document_id: string;
  document_title: string;
  document_version: number;
  page_number: number | null;
  page_end: number | null;
  section_title: string | null;
  excerpt: string;
}

export interface SafetyOutcome {
  category: string | null;
  urgency: "none" | "routine" | "elevated" | "urgent" | "emergency";
  escalation_recommended: boolean;
  user_message: string | null;
}

export interface ConversationMessage {
  id: string;
  conversation_id: string;
  sender_type: MessageSenderType;
  sender_name: string | null;
  visibility?: "patient" | "internal";
  content: string;
  status: MessageStatus;
  citations: Citation[];
  evidence_label: EvidenceLabel | null;
  response_kind: MessageResponseKind | null;
  insufficient_evidence: boolean;
  safety: SafetyOutcome | null;
  provider: string | null;
  requested_model: string | null;
  actual_model: string | null;
  runtime_configuration_version: number | null;
  retrieval_index_version: number | null;
  trace_id: string | null;
  created_at: IsoDateTime;
}

export interface ConversationMessagesResponse extends PaginatedResponse<ConversationMessage> {
  conversation: Conversation;
}

export interface ConversationResponse {
  conversation: Conversation;
}

export interface ConversationListResponse {
  items: Conversation[];
}

export interface HandoffEvent {
  id: string;
  conversation_id: string;
  previous_state: ConversationState | null;
  new_state: ConversationState;
  actor_id: string | null;
  actor_type: "patient" | "agent" | "moderator" | "review_agent" | "admin" | "system";
  reason: string | null;
  version: number;
  created_at: IsoDateTime;
}

export interface ConversationWithEventResponse {
  conversation: Conversation;
  handoff_event: HandoffEvent;
}

export interface AgentQueueItem {
  conversation: Conversation;
  user_display_name: string;
  waiting_since: IsoDateTime;
  last_message_preview: string | null;
  risk_category: string | null;
}

export type AgentQueueResponse = PaginatedResponse<AgentQueueItem>;

/**
 * The stream emits durable message fields directly. The final message is
 * fetched after completion, so the stream never needs extra source metadata.
 */
export interface ChatStreamMessage {
  id: string;
  conversation_id: string;
  sender_type: MessageSenderType;
  content: string;
  status: MessageStatus;
  evidence_label: EvidenceLabel | null;
  response_kind: MessageResponseKind | null;
  insufficient_evidence: boolean;
  safety_category: string | null;
  escalation_recommended: boolean;
  runtime_configuration_version: number | null;
  retrieval_index_version: number | null;
  trace_id: string | null;
  created_at: IsoDateTime | null;
}

export interface ChatStreamSafetyCompleted {
  category: string | null;
  urgency: SafetyOutcome["urgency"];
  escalation_recommended: boolean;
  emergency: boolean;
}

export type ConversationIntent =
  | "greeting"
  | "goodbye"
  | "gratitude"
  | "capabilities"
  | "acknowledgement"
  | "knowledge_query";

export interface ChatStreamIntentCompleted {
  category: ConversationIntent;
}

export interface ChatStreamRetrievalStarted {
  query_rewritten: boolean;
}

export interface ChatStreamRetrievalCompleted {
  candidate_count: number;
  context_source_count: number;
  context_source_minimum: number;
  context_source_maximum: number;
  dense_enabled: boolean;
  reranking_skipped: boolean;
  retrieval_index_version: number | null;
}

export interface ChatStreamTokenDelta {
  message_id: string;
  delta: string;
}

export interface ChatStreamCitation extends Omit<Citation, "document_id"> {
  message_id: string;
}

export interface ChatStreamHandoffState {
  conversation_id: string;
  state: ConversationState;
  reason: string | null;
  version: number;
}

export interface ChatStreamError {
  code: string;
  message: string;
  retryable?: boolean;
  request_id?: string | null;
}

export type ChatStreamEvent =
  | { event: "message.accepted"; data: ChatStreamMessage }
  | { event: "safety.completed"; data: ChatStreamSafetyCompleted }
  | { event: "intent.completed"; data: ChatStreamIntentCompleted }
  | { event: "retrieval.started"; data: ChatStreamRetrievalStarted }
  | { event: "retrieval.completed"; data: ChatStreamRetrievalCompleted }
  | { event: "message.started"; data: ChatStreamMessage }
  | { event: "token.delta"; data: ChatStreamTokenDelta }
  | { event: "citation"; data: ChatStreamCitation }
  | { event: "message.completed"; data: ChatStreamMessage }
  | { event: "handoff.requested"; data: ChatStreamHandoffState }
  | { event: "handoff.continued_with_ai"; data: ChatStreamHandoffState }
  | { event: "human.awaiting_reply"; data: ChatStreamHandoffState }
  | { event: "error"; data: ChatStreamError };
