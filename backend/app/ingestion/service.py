from __future__ import annotations

from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.audit.service import record_audit_event
from app.ingestion.storage import DocumentStorage, ValidatedUpload
from app.models.domain import (
    Document,
    DocumentKnowledgeBaseAssignment,
    IngestionJob,
    KnowledgeBase,
)
from app.models.enums import DocumentStatus, IngestionJobStatus, KnowledgeBaseStatus
from app.models.user import User


class DuplicateDocumentError(ValueError):
    """A document with the same checksum already exists in the knowledge base."""


class DocumentAssignmentError(ValueError):
    """A document cannot be attached to the requested knowledge-base space."""


def create_queued_document(
    session: Session,
    *,
    upload: ValidatedUpload,
    title: str,
    created_by: User,
    storage: DocumentStorage,
    knowledge_base_id: str | None,
    collection: str = "default",
    language: str | None = None,
) -> Document:
    """Persist an immutable source record and durable ingestion job atomically."""

    duplicate_filters = [
        Document.checksum == upload.checksum,
        Document.status != DocumentStatus.DELETED,
        Document.knowledge_base_request_id.is_(None),
    ]
    duplicate = session.scalar(select(Document).where(*duplicate_filters))
    if duplicate is not None:
        raise DuplicateDocumentError("An identical active document already exists")
    normalized_title = " ".join(title.split()) or Path(upload.filename).stem
    document = Document(
        title=normalized_title[:500],
        filename=upload.filename,
        checksum=upload.checksum,
        status=DocumentStatus.QUEUED,
        mime_type=upload.media_type,
        storage_path="pending",
        knowledge_base_id=knowledge_base_id,
        collection=collection[:120] or "default",
        language=language[:32] if language else None,
        created_by=created_by.id,
    )
    session.add(document)
    session.flush()
    if knowledge_base_id is not None:
        session.add(
            DocumentKnowledgeBaseAssignment(
                document_id=document.id,
                knowledge_base_id=knowledge_base_id,
                created_by=created_by.id,
            )
        )
    try:
        document.storage_path = storage.write(
            document_id=document.id,
            checksum=upload.checksum,
            suffix=Path(upload.filename).suffix,
            content=upload.content,
        )
    except Exception:
        session.delete(document)
        raise
    job = IngestionJob(document_id=document.id, status=IngestionJobStatus.QUEUED)
    session.add(job)
    record_audit_event(
        session,
        action="document.uploaded",
        resource_type="document",
        resource_id=document.id,
        actor_id=created_by.id,
        metadata={
            "checksum_prefix": upload.checksum[:12],
            "mime_type": upload.media_type,
            "content_bytes": len(upload.content),
        },
    )
    session.flush()
    return document


def assign_document_to_space(
    session: Session,
    *,
    document: Document,
    space: KnowledgeBase,
    actor: User,
) -> Document:
    """Attach a ready reusable document to one additional space."""

    if space.status == KnowledgeBaseStatus.ARCHIVED:
        raise DocumentAssignmentError("Archived knowledge bases cannot accept documents")
    if document.status != DocumentStatus.READY:
        raise DocumentAssignmentError("Only ready documents can be assigned to a space")
    assignment = session.get(
        DocumentKnowledgeBaseAssignment,
        (document.id, space.id),
    )
    if assignment is not None:
        return document
    session.add(
        DocumentKnowledgeBaseAssignment(
            document_id=document.id,
            knowledge_base_id=space.id,
            created_by=actor.id,
        )
    )
    if document.knowledge_base_id is None:
        # Compatibility for older callers that still inspect the former
        # scalar field. The association table is authoritative.
        document.knowledge_base_id = space.id
    record_audit_event(
        session,
        action="document.assigned_to_knowledge_base",
        resource_type="document",
        resource_id=document.id,
        actor_id=actor.id,
        metadata={"knowledge_base_id": space.id},
    )
    session.flush()
    return document


def _assignment_ids(session: Session, *, document_id: str) -> list[str]:
    return list(
        session.scalars(
            select(DocumentKnowledgeBaseAssignment.knowledge_base_id)
            .where(DocumentKnowledgeBaseAssignment.document_id == document_id)
            .order_by(DocumentKnowledgeBaseAssignment.knowledge_base_id)
        )
    )


