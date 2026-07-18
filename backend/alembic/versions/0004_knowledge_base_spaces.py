"""Add approved knowledge-base spaces and isolated user submissions.

Pending request documents intentionally have no ingestion job or published
knowledge-base foreign key.  Approval is the only operation that makes them
eligible for parsing, embedding, and retrieval.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0004_knowledge_base_spaces"
down_revision: str | None = "0003_connection_settings"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_DEFAULT_SPACE_ID = "00000000-0000-4000-8000-000000000001"


def _enum(name: str, *values: str) -> postgresql.ENUM:
    return postgresql.ENUM(*values, name=name, create_type=False)


def upgrade() -> None:
    bind = op.get_bind()
    op.execute("ALTER TYPE user_role ADD VALUE IF NOT EXISTS 'moderator'")
    op.execute("ALTER TYPE user_role ADD VALUE IF NOT EXISTS 'review_agent'")
    op.execute("ALTER TYPE actor_type ADD VALUE IF NOT EXISTS 'moderator'")
    op.execute("ALTER TYPE actor_type ADD VALUE IF NOT EXISTS 'review_agent'")
    op.execute("ALTER TYPE document_status ADD VALUE IF NOT EXISTS 'pending_review'")

    visibility = _enum("knowledge_base_visibility", "public", "restricted", "private")
    space_status = _enum("knowledge_base_status", "draft", "processing", "published", "archived")
    request_state = _enum(
        "knowledge_base_request_state",
        "draft",
        "submitted",
        "under_review",
        "changes_requested",
        "approved",
        "processing",
        "ready",
        "rejected",
        "processing_failed",
        "archived",
    )
    visibility.create(bind, checkfirst=True)
    space_status.create(bind, checkfirst=True)
    request_state.create(bind, checkfirst=True)
    actor_type = _enum(
        "actor_type", "patient", "agent", "moderator", "review_agent", "admin", "system"
    )

    op.create_table(
        "knowledge_bases",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("description", sa.Text(), nullable=False, server_default=""),
        sa.Column("visibility", visibility, nullable=False, server_default="restricted"),
        sa.Column("status", space_status, nullable=False, server_default="draft"),
        sa.Column("owner_id", sa.String(length=36), nullable=True),
        sa.Column("created_by", sa.String(length=36), nullable=True),
        sa.Column(
            "access_rules_json", sa.JSON(), nullable=False, server_default=sa.text("'{}'::json")
        ),
        sa.Column(
            "ingestion_settings_json",
            sa.JSON(),
            nullable=False,
            server_default=sa.text("'{}'::json"),
        ),
        sa.Column(
            "retrieval_settings_json",
            sa.JSON(),
            nullable=False,
            server_default=sa.text("'{}'::json"),
        ),
        sa.Column("published_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("archived_at", sa.DateTime(timezone=True), nullable=True),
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
        sa.ForeignKeyConstraint(["owner_id"], ["users.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["created_by"], ["users.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_knowledge_bases_status_visibility", "knowledge_bases", ["status", "visibility"]
    )
    op.create_index("ix_knowledge_bases_owner", "knowledge_bases", ["owner_id"])

    op.create_table(
        "knowledge_base_memberships",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("knowledge_base_id", sa.String(length=36), nullable=False),
        sa.Column("user_id", sa.String(length=36), nullable=False),
        sa.Column("created_by", sa.String(length=36), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("CURRENT_TIMESTAMP"),
        ),
        sa.ForeignKeyConstraint(["knowledge_base_id"], ["knowledge_bases.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["created_by"], ["users.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("knowledge_base_id", "user_id", name="uq_knowledge_base_membership"),
    )
    op.create_index("ix_knowledge_base_memberships_user", "knowledge_base_memberships", ["user_id"])

    op.create_table(
        "knowledge_base_requests",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("requester_id", sa.String(length=36), nullable=False),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("description", sa.Text(), nullable=False, server_default=""),
        sa.Column("requested_visibility", visibility, nullable=False, server_default="private"),
        sa.Column(
            "access_preferences_json",
            sa.JSON(),
            nullable=False,
            server_default=sa.text("'{}'::json"),
        ),
        sa.Column("state", request_state, nullable=False, server_default="draft"),
        sa.Column("reviewer_id", sa.String(length=36), nullable=True),
        sa.Column("review_reason", sa.Text(), nullable=True),
        sa.Column(
            "validation_json", sa.JSON(), nullable=False, server_default=sa.text("'{}'::json")
        ),
        sa.Column("knowledge_base_id", sa.String(length=36), nullable=True),
        sa.Column("submitted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("reviewed_at", sa.DateTime(timezone=True), nullable=True),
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
        sa.ForeignKeyConstraint(["requester_id"], ["users.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["reviewer_id"], ["users.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["knowledge_base_id"], ["knowledge_bases.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_knowledge_base_requests_requester",
        "knowledge_base_requests",
        ["requester_id", "updated_at"],
    )
    op.create_index(
        "ix_knowledge_base_requests_state", "knowledge_base_requests", ["state", "updated_at"]
    )

    op.create_table(
        "knowledge_base_request_events",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("request_id", sa.String(length=36), nullable=False),
        sa.Column("previous_state", request_state, nullable=True),
        sa.Column("new_state", request_state, nullable=False),
        sa.Column("actor_id", sa.String(length=36), nullable=True),
        sa.Column("actor_type", actor_type, nullable=False),
        sa.Column("reason", sa.Text(), nullable=True),
        sa.Column("metadata_json", sa.JSON(), nullable=False, server_default=sa.text("'{}'::json")),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("CURRENT_TIMESTAMP"),
        ),
        sa.ForeignKeyConstraint(["request_id"], ["knowledge_base_requests.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_knowledge_base_request_events_request",
        "knowledge_base_request_events",
        ["request_id", "created_at"],
    )

    op.add_column("documents", sa.Column("knowledge_base_id", sa.String(length=36), nullable=True))
    op.add_column(
        "documents", sa.Column("knowledge_base_request_id", sa.String(length=36), nullable=True)
    )
    op.create_foreign_key(
        "fk_documents_knowledge_base",
        "documents",
        "knowledge_bases",
        ["knowledge_base_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_foreign_key(
        "fk_documents_knowledge_base_request",
        "documents",
        "knowledge_base_requests",
        ["knowledge_base_request_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_index("ix_documents_knowledge_base", "documents", ["knowledge_base_id"])
    op.create_index(
        "ix_documents_knowledge_base_request", "documents", ["knowledge_base_request_id"]
    )

    op.execute(
        f"""
        INSERT INTO knowledge_bases
            (id, name, description, visibility, status, access_rules_json,
             ingestion_settings_json, retrieval_settings_json)
        VALUES
            ('{_DEFAULT_SPACE_ID}', 'Default knowledge base',
             'Compatibility space for knowledge-base documents created before spaces.',
             'public', 'published', '{{}}'::json, '{{}}'::json, '{{}}'::json)
        ON CONFLICT (id) DO NOTHING
        """
    )
    op.execute(
        f"UPDATE documents SET knowledge_base_id = '{_DEFAULT_SPACE_ID}' "
        "WHERE knowledge_base_id IS NULL AND knowledge_base_request_id IS NULL"
    )

    op.add_column(
        "conversations", sa.Column("knowledge_base_id", sa.String(length=36), nullable=True)
    )
    op.create_foreign_key(
        "fk_conversations_knowledge_base",
        "conversations",
        "knowledge_bases",
        ["knowledge_base_id"],
        ["id"],
        ondelete="RESTRICT",
    )
    op.execute(
        f"UPDATE conversations SET knowledge_base_id = '{_DEFAULT_SPACE_ID}' "
        "WHERE knowledge_base_id IS NULL"
    )
    op.alter_column("conversations", "knowledge_base_id", nullable=False)
    op.create_index(
        "ix_conversations_knowledge_base_updated",
        "conversations",
        ["knowledge_base_id", "updated_at"],
    )


def downgrade() -> None:
    op.drop_index("ix_conversations_knowledge_base_updated", table_name="conversations")
    op.drop_constraint("fk_conversations_knowledge_base", "conversations", type_="foreignkey")
    op.drop_column("conversations", "knowledge_base_id")
    op.drop_index("ix_documents_knowledge_base_request", table_name="documents")
    op.drop_index("ix_documents_knowledge_base", table_name="documents")
    op.drop_constraint("fk_documents_knowledge_base_request", "documents", type_="foreignkey")
    op.drop_constraint("fk_documents_knowledge_base", "documents", type_="foreignkey")
    op.drop_column("documents", "knowledge_base_request_id")
    op.drop_column("documents", "knowledge_base_id")
    op.drop_index(
        "ix_knowledge_base_request_events_request", table_name="knowledge_base_request_events"
    )
    op.drop_table("knowledge_base_request_events")
    op.drop_index("ix_knowledge_base_requests_state", table_name="knowledge_base_requests")
    op.drop_index("ix_knowledge_base_requests_requester", table_name="knowledge_base_requests")
    op.drop_table("knowledge_base_requests")
    op.drop_index("ix_knowledge_base_memberships_user", table_name="knowledge_base_memberships")
    op.drop_table("knowledge_base_memberships")
    op.drop_index("ix_knowledge_bases_owner", table_name="knowledge_bases")
    op.drop_index("ix_knowledge_bases_status_visibility", table_name="knowledge_bases")
    op.drop_table("knowledge_bases")
    bind = op.get_bind()
    _enum("knowledge_base_request_state").drop(bind, checkfirst=True)
    _enum("knowledge_base_status").drop(bind, checkfirst=True)
    _enum("knowledge_base_visibility").drop(bind, checkfirst=True)
