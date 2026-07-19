import type { IsoDateTime } from "@/lib/contracts/common";

export interface PlaygroundConversation {
  id: string;
  conversation_type: string;
  state: string;
  system_prompt: string | null;
  memory_summary: string | null;
  memory_summary_version: number;
  memory_summarized_through_message_id: string | null;
  provider_connection_id: string | null;
  provider_model_id: string | null;
  version: number;
  created_at: IsoDateTime | null;
  updated_at: IsoDateTime | null;
}

export interface PlaygroundMessage {
  id: string;
  conversation_id: string;
  sender_type: string;
  content: string;
  status: string;
  provider: string | null;
  requested_model: string | null;
  actual_model: string | null;
  created_at: IsoDateTime | null;
}

export interface PlaygroundRequestContext {
  messages: Array<{ role: string; content: string }>;
  estimated_input_tokens: number;
  context_window_tokens: number;
  reserved_output_tokens: number;
  summarization_performed: boolean;
  summarized_message_count: number;
  conversation_summary: string | null;
  tokens_are_estimated: boolean;
  context_utilization: number;
  summary_version: number;
  included_message_count: number;
  raw_message_count: number;
  context_window_source: string;
}

export interface PlaygroundConversationResponse {
  conversation: PlaygroundConversation;
}

export interface PlaygroundMessagesResponse {
  conversation: PlaygroundConversation;
  items: PlaygroundMessage[];
}

export interface PlaygroundPreviewResponse {
  conversation: PlaygroundConversation;
  request_context: PlaygroundRequestContext;
}
