"""Allow reusable ingested documents in zero or more knowledge-base spaces."""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0005_document_space_memberships"
down_revision: str | None = "0004_knowledge_base_spaces"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "document_knowledge_base_assignments",
        sa.Column("document_id", sa.String(length=36), nullable=False),
        sa.Column("knowledge_base_id", sa.String(length=36), nullable=False),
        sa.Column("created_by", sa.String(length=36), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("CURRENT_TIMESTAMP"),
        ),
        sa.ForeignKeyConstraint(["document_id"], ["documents.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["knowledge_base_id"], ["knowledge_bases.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["created_by"], ["users.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("document_id", "knowledge_base_id"),
    )
    op.create_index(
        "ix_document_space_assignments_space",
        "document_knowledge_base_assignments",
        ["knowledge_base_id", "document_id"],
    )
    op.execute(
        """
        INSERT INTO document_knowledge_base_assignments
            (document_id, knowledge_base_id, created_by)
        SELECT id, knowledge_base_id, created_by
        FROM documents
        WHERE knowledge_base_id IS NOT NULL
          AND knowledge_base_request_id IS NULL
        ON CONFLICT (document_id, knowledge_base_id) DO NOTHING
        """
    )


def downgrade() -> None:
    op.drop_index(
        "ix_document_space_assignments_space",
        table_name="document_knowledge_base_assignments",
    )
    op.drop_table("document_knowledge_base_assignments")
