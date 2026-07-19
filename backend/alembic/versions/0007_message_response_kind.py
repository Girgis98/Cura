"""Add response_kind so system blocks are distinct from evidence labels.

Revision ID: 0007_message_response_kind
Revises: 0006_unique_doc_checksum
Create Date: 2026-07-19
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0007_message_response_kind"
down_revision: str | None = "0006_unique_doc_checksum"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "messages",
        sa.Column("response_kind", sa.String(length=80), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("messages", "response_kind")
