/**
 * Compatibility facade for API data contracts.
 *
 * New feature code should import from its owning `lib/contracts/<domain>`
 * module. This facade remains type-only so existing consumers keep their
 * public import path while the frontend moves incrementally to domain-local
 * contracts without changing runtime code or API shapes.
 */
export type { IsoDateTime, PaginatedResponse } from "@/lib/contracts/common";
export type {
  LoginResult,
  PublicUser,
  UserListResponse,
  UserResponse,
  UserRole,
  UserStatus
} from "@/lib/contracts/auth";
export type {
  AgentQueueItem,
  AgentQueueResponse,
  ChatStreamCitation,
  ChatStreamError,
  ChatStreamEvent,
  ChatStreamHandoffState,
  ChatStreamMessage,
  ChatStreamRetrievalCompleted,
  ChatStreamRetrievalStarted,
  ChatStreamSafetyCompleted,
  ChatStreamTokenDelta,
  Citation,
  Conversation,
  ConversationAgent,
  ConversationListResponse,
  ConversationMessage,
  ConversationMessagesResponse,
  ConversationResponse,
  ConversationState,
  ConversationWithEventResponse,
  EvidenceLabel,
  HandoffEvent,
  MessageResponseKind,
  MessageSenderType,
  MessageStatus,
  SafetyOutcome
} from "@/lib/contracts/conversations";
export type {
  DocumentChunkPreview,
  DocumentListResponse,
  DocumentPreview,
  DocumentResponse,
  DocumentStatus,
  KnowledgeBase,
  KnowledgeBaseListResponse,
  KnowledgeBaseMembership,
  KnowledgeBaseMembershipListResponse,
  KnowledgeBaseRequest,
  KnowledgeBaseRequestDetail,
  KnowledgeBaseRequestEvent,
  KnowledgeBaseRequestListResponse,
  KnowledgeBaseRequestResponse,
  KnowledgeBaseResponse,
  KnowledgeBaseRequestState,
  KnowledgeBaseReviewCapabilities,
  KnowledgeBaseStatus,
  KnowledgeBaseVisibility,
  KnowledgeDocument,
  PendingRequestDocument,
  PendingRequestDocumentPreview,
  RetrievalTestResponse,
  RetrievalTestResult,
  SpaceIngestionSettings,
  SpaceRetrievalSettings
} from "@/lib/contracts/knowledge-bases";
export type { AuditEvent, AuditEventListResponse } from "@/lib/contracts/audit";
export type {
  AccessTier,
  DeploymentMode,
  EmbeddingIndex,
  EmbeddingIndexListResponse,
  EmbeddingIndexResponse,
  ModelCapabilities,
  ModelProfile,
  ModelProfileListResponse,
  ModelProfileResponse,
  ProviderCatalogEntry,
  ProviderConnection,
  ProviderConnectionResponse,
  ProviderFormField,
  ProviderModel,
  ProviderModelsResponse,
  ProviderRole,
  RuntimeConfiguration,
  RuntimeConfigurationListResponse,
  RuntimeConfigurationResponse,
  RuntimeConfigurationValidation,
  SensitiveDataPolicy,
  ServiceStatus
} from "@/lib/contracts/providers";
