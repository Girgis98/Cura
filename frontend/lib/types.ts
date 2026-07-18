export type IsoDateTime = string;

export type UserRole = "patient" | "agent" | "moderator" | "review_agent" | "admin";
export type UserStatus = "active" | "disabled";

export interface PublicUser {
  id: string;
  email: string;
  display_name: string;
  role: UserRole;
  status: UserStatus;
  created_at: IsoDateTime;
}

export interface LoginResult {
  access_token: string;
  token_type: "bearer";
  expires_in: number;
  user: PublicUser;
}

export interface PaginatedResponse<T> {
  items: T[];
  next_cursor: string | null;
}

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
 * The stream intentionally emits durable message fields directly rather than
 * a wrapper object. Citations and the full public message are retrieved again
 * after completion, so the SSE payload never needs to disclose extra source
 * metadata such as a document id.
 */
export interface ChatStreamMessage {
  id: string;
  conversation_id: string;
  sender_type: MessageSenderType;
  content: string;
  status: MessageStatus;
  evidence_label: EvidenceLabel | null;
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

export interface ChatStreamRetrievalStarted {
  query_rewritten: boolean;
}

export interface ChatStreamRetrievalCompleted {
  candidate_count: number;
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
  | { event: "retrieval.started"; data: ChatStreamRetrievalStarted }
  | { event: "retrieval.completed"; data: ChatStreamRetrievalCompleted }
  | { event: "message.started"; data: ChatStreamMessage }
  | { event: "token.delta"; data: ChatStreamTokenDelta }
  | { event: "citation"; data: ChatStreamCitation }
  | { event: "message.completed"; data: ChatStreamMessage }
  | { event: "handoff.requested"; data: ChatStreamHandoffState }
  | { event: "human.awaiting_reply"; data: ChatStreamHandoffState }
  | { event: "error"; data: ChatStreamError };

export type DocumentStatus =
  | "pending_review"
  | "queued"
  | "processing"
  | "ready"
  | "failed"
  | "disabled"
  | "deleted";

export interface KnowledgeDocument {
  id: string;
  knowledge_base_id: string | null;
  title: string;
  filename: string;
  version: number;
  checksum: string;
  status: DocumentStatus;
  mime_type: string;
  page_count: number | null;
  chunk_count: number | null;
  parser_name: string | null;
  embedding_index_version: number | null;
  indexed_at: IsoDateTime | null;
  failure_reason: string | null;
  created_at: IsoDateTime;
}

export interface DocumentResponse {
  document: KnowledgeDocument;
}

export type DocumentListResponse = PaginatedResponse<KnowledgeDocument>;

export interface DocumentChunkPreview {
  id: string;
  page_number: number | null;
  page_end: number | null;
  section_title: string | null;
  chunk_index: number;
  content: string;
  token_count: number;
}

export interface DocumentPreview {
  document: KnowledgeDocument;
  extracted_text: string;
  chunks: DocumentChunkPreview[];
}

export interface RetrievalTestResult {
  chunk_id: string;
  rank: number;
  document_title: string;
  document_version: number;
  page_number: number | null;
  section_title: string | null;
  excerpt: string;
  dense_rank: number | null;
  lexical_rank: number | null;
  reranker_rank: number | null;
}

export interface RetrievalTestResponse {
  items: RetrievalTestResult[];
  index_version: number | null;
}

export type KnowledgeBaseVisibility = "public" | "restricted" | "private";
export type KnowledgeBaseStatus = "draft" | "processing" | "published" | "archived";
export type KnowledgeBaseRequestState =
  | "draft"
  | "submitted"
  | "under_review"
  | "changes_requested"
  | "approved"
  | "processing"
  | "ready"
  | "rejected"
  | "processing_failed"
  | "archived";

export interface SpaceIngestionSettings {
  chunk_size_tokens: number;
  chunk_overlap_tokens: number;
  minimum_chunk_tokens: number;
}

export interface SpaceRetrievalSettings {
  dense_top_k: number;
  lexical_top_k: number;
  result_limit: number;
}

export interface KnowledgeBase {
  id: string;
  name: string;
  description: string;
  visibility: KnowledgeBaseVisibility;
  status: KnowledgeBaseStatus;
  owner_id: string | null;
  ingestion_settings: SpaceIngestionSettings;
  retrieval_settings: SpaceRetrievalSettings;
  published_at: IsoDateTime | null;
  created_at: IsoDateTime;
  updated_at: IsoDateTime;
}

export interface KnowledgeBaseResponse {
  knowledge_base: KnowledgeBase;
}

export interface KnowledgeBaseListResponse {
  items: KnowledgeBase[];
}

export interface KnowledgeBaseMembership {
  id: string;
  user_id: string;
  email: string;
  display_name: string;
  created_by: string | null;
  created_at: IsoDateTime;
}

export interface KnowledgeBaseMembershipListResponse {
  items: KnowledgeBaseMembership[];
}

export interface PendingRequestDocument {
  id: string;
  title: string;
  filename: string;
  mime_type: string;
  checksum: string;
  status: DocumentStatus;
  injection_risk_score: number;
  failure_reason: string | null;
  created_at: IsoDateTime;
}

export interface PendingRequestDocumentPreview {
  document: PendingRequestDocument;
  extracted_text: string;
  page_count: number;
  parser_name: string;
  parser_version: string | null;
}

export interface KnowledgeBaseRequestEvent {
  id: string;
  previous_state: KnowledgeBaseRequestState | null;
  new_state: KnowledgeBaseRequestState;
  actor_type: string;
  reason: string | null;
  created_at: IsoDateTime;
}

export interface KnowledgeBaseRequest {
  id: string;
  name: string;
  description: string;
  requested_visibility: KnowledgeBaseVisibility;
  state: KnowledgeBaseRequestState;
  requester_id: string;
  reviewer_id: string | null;
  review_reason: string | null;
  knowledge_base_id: string | null;
  validation: Record<string, unknown>;
  submitted_at: IsoDateTime | null;
  reviewed_at: IsoDateTime | null;
  created_at: IsoDateTime;
  updated_at: IsoDateTime;
}

export interface KnowledgeBaseRequestDetail extends KnowledgeBaseRequest {
  documents: PendingRequestDocument[];
  events: KnowledgeBaseRequestEvent[];
}

export interface KnowledgeBaseRequestResponse {
  request: KnowledgeBaseRequestDetail;
}

export interface KnowledgeBaseRequestListResponse {
  items: KnowledgeBaseRequest[];
}

export interface KnowledgeBaseReviewCapabilities {
  can_approve: boolean;
  can_retry_processing: boolean;
}

export interface AuditEvent {
  id: string;
  actor_id: string | null;
  action: string;
  resource_type: string;
  resource_id: string | null;
  request_id: string | null;
  trace_id: string | null;
  metadata: Record<string, unknown>;
  created_at: IsoDateTime;
}

export interface AuditEventListResponse {
  items: AuditEvent[];
}

export interface UserListResponse {
  items: PublicUser[];
}

export interface UserResponse {
  user: PublicUser;
}

export type DeploymentMode = "local" | "cloud" | "hybrid";
export type SensitiveDataPolicy =
  | "approved"
  | "deidentified_only"
  | "demo_only"
  | "blocked"
  | "unreviewed";
export type AccessTier =
  | "local"
  | "permanent_free"
  | "free_tier"
  | "trial_credit"
  | "paid"
  | "unknown";
export type ProviderRole =
  | "generation"
  | "embeddings"
  | "reranking"
  | "safety_classifier"
  | "query_rewrite"
  | "conversation_summary";

export interface ModelCapabilities {
  chat: boolean | null;
  streaming: boolean | null;
  embeddings: boolean | null;
  reranking: boolean | null;
  structured_output: boolean | null;
  tool_calling: boolean | null;
  vision: boolean | null;
  context_window: number | null;
  max_output_tokens: number | null;
  embedding_dimensions: number | null;
  input_cost_per_million: number | null;
  output_cost_per_million: number | null;
  capability_source: string;
  last_verified_at: IsoDateTime | null;
}

export interface ProviderFormField {
  key: string;
  label: string;
  type: string;
  required: boolean;
  help_text: string | null;
  secret: boolean;
  default_value: string | number | boolean | null;
}

export interface ProviderCatalogEntry {
  provider_type: string;
  display_name: string;
  deployment_modes: DeploymentMode[];
  access_tier: AccessTier;
  sensitive_data_policy: SensitiveDataPolicy;
  roles: ProviderRole[];
  connection_fields: ProviderFormField[];
}

export interface ProviderModel {
  id: string;
  provider_model_id: string;
  display_name: string;
  capabilities: ModelCapabilities;
  context_window: number | null;
  embedding_dimensions: number | null;
  pricing: Record<string, unknown>;
  last_validated_at: IsoDateTime | null;
  status: string;
}

export interface ProviderConnection {
  id: string;
  name: string;
  provider_type: string;
  deployment_mode: DeploymentMode;
  base_url: string | null;
  connection_settings: Record<string, string | number | boolean>;
  secret_hint: string | null;
  status: string;
  sensitive_data_policy: SensitiveDataPolicy;
  access_tier: AccessTier;
  last_validated_at: IsoDateTime | null;
  last_error_code: string | null;
  created_at: IsoDateTime;
  updated_at: IsoDateTime;
}

export interface ProviderConnectionResponse {
  connection: ProviderConnection;
}

export interface ProviderModelsResponse {
  items: ProviderModel[];
}

export interface ModelProfileListResponse {
  items: ModelProfile[];
}

export interface EmbeddingIndex {
  id: string;
  version: number;
  provider: string;
  model: string;
  dimensions: number;
  status: "building" | "ready" | "active" | "retired" | "failed";
  configuration_hash: string;
  activated_at: IsoDateTime | null;
  retired_at: IsoDateTime | null;
}

export interface EmbeddingIndexResponse {
  index: EmbeddingIndex;
}

export interface EmbeddingIndexListResponse {
  items: EmbeddingIndex[];
}

export interface ModelProfile {
  id: string;
  name: string;
  role: ProviderRole;
  provider_connection_id: string;
  provider_model_id: string;
  settings: Record<string, unknown>;
  is_enabled: boolean;
  created_at: IsoDateTime;
  updated_at: IsoDateTime;
}

export interface ModelProfileResponse {
  profile: ModelProfile;
}

export interface RuntimeConfiguration {
  id: string;
  version: number;
  deployment_mode: DeploymentMode;
  generation_profile_id: string | null;
  embedding_profile_id: string | null;
  reranking_profile_id: string | null;
  safety_profile_id: string | null;
  context_leaves_private_environment: boolean;
  local_to_cloud_fallback_allowed: boolean;
  embedding_index_status: "ready" | "building" | "active" | "retired" | "failed" | null;
  activated_at: IsoDateTime | null;
  retired_at: IsoDateTime | null;
}

export interface RuntimeConfigurationValidation {
  valid: boolean;
  errors: string[];
  context_leaves_private_environment: boolean;
  embedding_index_status: RuntimeConfiguration["embedding_index_status"];
}

export interface RuntimeConfigurationResponse {
  configuration: RuntimeConfiguration | null;
}

export interface RuntimeConfigurationListResponse {
  items: RuntimeConfiguration[];
}

export interface ServiceStatus {
  ready: boolean;
  deployment_mode: DeploymentMode | null;
  context_leaves_private_environment: boolean;
  sensitive_data_policy: SensitiveDataPolicy | null;
}
