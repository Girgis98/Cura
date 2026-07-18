"""Persist non-secret, provider-specific connection form values.

Secrets deliberately remain in ``credential_ciphertext``.  This column is for
catalog-driven settings such as deployment names, API versions, and harmless
application-identification headers.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0003_provider_connection_settings"
down_revision: str | None = "0002_application_domains"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "provider_connections",
        sa.Column(
            "connection_settings_json",
            sa.JSON(),
            nullable=False,
            server_default=sa.text("'{}'::json"),
        ),
    )


def downgrade() -> None:
    op.drop_column("provider_connections", "connection_settings_json")
