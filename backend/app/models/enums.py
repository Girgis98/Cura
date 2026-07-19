from __future__ import annotations

from enum import StrEnum


class ConversationState(StrEnum):
    AI_ACTIVE = "ai_active"
    ESCALATION_REQUESTED = "escalation_requested"
    HUMAN_QUEUED = "human_queued"
    HUMAN_ACTIVE = "human_active"
    RETURN_TO_AI_REQUESTED = "return_to_ai_requested"
    CLOSED = "closed"


class ConversationType(StrEnum):
    """Discriminates patient chat from admin evaluation workflows."""

    PATIENT = "patient"
    ADMIN_PLAYGROUND = "admin_playground"


class SenderType(StrEnum):
    PATIENT = "patient"
    ASSISTANT = "assistant"
    AGENT = "agent"
    SYSTEM = "system"


class MessageVisibility(StrEnum):
    PATIENT = "patient"
    INTERNAL = "internal"


class MessageStatus(StrEnum):
    PENDING = "pending"
    STREAMING = "streaming"
    COMPLETED = "completed"
    CANCELLED = "cancelled"
    FAILED = "failed"


class EvidenceLabel(StrEnum):
    STRONG = "strong"
    LIMITED = "limited"
    INSUFFICIENT = "insufficient"


class MessageResponseKind(StrEnum):
    """Classifies non-answer assistant replies for UI treatment.

    Evidence labels remain reserved for grounded retrieval outcomes. System
    blocks such as missing provider setup must not reuse ``insufficient``.
    """

    PROVIDER_NOT_CONFIGURED = "provider_not_configured"
    PROVIDER_UNAVAILABLE = "provider_unavailable"
    SAFETY_REFUSAL = "safety_refusal"
    INSUFFICIENT_EVIDENCE = "insufficient_evidence"
    TOPIC_REJECTION = "topic_rejection"


class SafetyLevel(StrEnum):
    NORMAL = "normal"
    ELEVATED = "elevated"
    URGENT = "urgent"


class DocumentStatus(StrEnum):
    PENDING_REVIEW = "pending_review"
    QUEUED = "queued"
    PROCESSING = "processing"
    READY = "ready"
    FAILED = "failed"
    DISABLED = "disabled"
    DELETED = "deleted"


class IngestionJobStatus(StrEnum):
    QUEUED = "queued"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"


class EmbeddingIndexStatus(StrEnum):
    BUILDING = "building"
    READY = "ready"
    ACTIVE = "active"
    RETIRED = "retired"
    FAILED = "failed"


class AccessTier(StrEnum):
    LOCAL = "local"
    PERMANENT_FREE = "permanent_free"
    FREE_TIER = "free_tier"
    TRIAL_CREDIT = "trial_credit"
    PAID = "paid"
    UNKNOWN = "unknown"


class SensitiveDataPolicy(StrEnum):
    APPROVED = "approved"
    DEIDENTIFIED_ONLY = "deidentified_only"
    DEMO_ONLY = "demo_only"
    BLOCKED = "blocked"
    UNREVIEWED = "unreviewed"


class DeploymentMode(StrEnum):
    LOCAL = "local"
    CLOUD = "cloud"
    HYBRID = "hybrid"


class ProviderConnectionStatus(StrEnum):
    DRAFT = "draft"
    VALID = "valid"
    INVALID = "invalid"
    DISABLED = "disabled"


class ModelProfileRole(StrEnum):
    GENERATION = "generation"
    EMBEDDINGS = "embeddings"
    RERANKING = "reranking"
    SAFETY_CLASSIFIER = "safety_classifier"
    QUERY_REWRITE = "query_rewrite"
    CONVERSATION_SUMMARY = "conversation_summary"


class ActorType(StrEnum):
    PATIENT = "patient"
    AGENT = "agent"
    MODERATOR = "moderator"
    REVIEW_AGENT = "review_agent"
    ADMIN = "admin"
    SYSTEM = "system"


class KnowledgeBaseVisibility(StrEnum):
    PUBLIC = "public"
    RESTRICTED = "restricted"
    PRIVATE = "private"


class KnowledgeBaseStatus(StrEnum):
    DRAFT = "draft"
    PROCESSING = "processing"
    PUBLISHED = "published"
    ARCHIVED = "archived"


class KnowledgeBaseRequestState(StrEnum):
    DRAFT = "draft"
    SUBMITTED = "submitted"
    UNDER_REVIEW = "under_review"
    CHANGES_REQUESTED = "changes_requested"
    APPROVED = "approved"
    PROCESSING = "processing"
    READY = "ready"
    REJECTED = "rejected"
    PROCESSING_FAILED = "processing_failed"
    ARCHIVED = "archived"
