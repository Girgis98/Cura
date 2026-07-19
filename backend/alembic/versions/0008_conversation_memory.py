"""Add conversation memory fields and admin playground support.

Revision ID: 0008_conversation_memory
Revises: 0007_message_response_kind
Create Date: 2026-07-19
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0008_conversation_memory"
down_revision: str | None = "0007_message_response_kind"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_CONVERSATION_TYPE = sa.Enum(
    "patient",
    "admin_playground",
    name="conversation_type",
)


def upgrade() -> None:
    _CONVERSATION_TYPE.create(op.get_bind(), checkfirst=True)
    op.add_column(
        "conversations",
        sa.Column(
            "conversation_type",
            _CONVERSATION_TYPE,
            nullable=False,
            server_default="patient",
        ),
    )
    op.add_column("conversations", sa.Column("system_prompt", sa.Text(), nullable=True))
    op.add_column("conversations", sa.Column("memory_summary", sa.Text(), nullable=True))
    op.add_column(
        "conversations",
        sa.Column("memory_summarized_through_message_id", sa.String(length=36), nullable=True),
    )
    op.add_column(
        "conversations",
        sa.Column(
            "memory_summary_version",
            sa.Integer(),
            nullable=False,
            server_default="0",
        ),
    )
    op.add_column(
        "conversations",
        sa.Column("provider_connection_id", sa.String(length=36), nullable=True),
    )
    op.add_column(
        "conversations",
        sa.Column("provider_model_id", sa.String(length=255), nullable=True),
    )
    op.create_foreign_key(
        "fk_conversations_provider_connection_id",
        "conversations",
        "provider_connections",
        ["provider_connection_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.alter_column(
        "conversations",
        "knowledge_base_id",
        existing_type=sa.String(length=36),
        nullable=True,
    )


def downgrade() -> None:
    op.execute(
        "UPDATE conversations SET knowledge_base_id = "
        "(SELECT id FROM knowledge_bases ORDER BY created_at LIMIT 1) "
        "WHERE knowledge_base_id IS NULL"
    )
    op.alter_column(
        "conversations",
        "knowledge_base_id",
        existing_type=sa.String(length=36),
        nullable=False,
    )
    op.drop_constraint(
        "fk_conversations_provider_connection_id",
        "conversations",
        type_="foreignkey",
    )
    op.drop_column("conversations", "provider_model_id")
    op.drop_column("conversations", "provider_connection_id")
    op.drop_column("conversations", "memory_summary_version")
    op.drop_column("conversations", "memory_summarized_through_message_id")
    op.drop_column("conversations", "memory_summary")
    op.drop_column("conversations", "system_prompt")
    op.drop_column("conversations", "conversation_type")
    _CONVERSATION_TYPE.drop(op.get_bind(), checkfirst=True)
