from __future__ import annotations

from datetime import datetime
from enum import Enum
from uuid import uuid4

from pgvector.sqlalchemy import Vector  # type: ignore[import-untyped]
from sqlalchemy import (
    JSON,
    Boolean,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy import Enum as SqlEnum
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.models.enums import (
    AccessTier,
    ActorType,
    ConversationState,
    ConversationType,
    DeploymentMode,
    DocumentStatus,
    EmbeddingIndexStatus,
    EvidenceLabel,
    IngestionJobStatus,
    KnowledgeBaseRequestState,
    KnowledgeBaseStatus,
    KnowledgeBaseVisibility,
    MessageStatus,
    MessageVisibility,
    ModelProfileRole,
    ProviderConnectionStatus,
    SafetyLevel,
    SenderType,
    SensitiveDataPolicy,
)


def _enum_values(enum_type: type[Enum]) -> list[str]:
    return [member.value for member in enum_type]


def _id() -> str:
    return str(uuid4())


class Timestamped:
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now()
    )


class KnowledgeBase(Timestamped, Base):
    """A server-authorized corpus boundary available to selected users."""

    __tablename__ = "knowledge_bases"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_id)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False, default="")
    visibility: Mapped[KnowledgeBaseVisibility] = mapped_column(
        SqlEnum(
            KnowledgeBaseVisibility,
            name="knowledge_base_visibility",
            values_callable=_enum_values,
        ),
        nullable=False,
        default=KnowledgeBaseVisibility.RESTRICTED,
    )
    status: Mapped[KnowledgeBaseStatus] = mapped_column(
        SqlEnum(
            KnowledgeBaseStatus,
            name="knowledge_base_status",
            values_callable=_enum_values,
        ),
        nullable=False,
        default=KnowledgeBaseStatus.DRAFT,
    )
    owner_id: Mapped[str | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    created_by: Mapped[str | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    access_rules_json: Mapped[dict[str, object]] = mapped_column(JSON, nullable=False, default=dict)
    ingestion_settings_json: Mapped[dict[str, object]] = mapped_column(
        JSON, nullable=False, default=dict
    )
    retrieval_settings_json: Mapped[dict[str, object]] = mapped_column(
        JSON, nullable=False, default=dict
    )
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    archived_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class KnowledgeBaseMembership(Base):
    """Explicit grants for restricted spaces; owners/admins are handled server-side."""

    __tablename__ = "knowledge_base_memberships"
    __table_args__ = (
        UniqueConstraint("knowledge_base_id", "user_id", name="uq_knowledge_base_membership"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_id)
    knowledge_base_id: Mapped[str] = mapped_column(
        ForeignKey("knowledge_bases.id", ondelete="CASCADE"), nullable=False
    )
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    created_by: Mapped[str | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class KnowledgeBaseRequest(Timestamped, Base):
    """A user submission that remains isolated until an authorized approval."""

    __tablename__ = "knowledge_base_requests"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_id)
    requester_id: Mapped[str] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False, default="")
    requested_visibility: Mapped[KnowledgeBaseVisibility] = mapped_column(
        SqlEnum(
            KnowledgeBaseVisibility,
            name="knowledge_base_visibility",
            values_callable=_enum_values,
        ),
        nullable=False,
        default=KnowledgeBaseVisibility.PRIVATE,
    )
    access_preferences_json: Mapped[dict[str, object]] = mapped_column(
        JSON, nullable=False, default=dict
    )
    state: Mapped[KnowledgeBaseRequestState] = mapped_column(
        SqlEnum(
            KnowledgeBaseRequestState,
            name="knowledge_base_request_state",
            values_callable=_enum_values,
        ),
        nullable=False,
        default=KnowledgeBaseRequestState.DRAFT,
    )
    reviewer_id: Mapped[str | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    review_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    validation_json: Mapped[dict[str, object]] = mapped_column(JSON, nullable=False, default=dict)
    knowledge_base_id: Mapped[str | None] = mapped_column(
        ForeignKey("knowledge_bases.id", ondelete="SET NULL"), nullable=True
    )
    submitted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class KnowledgeBaseRequestEvent(Base):
    """Immutable state/reviewer history for a submitted knowledge-base request."""

    __tablename__ = "knowledge_base_request_events"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_id)
    request_id: Mapped[str] = mapped_column(
        ForeignKey("knowledge_base_requests.id", ondelete="CASCADE"), nullable=False
    )
    previous_state: Mapped[KnowledgeBaseRequestState | None] = mapped_column(
        SqlEnum(
            KnowledgeBaseRequestState,
            name="knowledge_base_request_state",
            values_callable=_enum_values,
        ),
        nullable=True,
    )
    new_state: Mapped[KnowledgeBaseRequestState] = mapped_column(
        SqlEnum(
            KnowledgeBaseRequestState,
            name="knowledge_base_request_state",
            values_callable=_enum_values,
        ),
        nullable=False,
    )
    actor_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    actor_type: Mapped[ActorType] = mapped_column(
        SqlEnum(ActorType, name="actor_type", values_callable=_enum_values), nullable=False
    )
    reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    metadata_json: Mapped[dict[str, object]] = mapped_column(JSON, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class Conversation(Timestamped, Base):
    __tablename__ = "conversations"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_id)
    user_id: Mapped[str] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )
    knowledge_base_id: Mapped[str | None] = mapped_column(
        ForeignKey("knowledge_bases.id", ondelete="RESTRICT"), nullable=True
    )
    conversation_type: Mapped[ConversationType] = mapped_column(
        SqlEnum(ConversationType, name="conversation_type", values_callable=_enum_values),
        nullable=False,
        default=ConversationType.PATIENT,
    )
    state: Mapped[ConversationState] = mapped_column(
        SqlEnum(ConversationState, name="conversation_state", values_callable=_enum_values),
        nullable=False,
        default=ConversationState.AI_ACTIVE,
    )
    assigned_agent_id: Mapped[str | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    summary_json: Mapped[dict[str, object]] = mapped_column(JSON, nullable=False, default=dict)
    system_prompt: Mapped[str | None] = mapped_column(Text, nullable=True)
    memory_summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    memory_summarized_through_message_id: Mapped[str | None] = mapped_column(
        String(36), nullable=True
    )
    memory_summary_version: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    provider_connection_id: Mapped[str | None] = mapped_column(
        ForeignKey("provider_connections.id", ondelete="SET NULL"), nullable=True
    )
    provider_model_id: Mapped[str | None] = mapped_column(String(255), nullable=True)
    safety_level: Mapped[SafetyLevel] = mapped_column(
        SqlEnum(SafetyLevel, name="safety_level", values_callable=_enum_values),
        nullable=False,
        default=SafetyLevel.NORMAL,
    )
    handoff_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    runtime_configuration_version: Mapped[int | None] = mapped_column(Integer, nullable=True)
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class Message(Base):
    __tablename__ = "messages"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_id)
    conversation_id: Mapped[str] = mapped_column(
        ForeignKey("conversations.id", ondelete="CASCADE"), nullable=False
    )
    sender_type: Mapped[SenderType] = mapped_column(
        SqlEnum(SenderType, name="sender_type", values_callable=_enum_values), nullable=False
    )
    sender_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    visibility: Mapped[MessageVisibility] = mapped_column(
        SqlEnum(MessageVisibility, name="message_visibility", values_callable=_enum_values),
        nullable=False,
        default=MessageVisibility.PATIENT,
    )
    content: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[MessageStatus] = mapped_column(
        SqlEnum(MessageStatus, name="message_status", values_callable=_enum_values),
        nullable=False,
        default=MessageStatus.COMPLETED,
    )
    provider: Mapped[str | None] = mapped_column(String(100), nullable=True)
    requested_model: Mapped[str | None] = mapped_column(String(255), nullable=True)
    actual_model: Mapped[str | None] = mapped_column(String(255), nullable=True)
    prompt_version: Mapped[str | None] = mapped_column(String(80), nullable=True)
    runtime_configuration_version: Mapped[int | None] = mapped_column(Integer, nullable=True)
    retrieval_index_version: Mapped[int | None] = mapped_column(Integer, nullable=True)
    trace_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    evidence_label: Mapped[EvidenceLabel | None] = mapped_column(
        SqlEnum(EvidenceLabel, name="evidence_label", values_callable=_enum_values), nullable=True
    )
    response_kind: Mapped[str | None] = mapped_column(String(80), nullable=True)
    safety_category: Mapped[str | None] = mapped_column(String(80), nullable=True)
    insufficient_evidence: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    escalation_recommended: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    cancellation_requested: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class Document(Timestamped, Base):
    __tablename__ = "documents"
    __table_args__ = (
        UniqueConstraint("logical_document_id", "version", name="uq_document_version"),
        Index(
            "uq_documents_active_checksum",
            "checksum",
            unique=True,
            postgresql_where=text("status <> 'deleted'"),
            sqlite_where=text("status <> 'deleted'"),
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_id)
    logical_document_id: Mapped[str] = mapped_column(String(36), nullable=False, default=_id)
    title: Mapped[str] = mapped_column(String(500), nullable=False)
    filename: Mapped[str] = mapped_column(String(500), nullable=False)
    checksum: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    status: Mapped[DocumentStatus] = mapped_column(
        SqlEnum(DocumentStatus, name="document_status", values_callable=_enum_values),
        nullable=False,
        default=DocumentStatus.QUEUED,
    )
    mime_type: Mapped[str] = mapped_column(String(255), nullable=False)
    storage_path: Mapped[str] = mapped_column(String(1024), nullable=False)
    knowledge_base_id: Mapped[str | None] = mapped_column(
        ForeignKey("knowledge_bases.id", ondelete="SET NULL"), nullable=True, index=True
    )
    knowledge_base_request_id: Mapped[str | None] = mapped_column(
        ForeignKey("knowledge_base_requests.id", ondelete="SET NULL"), nullable=True, index=True
    )
    collection: Mapped[str] = mapped_column(String(120), nullable=False, default="default")
    language: Mapped[str | None] = mapped_column(String(32), nullable=True)
    access_policy: Mapped[str] = mapped_column(String(120), nullable=False, default="default")
    parser_name: Mapped[str | None] = mapped_column(String(120), nullable=True)
    parser_version: Mapped[str | None] = mapped_column(String(120), nullable=True)
    page_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    chunk_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    active_embedding_index_version: Mapped[int | None] = mapped_column(Integer, nullable=True)
    injection_risk_score: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    failure_code: Mapped[str | None] = mapped_column(String(80), nullable=True)
    failure_detail: Mapped[str | None] = mapped_column(String(500), nullable=True)
    created_by: Mapped[str] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )
    indexed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    disabled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class DocumentKnowledgeBaseAssignment(Base):
    """Many-to-many membership of reusable ingested documents in spaces."""

    __tablename__ = "document_knowledge_base_assignments"

    document_id: Mapped[str] = mapped_column(
        ForeignKey("documents.id", ondelete="CASCADE"), primary_key=True
    )
    knowledge_base_id: Mapped[str] = mapped_column(
        ForeignKey("knowledge_bases.id", ondelete="CASCADE"), primary_key=True
    )
    created_by: Mapped[str | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class DocumentChunk(Base):
    __tablename__ = "document_chunks"
    __table_args__ = (
        UniqueConstraint("document_id", "chunk_index", name="uq_document_chunk_index"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_id)
    document_id: Mapped[str] = mapped_column(
        ForeignKey("documents.id", ondelete="CASCADE"), nullable=False
    )
    content: Mapped[str] = mapped_column(Text, nullable=False)
    page_number: Mapped[int | None] = mapped_column(Integer, nullable=True)
    page_end: Mapped[int | None] = mapped_column(Integer, nullable=True)
    section_title: Mapped[str | None] = mapped_column(String(500), nullable=True)
    chunk_index: Mapped[int] = mapped_column(Integer, nullable=False)
    chunk_type: Mapped[str] = mapped_column(String(80), nullable=False, default="text")
    token_count: Mapped[int] = mapped_column(Integer, nullable=False)
    content_checksum: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    parser_name: Mapped[str] = mapped_column(String(120), nullable=False)
    parser_version: Mapped[str | None] = mapped_column(String(120), nullable=True)
    metadata_json: Mapped[dict[str, object]] = mapped_column(JSON, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class EmbeddingIndex(Timestamped, Base):
    __tablename__ = "embedding_indexes"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_id)
    version: Mapped[int] = mapped_column(Integer, nullable=False, unique=True)
    provider: Mapped[str] = mapped_column(String(100), nullable=False)
    model: Mapped[str] = mapped_column(String(255), nullable=False)
    model_revision: Mapped[str | None] = mapped_column(String(255), nullable=True)
    dimensions: Mapped[int] = mapped_column(Integer, nullable=False)
    normalization: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    query_prefix: Mapped[str | None] = mapped_column(String(500), nullable=True)
    document_prefix: Mapped[str | None] = mapped_column(String(500), nullable=True)
    configuration_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[EmbeddingIndexStatus] = mapped_column(
        SqlEnum(EmbeddingIndexStatus, name="embedding_index_status", values_callable=_enum_values),
        nullable=False,
        default=EmbeddingIndexStatus.BUILDING,
    )
    evaluation_json: Mapped[dict[str, object]] = mapped_column(JSON, nullable=False, default=dict)
    activated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    retired_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class ChunkEmbedding(Base):
    __tablename__ = "chunk_embeddings"
    __table_args__ = (
        UniqueConstraint("chunk_id", "embedding_index_id", name="uq_chunk_embedding_index"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_id)
    chunk_id: Mapped[str] = mapped_column(
        ForeignKey("document_chunks.id", ondelete="CASCADE"), nullable=False
    )
    embedding_index_id: Mapped[str] = mapped_column(
        ForeignKey("embedding_indexes.id", ondelete="CASCADE"), nullable=False
    )
    embedding: Mapped[list[float]] = mapped_column(Vector(), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class IngestionJob(Timestamped, Base):
    __tablename__ = "ingestion_jobs"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_id)
    document_id: Mapped[str] = mapped_column(
        ForeignKey("documents.id", ondelete="CASCADE"), nullable=False, unique=True
    )
    status: Mapped[IngestionJobStatus] = mapped_column(
        SqlEnum(IngestionJobStatus, name="ingestion_job_status", values_callable=_enum_values),
        nullable=False,
        default=IngestionJobStatus.QUEUED,
    )
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    leased_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_error_code: Mapped[str | None] = mapped_column(String(80), nullable=True)
    last_error_detail: Mapped[str | None] = mapped_column(String(500), nullable=True)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class MessageCitation(Base):
    __tablename__ = "message_citations"
    __table_args__ = (
        UniqueConstraint("message_id", "citation_order", name="uq_message_citation_order"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_id)
    message_id: Mapped[str] = mapped_column(
        ForeignKey("messages.id", ondelete="CASCADE"), nullable=False
    )
    chunk_id: Mapped[str] = mapped_column(
        ForeignKey("document_chunks.id", ondelete="RESTRICT"), nullable=False
    )
    source_id: Mapped[str] = mapped_column(String(24), nullable=False)
    citation_order: Mapped[int] = mapped_column(Integer, nullable=False)
    excerpt: Mapped[str] = mapped_column(Text, nullable=False)
    document_title: Mapped[str] = mapped_column(String(500), nullable=False)
    document_version: Mapped[int] = mapped_column(Integer, nullable=False)
    page_number: Mapped[int | None] = mapped_column(Integer, nullable=True)
    page_end: Mapped[int | None] = mapped_column(Integer, nullable=True)
    section_title: Mapped[str | None] = mapped_column(String(500), nullable=True)


class HandoffEvent(Base):
    __tablename__ = "handoff_events"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_id)
    conversation_id: Mapped[str] = mapped_column(
        ForeignKey("conversations.id", ondelete="CASCADE"), nullable=False
    )
    previous_state: Mapped[ConversationState | None] = mapped_column(
        SqlEnum(ConversationState, name="conversation_state", values_callable=_enum_values),
        nullable=True,
    )
    new_state: Mapped[ConversationState] = mapped_column(
        SqlEnum(ConversationState, name="conversation_state", values_callable=_enum_values),
        nullable=False,
    )
    actor_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    actor_type: Mapped[ActorType] = mapped_column(
        SqlEnum(ActorType, name="actor_type", values_callable=_enum_values), nullable=False
    )
    reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    request_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    trace_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class AuditEvent(Base):
    __tablename__ = "audit_events"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_id)
    actor_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    action: Mapped[str] = mapped_column(String(120), nullable=False)
    resource_type: Mapped[str] = mapped_column(String(120), nullable=False)
    resource_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    request_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    trace_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    ip_address: Mapped[str | None] = mapped_column(String(64), nullable=True)
    metadata_json: Mapped[dict[str, object]] = mapped_column(JSON, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class ProviderConnection(Timestamped, Base):
    __tablename__ = "provider_connections"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_id)
    name: Mapped[str] = mapped_column(String(200), nullable=False, unique=True)
    provider_type: Mapped[str] = mapped_column(String(100), nullable=False)
    deployment_mode: Mapped[DeploymentMode] = mapped_column(
        SqlEnum(DeploymentMode, name="deployment_mode", values_callable=_enum_values),
        nullable=False,
    )
    base_url: Mapped[str | None] = mapped_column(String(1024), nullable=True)
    # Provider-specific, non-secret connection attributes such as an Azure
    # deployment name or an OpenRouter application title.  Credentials stay in
    # the encrypted credential column; this JSON field must never contain one.
    connection_settings_json: Mapped[dict[str, object]] = mapped_column(
        JSON, nullable=False, default=dict
    )
    credential_ciphertext: Mapped[str | None] = mapped_column(Text, nullable=True)
    credential_secret_ref: Mapped[str | None] = mapped_column(String(500), nullable=True)
    secret_hint: Mapped[str | None] = mapped_column(String(32), nullable=True)
    status: Mapped[ProviderConnectionStatus] = mapped_column(
        SqlEnum(
            ProviderConnectionStatus,
            name="provider_connection_status",
            values_callable=_enum_values,
        ),
        nullable=False,
        default=ProviderConnectionStatus.DRAFT,
    )
    sensitive_data_policy: Mapped[SensitiveDataPolicy] = mapped_column(
        SqlEnum(SensitiveDataPolicy, name="sensitive_data_policy", values_callable=_enum_values),
        nullable=False,
        default=SensitiveDataPolicy.APPROVED,
    )
    access_tier: Mapped[AccessTier] = mapped_column(
        SqlEnum(AccessTier, name="access_tier", values_callable=_enum_values),
        nullable=False,
        default=AccessTier.UNKNOWN,
    )
    allow_local_to_cloud_fallback: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False
    )
    last_validated_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    last_error_code: Mapped[str | None] = mapped_column(String(80), nullable=True)
    created_by: Mapped[str] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )


class ProviderModel(Base):
    __tablename__ = "provider_models"
    __table_args__ = (
        UniqueConstraint("provider_connection_id", "provider_model_id", name="uq_provider_model"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_id)
    provider_connection_id: Mapped[str] = mapped_column(
        ForeignKey("provider_connections.id", ondelete="CASCADE"), nullable=False
    )
    provider_model_id: Mapped[str] = mapped_column(String(255), nullable=False)
    display_name: Mapped[str] = mapped_column(String(255), nullable=False)
    capabilities_json: Mapped[dict[str, object]] = mapped_column(JSON, nullable=False, default=dict)
    capability_source: Mapped[str] = mapped_column(String(80), nullable=False)
    context_window: Mapped[int | None] = mapped_column(Integer, nullable=True)
    embedding_dimensions: Mapped[int | None] = mapped_column(Integer, nullable=True)
    pricing_json: Mapped[dict[str, object]] = mapped_column(JSON, nullable=False, default=dict)
    access_metadata_json: Mapped[dict[str, object]] = mapped_column(
        JSON, nullable=False, default=dict
    )
    discovered_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    last_validated_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    status: Mapped[str] = mapped_column(String(80), nullable=False, default="discovered")


class ModelProfile(Timestamped, Base):
    __tablename__ = "model_profiles"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_id)
    name: Mapped[str] = mapped_column(String(200), nullable=False, unique=True)
    role: Mapped[ModelProfileRole] = mapped_column(
        SqlEnum(ModelProfileRole, name="model_profile_role", values_callable=_enum_values),
        nullable=False,
    )
    provider_connection_id: Mapped[str] = mapped_column(
        ForeignKey("provider_connections.id", ondelete="RESTRICT"), nullable=False
    )
    provider_model_id: Mapped[str] = mapped_column(String(255), nullable=False)
    settings_json: Mapped[dict[str, object]] = mapped_column(JSON, nullable=False, default=dict)
    is_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)


class RuntimeConfiguration(Base):
    __tablename__ = "runtime_configurations"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_id)
    version: Mapped[int] = mapped_column(Integer, nullable=False, unique=True)
    generation_profile_id: Mapped[str | None] = mapped_column(
        ForeignKey("model_profiles.id", ondelete="RESTRICT"), nullable=True
    )
    embedding_profile_id: Mapped[str | None] = mapped_column(
        ForeignKey("model_profiles.id", ondelete="RESTRICT"), nullable=True
    )
    reranking_profile_id: Mapped[str | None] = mapped_column(
        ForeignKey("model_profiles.id", ondelete="RESTRICT"), nullable=True
    )
    safety_profile_id: Mapped[str | None] = mapped_column(
        ForeignKey("model_profiles.id", ondelete="RESTRICT"), nullable=True
    )
    deployment_mode: Mapped[DeploymentMode] = mapped_column(
        SqlEnum(DeploymentMode, name="deployment_mode", values_callable=_enum_values),
        nullable=False,
    )
    privacy_policy_json: Mapped[dict[str, object]] = mapped_column(
        JSON, nullable=False, default=dict
    )
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    activated_by: Mapped[str | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    activated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    retired_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