def unassign_document_from_space(
    session: Session,
    *,
    document: Document,
    space: KnowledgeBase,
    actor: User,
) -> Document:
    """Remove a document from a space while retaining its ingested chunks."""

    assignment = session.get(
        DocumentKnowledgeBaseAssignment,
        (document.id, space.id),
    )
    if assignment is None and document.knowledge_base_id != space.id:
        raise DocumentAssignmentError("Document is not assigned to this space")
    if assignment is not None:
        session.delete(assignment)
        # Tests and a few administrative callers use sessions with autoflush
        # disabled. Flush before reading the remaining memberships so the
        # compatibility scalar reflects the association table immediately.
        session.flush()
    remaining_ids = _assignment_ids(session, document_id=document.id)
    document.knowledge_base_id = remaining_ids[0] if remaining_ids else None
    record_audit_event(
        session,
        action="document.unassigned_from_knowledge_base",
        resource_type="document",
        resource_id=document.id,
        actor_id=actor.id,
        metadata={"knowledge_base_id": space.id},
    )
    session.flush()
    return document


def create_pending_review_document(
    session: Session,
    *,
    upload: ValidatedUpload,
    title: str,
    created_by: User,
    knowledge_base_request_id: str,
    storage: DocumentStorage,
    language: str | None = None,
) -> Document:
    """Store a request attachment outside any searchable knowledge base.

    There is intentionally no ``IngestionJob`` here.  The review service is
    the only boundary allowed to attach the document to a space and enqueue
    processing after a successful approval decision.
    """

    duplicate = session.scalar(
        select(Document).where(
            Document.checksum == upload.checksum,
            Document.knowledge_base_request_id == knowledge_base_request_id,
            Document.status != DocumentStatus.DELETED,
        )
    )
    if duplicate is not None:
        raise DuplicateDocumentError("An identical document is already attached to this request")
    normalized_title = " ".join(title.split()) or Path(upload.filename).stem
    document = Document(
        title=normalized_title[:500],
        filename=upload.filename,
        checksum=upload.checksum,
        status=DocumentStatus.PENDING_REVIEW,
        mime_type=upload.media_type,
        storage_path="pending",
        knowledge_base_request_id=knowledge_base_request_id,
        collection="pending-review",
        language=language[:32] if language else None,
        created_by=created_by.id,
    )
    session.add(document)
    session.flush()
    try:
        document.storage_path = storage.write(
            document_id=document.id,
            checksum=upload.checksum,
            suffix=Path(upload.filename).suffix,
            content=upload.content,
        )
    except Exception:
        session.delete(document)
        raise
    record_audit_event(
        session,
        action="knowledge_base_request.document_uploaded",
        resource_type="knowledge_base_request",
        resource_id=knowledge_base_request_id,
        actor_id=created_by.id,
        metadata={
            "document_id": document.id,
            "checksum_prefix": upload.checksum[:12],
            "mime_type": upload.media_type,
            "content_bytes": len(upload.content),
        },
    )
    session.flush()
    return document


def queue_reindex(session: Session, *, document: Document, actor: User) -> IngestionJob:
    if document.status == DocumentStatus.DELETED:
        raise ValueError("Deleted documents cannot be reindexed")
    if document.status == DocumentStatus.PENDING_REVIEW:
        raise ValueError("Pending-review documents cannot be indexed before approval")
    job = session.scalar(select(IngestionJob).where(IngestionJob.document_id == document.id))
    if job is None:
        job = IngestionJob(document_id=document.id)
        session.add(job)
    job.status = IngestionJobStatus.QUEUED
    job.leased_until = None
    job.last_error_code = None
    job.last_error_detail = None
    document.status = DocumentStatus.QUEUED
    record_audit_event(
        session,
        action="document.reindex_requested",
        resource_type="document",
        resource_id=document.id,
        actor_id=actor.id,
    )
    session.flush()
    return job


def disable_document(session: Session, *, document: Document, actor: User) -> Document:
    document.status = DocumentStatus.DISABLED
    record_audit_event(
        session,
        action="document.disabled",
        resource_type="document",
        resource_id=document.id,
        actor_id=actor.id,
    )
    session.flush()
    return document


def delete_document(
    session: Session,
    *,
    document: Document,
    actor: User,
    storage: DocumentStorage,
) -> Document:
    """Soft delete source records to preserve existing answer citation snapshots."""

    document.status = DocumentStatus.DELETED
    storage.delete(document.storage_path)
    record_audit_event(
        session,
        action="document.deleted",
        resource_type="document",
        resource_id=document.id,
        actor_id=actor.id,
    )
    session.flush()
    return document
