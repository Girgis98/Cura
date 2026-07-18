"""Add conversations, knowledge base, provider, audit, and index lifecycle domains.

The application keeps source chunks authoritative. Embeddings are versioned in a
separate table so a new embedding model can be built and evaluated without
mixing incompatible vectors or destroying the rollback index.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from pgvector.sqlalchemy import Vector
from sqlalchemy.dialects import postgresql

revision: str = "0002_application_domains"
down_revision: str | None = "0001_foundation_users"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _enum(name: str, *values: str) -> postgresql.ENUM:
    return postgresql.ENUM(*values, name=name, create_type=False)


def _create_enums() -> dict[str, postgresql.ENUM]:
    definitions = {
        "conversation_state": (
            "ai_active",
            "escalation_requested",
            "human_queued",
            "human_active",
            "return_to_ai_requested",
            "closed",
        ),
        "sender_type": ("patient", "assistant", "agent", "system"),
        "message_visibility": ("patient", "internal"),
        "message_status": ("pending", "streaming", "completed", "cancelled", "failed"),
        "evidence_label": ("strong", "limited", "insufficient"),
        "safety_level": ("normal", "elevated", "urgent"),
        "document_status": ("queued", "processing", "ready", "failed", "disabled", "deleted"),
        "ingestion_job_status": ("queued", "running", "succeeded", "failed"),
        "embedding_index_status": ("building", "ready", "active", "retired", "failed"),
        "access_tier": ("local", "permanent_free", "free_tier", "trial_credit", "paid", "unknown"),
        "sensitive_data_policy": (
            "approved",
            "deidentified_only",
            "demo_only",
            "blocked",
            "unreviewed",
        ),
        "deployment_mode": ("local", "cloud", "hybrid"),
        "provider_connection_status": ("draft", "valid", "invalid", "disabled"),
        "model_profile_role": (
            "generation",
            "embeddings",
            "reranking",
            "safety_classifier",
            "query_rewrite",
            "conversation_summary",
        ),
        "actor_type": ("patient", "agent", "admin", "system"),
    }
    bind = op.get_bind()
    created: dict[str, postgresql.ENUM] = {}
    for name, values in definitions.items():
        enum = _enum(name, *values)
        enum.create(bind, checkfirst=True)
        created[name] = enum
    return created


def upgrade() -> None:
    enums = _create_enums()
    op.create_table(
        "conversations",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("user_id", sa.String(length=36), nullable=False),
        sa.Column("state", enums["conversation_state"], nullable=False, server_default="ai_active"),
        sa.Column("assigned_agent_id", sa.String(length=36), nullable=True),
        sa.Column("summary_json", sa.JSON(), nullable=False, server_default=sa.text("'{}'::json")),
        sa.Column("safety_level", enums["safety_level"], nullable=False, server_default="normal"),
        sa.Column("handoff_reason", sa.Text(), nullable=True),
        sa.Column("runtime_configuration_version", sa.Integer(), nullable=True),
        sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("closed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("CURRENT_TIMESTAMP"),
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("CURRENT_TIMESTAMP"),
        ),
        sa.ForeignKeyConstraint(["assigned_agent_id"], ["users.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_conversations_user_updated", "conversations", ["user_id", "updated_at"])
    op.create_index(
        "ix_conversations_queue", "conversations", ["state", "assigned_agent_id", "updated_at"]
    )

    op.create_table(
        "documents",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("logical_document_id", sa.String(length=36), nullable=False),
        sa.Column("title", sa.String(length=500), nullable=False),
        sa.Column("filename", sa.String(length=500), nullable=False),
        sa.Column("checksum", sa.String(length=64), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("status", enums["document_status"], nullable=False, server_default="queued"),
        sa.Column("mime_type", sa.String(length=255), nullable=False),
        sa.Column("storage_path", sa.String(length=1024), nullable=False),
        sa.Column("collection", sa.String(length=120), nullable=False, server_default="default"),
        sa.Column("language", sa.String(length=32), nullable=True),
        sa.Column("access_policy", sa.String(length=120), nullable=False, server_default="default"),
        sa.Column("parser_name", sa.String(length=120), nullable=True),
        sa.Column("parser_version", sa.String(length=120), nullable=True),
        sa.Column("page_count", sa.Integer(), nullable=True),
        sa.Column("chunk_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("active_embedding_index_version", sa.Integer(), nullable=True),
        sa.Column("injection_risk_score", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("failure_code", sa.String(length=80), nullable=True),
        sa.Column("failure_detail", sa.String(length=500), nullable=True),
        sa.Column("created_by", sa.String(length=36), nullable=False),
        sa.Column("indexed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("disabled_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("CURRENT_TIMESTAMP"),
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("CURRENT_TIMESTAMP"),
        ),
        sa.ForeignKeyConstraint(["created_by"], ["users.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("logical_document_id", "version", name="uq_document_version"),
    )
    op.create_index("ix_documents_checksum", "documents", ["checksum"])
    op.create_index("ix_documents_status_collection", "documents", ["status", "collection"])

    op.create_table(
        "embedding_indexes",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("provider", sa.String(length=100), nullable=False),
        sa.Column("model", sa.String(length=255), nullable=False),
        sa.Column("model_revision", sa.String(length=255), nullable=True),
        sa.Column("dimensions", sa.Integer(), nullable=False),
        sa.Column("normalization", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("query_prefix", sa.String(length=500), nullable=True),
        sa.Column("document_prefix", sa.String(length=500), nullable=True),
        sa.Column("configuration_hash", sa.String(length=64), nullable=False),
        sa.Column(
            "status", enums["embedding_index_status"], nullable=False, server_default="building"
        ),
        sa.Column(
            "evaluation_json", sa.JSON(), nullable=False, server_default=sa.text("'{}'::json")
        ),
        sa.Column("activated_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("retired_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("CURRENT_TIMESTAMP"),
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("CURRENT_TIMESTAMP"),
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("version"),
    )
    op.create_index(
        "uq_embedding_indexes_active",
        "embedding_indexes",
        ["status"],
        unique=True,
        postgresql_where=sa.text("status = 'active'"),
    )

    op.create_table(
        "provider_connections",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("provider_type", sa.String(length=100), nullable=False),
        sa.Column("deployment_mode", enums["deployment_mode"], nullable=False),
        sa.Column("base_url", sa.String(length=1024), nullable=True),
        sa.Column("credential_ciphertext", sa.Text(), nullable=True),
        sa.Column("credential_secret_ref", sa.String(length=500), nullable=True),
        sa.Column("secret_hint", sa.String(length=32), nullable=True),
        sa.Column(
            "status", enums["provider_connection_status"], nullable=False, server_default="draft"
        ),
        sa.Column(
            "sensitive_data_policy",
            enums["sensitive_data_policy"],
            nullable=False,
            server_default="unreviewed",
        ),
        sa.Column("access_tier", enums["access_tier"], nullable=False, server_default="unknown"),
        sa.Column(
            "allow_local_to_cloud_fallback", sa.Boolean(), nullable=False, server_default=sa.false()
        ),
        sa.Column("last_validated_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_error_code", sa.String(length=80), nullable=True),
        sa.Column("created_by", sa.String(length=36), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("CURRENT_TIMESTAMP"),
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("CURRENT_TIMESTAMP"),
        ),
        sa.ForeignKeyConstraint(["created_by"], ["users.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("name"),
    )

    op.create_table(
        "messages",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("conversation_id", sa.String(length=36), nullable=False),
        sa.Column("sender_type", enums["sender_type"], nullable=False),
        sa.Column("sender_id", sa.String(length=36), nullable=True),
        sa.Column(
            "visibility", enums["message_visibility"], nullable=False, server_default="patient"
        ),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("status", enums["message_status"], nullable=False, server_default="completed"),
        sa.Column("provider", sa.String(length=100), nullable=True),
        sa.Column("requested_model", sa.String(length=255), nullable=True),
        sa.Column("actual_model", sa.String(length=255), nullable=True),
        sa.Column("prompt_version", sa.String(length=80), nullable=True),
        sa.Column("runtime_configuration_version", sa.Integer(), nullable=True),
        sa.Column("retrieval_index_version", sa.Integer(), nullable=True),
        sa.Column("trace_id", sa.String(length=128), nullable=True),
        sa.Column("evidence_label", enums["evidence_label"], nullable=True),
        sa.Column("safety_category", sa.String(length=80), nullable=True),
        sa.Column("insufficient_evidence", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column(
            "escalation_recommended", sa.Boolean(), nullable=False, server_default=sa.false()
        ),
        sa.Column(
            "cancellation_requested", sa.Boolean(), nullable=False, server_default=sa.false()
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("CURRENT_TIMESTAMP"),
        ),
        sa.ForeignKeyConstraint(["conversation_id"], ["conversations.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_messages_conversation_created", "messages", ["conversation_id", "created_at"]
    )

    op.create_table(
        "document_chunks",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("document_id", sa.String(length=36), nullable=False),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("page_number", sa.Integer(), nullable=True),
        sa.Column("page_end", sa.Integer(), nullable=True),
        sa.Column("section_title", sa.String(length=500), nullable=True),
        sa.Column("chunk_index", sa.Integer(), nullable=False),
        sa.Column("chunk_type", sa.String(length=80), nullable=False, server_default="text"),
        sa.Column("token_count", sa.Integer(), nullable=False),
        sa.Column("content_checksum", sa.String(length=64), nullable=False),
        sa.Column("parser_name", sa.String(length=120), nullable=False),
        sa.Column("parser_version", sa.String(length=120), nullable=True),
        sa.Column("metadata_json", sa.JSON(), nullable=False, server_default=sa.text("'{}'::json")),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("CURRENT_TIMESTAMP"),
        ),
        sa.ForeignKeyConstraint(["document_id"], ["documents.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("document_id", "chunk_index", name="uq_document_chunk_index"),
    )
    op.create_index("ix_document_chunks_checksum", "document_chunks", ["content_checksum"])
    op.create_index(
        "ix_document_chunks_document", "document_chunks", ["document_id", "chunk_index"]
    )
    op.execute(
        "ALTER TABLE document_chunks ADD COLUMN search_vector tsvector "
        "GENERATED ALWAYS AS (to_tsvector('simple', content)) STORED"
    )
    op.execute(
        "CREATE INDEX ix_document_chunks_search_vector ON document_chunks USING gin (search_vector)"
    )

    op.create_table(
        "chunk_embeddings",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("chunk_id", sa.String(length=36), nullable=False),
        sa.Column("embedding_index_id", sa.String(length=36), nullable=False),
        sa.Column("embedding", Vector(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("CURRENT_TIMESTAMP"),
        ),
        sa.ForeignKeyConstraint(["chunk_id"], ["document_chunks.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(
            ["embedding_index_id"], ["embedding_indexes.id"], ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("chunk_id", "embedding_index_id", name="uq_chunk_embedding_index"),
    )
    op.create_index("ix_chunk_embeddings_index", "chunk_embeddings", ["embedding_index_id"])

    op.create_table(
        "ingestion_jobs",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("document_id", sa.String(length=36), nullable=False),
        sa.Column("status", enums["ingestion_job_status"], nullable=False, server_default="queued"),
        sa.Column("attempts", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("leased_until", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_error_code", sa.String(length=80), nullable=True),
        sa.Column("last_error_detail", sa.String(length=500), nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("CURRENT_TIMESTAMP"),
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("CURRENT_TIMESTAMP"),
        ),
        sa.ForeignKeyConstraint(["document_id"], ["documents.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("document_id"),
    )
    op.create_index(
        "ix_ingestion_jobs_claim", "ingestion_jobs", ["status", "leased_until", "created_at"]
    )

    op.create_table(
        "message_citations",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("message_id", sa.String(length=36), nullable=False),
        sa.Column("chunk_id", sa.String(length=36), nullable=False),
        sa.Column("source_id", sa.String(length=24), nullable=False),
        sa.Column("citation_order", sa.Integer(), nullable=False),
        sa.Column("excerpt", sa.Text(), nullable=False),
        sa.Column("document_title", sa.String(length=500), nullable=False),
        sa.Column("document_version", sa.Integer(), nullable=False),
        sa.Column("page_number", sa.Integer(), nullable=True),
        sa.Column("page_end", sa.Integer(), nullable=True),
        sa.Column("section_title", sa.String(length=500), nullable=True),
        sa.ForeignKeyConstraint(["chunk_id"], ["document_chunks.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["message_id"], ["messages.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("message_id", "citation_order", name="uq_message_citation_order"),
    )

    op.create_table(
        "handoff_events",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("conversation_id", sa.String(length=36), nullable=False),
        sa.Column("previous_state", enums["conversation_state"], nullable=True),
        sa.Column("new_state", enums["conversation_state"], nullable=False),
        sa.Column("actor_id", sa.String(length=36), nullable=True),
        sa.Column("actor_type", enums["actor_type"], nullable=False),
        sa.Column("reason", sa.Text(), nullable=True),
        sa.Column("request_id", sa.String(length=128), nullable=True),
        sa.Column("trace_id", sa.String(length=128), nullable=True),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("CURRENT_TIMESTAMP"),
        ),
        sa.ForeignKeyConstraint(["conversation_id"], ["conversations.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_handoff_events_conversation", "handoff_events", ["conversation_id", "created_at"]
    )

    op.create_table(
        "audit_events",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("actor_id", sa.String(length=36), nullable=True),
        sa.Column("action", sa.String(length=120), nullable=False),
        sa.Column("resource_type", sa.String(length=120), nullable=False),
        sa.Column("resource_id", sa.String(length=36), nullable=True),
        sa.Column("request_id", sa.String(length=128), nullable=True),
        sa.Column("trace_id", sa.String(length=128), nullable=True),
        sa.Column("ip_address", sa.String(length=64), nullable=True),
        sa.Column("metadata_json", sa.JSON(), nullable=False, server_default=sa.text("'{}'::json")),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("CURRENT_TIMESTAMP"),
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_audit_events_resource", "audit_events", ["resource_type", "resource_id", "created_at"]
    )

    op.create_table(
        "provider_models",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("provider_connection_id", sa.String(length=36), nullable=False),
        sa.Column("provider_model_id", sa.String(length=255), nullable=False),
        sa.Column("display_name", sa.String(length=255), nullable=False),
        sa.Column(
            "capabilities_json", sa.JSON(), nullable=False, server_default=sa.text("'{}'::json")
        ),
        sa.Column("capability_source", sa.String(length=80), nullable=False),
        sa.Column("context_window", sa.Integer(), nullable=True),
        sa.Column("embedding_dimensions", sa.Integer(), nullable=True),
        sa.Column("pricing_json", sa.JSON(), nullable=False, server_default=sa.text("'{}'::json")),
        sa.Column(
            "access_metadata_json", sa.JSON(), nullable=False, server_default=sa.text("'{}'::json")
        ),
        sa.Column(
            "discovered_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("CURRENT_TIMESTAMP"),
        ),
        sa.Column("last_validated_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("status", sa.String(length=80), nullable=False, server_default="discovered"),
        sa.ForeignKeyConstraint(
            ["provider_connection_id"], ["provider_connections.id"], ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "provider_connection_id", "provider_model_id", name="uq_provider_model"
        ),
    )

    op.create_table(
        "model_profiles",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("role", enums["model_profile_role"], nullable=False),
        sa.Column("provider_connection_id", sa.String(length=36), nullable=False),
        sa.Column("provider_model_id", sa.String(length=255), nullable=False),
        sa.Column("settings_json", sa.JSON(), nullable=False, server_default=sa.text("'{}'::json")),
        sa.Column("is_enabled", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("CURRENT_TIMESTAMP"),
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("CURRENT_TIMESTAMP"),
        ),
        sa.ForeignKeyConstraint(
            ["provider_connection_id"], ["provider_connections.id"], ondelete="RESTRICT"
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("name"),
    )

    op.create_table(
        "runtime_configurations",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("generation_profile_id", sa.String(length=36), nullable=True),
        sa.Column("embedding_profile_id", sa.String(length=36), nullable=True),
        sa.Column("reranking_profile_id", sa.String(length=36), nullable=True),
        sa.Column("safety_profile_id", sa.String(length=36), nullable=True),
        sa.Column("deployment_mode", enums["deployment_mode"], nullable=False),
        sa.Column(
            "privacy_policy_json", sa.JSON(), nullable=False, server_default=sa.text("'{}'::json")
        ),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("activated_by", sa.String(length=36), nullable=True),
        sa.Column("activated_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("retired_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(["activated_by"], ["users.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(
            ["embedding_profile_id"], ["model_profiles.id"], ondelete="RESTRICT"
        ),
        sa.ForeignKeyConstraint(
            ["generation_profile_id"], ["model_profiles.id"], ondelete="RESTRICT"
        ),
        sa.ForeignKeyConstraint(
            ["reranking_profile_id"], ["model_profiles.id"], ondelete="RESTRICT"
        ),
        sa.ForeignKeyConstraint(["safety_profile_id"], ["model_profiles.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("version"),
    )
    op.create_index(
        "uq_runtime_configurations_active",
        "runtime_configurations",
        ["is_active"],
        unique=True,
        postgresql_where=sa.text("is_active"),
    )


def downgrade() -> None:
    op.drop_index("uq_runtime_configurations_active", table_name="runtime_configurations")
    op.drop_table("runtime_configurations")
    op.drop_table("model_profiles")
    op.drop_table("provider_models")
    op.drop_index("ix_audit_events_resource", table_name="audit_events")
    op.drop_table("audit_events")
    op.drop_index("ix_handoff_events_conversation", table_name="handoff_events")
    op.drop_table("handoff_events")
    op.drop_table("message_citations")
    op.drop_index("ix_ingestion_jobs_claim", table_name="ingestion_jobs")
    op.drop_table("ingestion_jobs")
    op.drop_index("ix_chunk_embeddings_index", table_name="chunk_embeddings")
    op.drop_table("chunk_embeddings")
    op.execute("DROP INDEX IF EXISTS ix_document_chunks_search_vector")
    op.execute("ALTER TABLE document_chunks DROP COLUMN IF EXISTS search_vector")
    op.drop_index("ix_document_chunks_document", table_name="document_chunks")
    op.drop_index("ix_document_chunks_checksum", table_name="document_chunks")
    op.drop_table("document_chunks")
    op.drop_index("ix_messages_conversation_created", table_name="messages")
    op.drop_table("messages")
    op.drop_table("provider_connections")
    op.drop_index("uq_embedding_indexes_active", table_name="embedding_indexes")
    op.drop_table("embedding_indexes")
    op.drop_index("ix_documents_status_collection", table_name="documents")
    op.drop_index("ix_documents_checksum", table_name="documents")
    op.drop_table("documents")
    op.drop_index("ix_conversations_queue", table_name="conversations")
    op.drop_index("ix_conversations_user_updated", table_name="conversations")
    op.drop_table("conversations")

    bind = op.get_bind()
    for name in (
        "actor_type",
        "model_profile_role",
        "provider_connection_status",
        "deployment_mode",
        "sensitive_data_policy",
        "access_tier",
        "embedding_index_status",
        "ingestion_job_status",
        "document_status",
        "safety_level",
        "evidence_label",
        "message_status",
        "message_visibility",
        "sender_type",
        "conversation_state",
    ):
        postgresql.ENUM(name=name).drop(bind, checkfirst=True)
