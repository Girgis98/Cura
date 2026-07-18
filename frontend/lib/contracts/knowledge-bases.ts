import type { IsoDateTime, PaginatedResponse } from "@/lib/contracts/common";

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
  /** Deprecated compatibility value; use knowledge_base_ids for membership. */
  knowledge_base_id: string | null;
  knowledge_base_ids: string[];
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
  dense_score: number | null;
  lexical_score: number | null;
  fusion_score: number | null;
  reranker_score: number | null;
}

export interface RetrievalStageDiagnostics {
  enabled: boolean;
  candidate_count: number;
  returned_count: number;
  top_k: number | null;
  index_version: number | null;
  provider: string | null;
  model: string | null;
  skipped_reason: string | null;
}

export interface RetrievalTestResponse {
  items: RetrievalTestResult[];
  index_version: number | null;
  dense: RetrievalStageDiagnostics;
  lexical: RetrievalStageDiagnostics;
  fusion: RetrievalStageDiagnostics;
  reranking: RetrievalStageDiagnostics;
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
