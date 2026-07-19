"""Prevent duplicate active document ingestion by complete-content checksum.

Older development data could contain the same upload more than once because
the checksum was indexed but not unique.  The migration keeps the earliest
usable record for each checksum, moves its space memberships, soft-deletes
the redundant records, and removes their unused embedding rows.  Historical
chunks remain available for citation snapshots.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0006_unique_doc_checksum"
down_revision: str | None = "0005_document_space_memberships"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # A temporary mapping lets us reconcile legacy duplicates before adding
    # the unique partial index.  Ready records win over queued/failed and
    # pending-review records; request-bound ready records win ties so review
    # history remains attached to the canonical source where possible.
    op.execute(
        """
        CREATE TEMP TABLE document_checksum_dedup (
            duplicate_id varchar(36) PRIMARY KEY,
            canonical_id varchar(36) NOT NULL
        ) ON COMMIT DROP
        """
    )
    op.execute(
        """
        INSERT INTO document_checksum_dedup (duplicate_id, canonical_id)
        WITH ranked AS (
            SELECT
                id,
                checksum,
                first_value(id) OVER (
                    PARTITION BY checksum
                    ORDER BY
                        CASE
                            WHEN status = 'ready' THEN 0
                            WHEN status IN ('queued', 'processing', 'failed', 'disabled') THEN 1
                            ELSE 2
                        END,
                        CASE WHEN knowledge_base_request_id IS NOT NULL THEN 0 ELSE 1 END,
                        created_at,
                        id
                ) AS canonical_id,
                row_number() OVER (
                    PARTITION BY checksum
                    ORDER BY
                        CASE
                            WHEN status = 'ready' THEN 0
                            WHEN status IN ('queued', 'processing', 'failed', 'disabled') THEN 1
                            ELSE 2
                        END,
                        CASE WHEN knowledge_base_request_id IS NOT NULL THEN 0 ELSE 1 END,
                        created_at,
                        id
                ) AS duplicate_rank
            FROM documents
            WHERE status <> 'deleted'
        )
        SELECT id, canonical_id
        FROM ranked
        WHERE duplicate_rank > 1
        """
    )
    op.execute(
        """
        INSERT INTO document_knowledge_base_assignments
            (document_id, knowledge_base_id, created_by)
        SELECT dedup.canonical_id, assignments.knowledge_base_id, assignments.created_by
        FROM document_checksum_dedup AS dedup
        JOIN document_knowledge_base_assignments AS assignments
          ON assignments.document_id = dedup.duplicate_id
        ON CONFLICT (document_id, knowledge_base_id) DO NOTHING
        """
    )
    op.execute(
        """
        INSERT INTO document_knowledge_base_assignments
            (document_id, knowledge_base_id)
        SELECT dedup.canonical_id, duplicate.knowledge_base_id
        FROM document_checksum_dedup AS dedup
        JOIN documents AS duplicate ON duplicate.id = dedup.duplicate_id
        WHERE duplicate.knowledge_base_id IS NOT NULL
        ON CONFLICT (document_id, knowledge_base_id) DO NOTHING
        """
    )
    # The compatibility scalar is no longer authoritative, but keeping it in
    # sync avoids surprising older callers while the association table remains
    # the source of truth.
    op.execute(
        """
        UPDATE documents AS canonical
        SET knowledge_base_id = memberships.knowledge_base_id
        FROM (
            SELECT DISTINCT ON (document_id) document_id, knowledge_base_id
            FROM document_knowledge_base_assignments
            ORDER BY document_id, knowledge_base_id
        ) AS memberships
        WHERE canonical.id = memberships.document_id
          AND canonical.id IN (SELECT canonical_id FROM document_checksum_dedup)
        """
    )
    op.execute(
        """
        DELETE FROM document_knowledge_base_assignments
        WHERE document_id IN (SELECT duplicate_id FROM document_checksum_dedup)
        """
    )
    # Embeddings for redundant documents can never be retrieved after their
    # documents are soft-deleted. Chunks remain because citation rows retain a
    # RESTRICT foreign key and store their own presentation snapshot.
    op.execute(
        """
        DELETE FROM chunk_embeddings AS embeddings
        USING document_chunks AS chunks
        WHERE embeddings.chunk_id = chunks.id
          AND chunks.document_id IN (SELECT duplicate_id FROM document_checksum_dedup)
        """
    )
    op.execute(
        """
        UPDATE documents
        SET status = 'deleted', knowledge_base_id = NULL, updated_at = CURRENT_TIMESTAMP
        WHERE id IN (SELECT duplicate_id FROM document_checksum_dedup)
        """
    )
    op.create_index(
        "uq_documents_active_checksum",
        "documents",
        ["checksum"],
        unique=True,
        postgresql_where=sa.text("status <> 'deleted'"),
    )


def downgrade() -> None:
    op.drop_index("uq_documents_active_checksum", table_name="documents")
