from __future__ import annotations

from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.audit.service import record_audit_event
from app.ingestion.storage import DocumentStorage, ValidatedUpload
from app.models.domain import Document, IngestionJob
from app.models.enums import DocumentStatus, IngestionJobStatus
from app.models.user import User


class DuplicateDocumentError(ValueError):
    """A document with the same checksum already exists in the knowledge base."""


def create_queued_document(
    session: Session,
    *,
    upload: ValidatedUpload,
    title: str,
    created_by: User,
    storage: DocumentStorage,
    knowledge_base_id: str,
    collection: str = "default",
    language: str | None = None,
) -> Document:
    """Persist an immutable source record and durable ingestion job atomically."""

    duplicate = session.scalar(
        select(Document).where(
            Document.checksum == upload.checksum,
            Document.knowledge_base_id == knowledge_base_id,
            Document.status != DocumentStatus.DELETED,
        )
    )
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
