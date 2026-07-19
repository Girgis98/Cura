from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile, status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.api.dependencies import require_roles
from app.core.config import get_settings
from app.db.session import get_db
from app.ingestion.service import (
    DocumentAssignmentError,
    DuplicateDocumentError,
    assign_document_to_space,
    create_queued_document,
    delete_document,
    disable_document,
    queue_reindex,
    unassign_document_from_space,
)
from app.ingestion.storage import DocumentStorage, UploadValidationError, validate_upload
from app.knowledge_bases.service import KnowledgeBaseAccessError, ensure_space_access
from app.models.domain import Document, DocumentChunk, DocumentKnowledgeBaseAssignment
from app.models.enums import DocumentStatus, KnowledgeBaseStatus
from app.models.user import User, UserRole
from app.schemas.documents import (
    DocumentAssignmentRequest,
    DocumentChunkPreview,
    DocumentListResponse,
    DocumentPreviewResponse,
    DocumentPublic,
    DocumentResponse,
)

router = APIRouter(prefix="/documents", tags=["knowledge base"])
_staff_only = require_roles(UserRole.ADMIN, UserRole.MODERATOR)
StaffOnly = Annotated[User, Depends(_staff_only)]
DbSession = Annotated[Session, Depends(get_db)]
_DUPLICATE_CHECKSUM_CONSTRAINT = "uq_documents_active_checksum"


def _is_duplicate_checksum_conflict(error: IntegrityError) -> bool:
    return _DUPLICATE_CHECKSUM_CONSTRAINT in str(error.orig)


def _document_space_ids(session: Session, document_ids: list[str]) -> dict[str, list[str]]:
    if not document_ids:
        return {}
    assignments: dict[str, list[str]] = {document_id: [] for document_id in document_ids}
    rows = session.execute(
        select(
            DocumentKnowledgeBaseAssignment.document_id,
            DocumentKnowledgeBaseAssignment.knowledge_base_id,
        )
        .where(DocumentKnowledgeBaseAssignment.document_id.in_(document_ids))
        .order_by(
            DocumentKnowledgeBaseAssignment.document_id,
            DocumentKnowledgeBaseAssignment.knowledge_base_id,
        )
    )
    for document_id, knowledge_base_id in rows:
        assignments[document_id].append(knowledge_base_id)
    return assignments


def _document_public(
    document: Document, *, knowledge_base_ids: list[str] | None = None
) -> DocumentPublic:
    space_ids = list(knowledge_base_ids or [])
    if document.knowledge_base_id and document.knowledge_base_id not in space_ids:
        # Compatibility for rows created before the membership migration.
        space_ids.insert(0, document.knowledge_base_id)
    return DocumentPublic(
        id=document.id,
        knowledge_base_id=space_ids[0] if space_ids else None,
        knowledge_base_ids=space_ids,
        title=document.title,
        filename=document.filename,
        version=document.version,
        checksum=document.checksum,
        status=document.status.value,
        mime_type=document.mime_type,
        page_count=document.page_count,
        chunk_count=document.chunk_count,
        parser_name=document.parser_name,
        embedding_index_version=document.active_embedding_index_version,
        indexed_at=document.indexed_at,
        failure_reason=document.failure_detail,
        created_at=document.created_at,
    )


def _document_or_404(session: Session, document_id: str) -> Document:
    document = session.get(Document, document_id)
    if document is None or document.status == DocumentStatus.DELETED:
        raise HTTPException(status_code=404, detail="Document not found")
    return document


@router.post("", response_model=DocumentResponse, status_code=status.HTTP_202_ACCEPTED)
async def upload_document(
    current_user: StaffOnly,
    session: DbSession,
    file: Annotated[UploadFile, File(...)],
    knowledge_base_id: Annotated[str | None, Form(min_length=1, max_length=36)] = None,
    title: Annotated[str, Form(max_length=500)] = "",
    collection: Annotated[str, Form(max_length=120)] = "default",
    language: Annotated[str | None, Form(max_length=32)] = None,
) -> DocumentResponse:
    """Store an upload privately and enqueue it; the worker performs parsing."""

    settings = get_settings()
    content = await file.read(settings.max_upload_bytes + 1)
    await file.close()
    try:
        if knowledge_base_id:
            space = ensure_space_access(
                session,
                knowledge_base_id=knowledge_base_id,
                user=current_user,
                require_published=False,
            )
        else:
            space = None
        if space is not None and space.status == KnowledgeBaseStatus.ARCHIVED:
            raise ValueError("Archived knowledge bases cannot accept new documents")
        upload = validate_upload(
            filename=file.filename,
            declared_media_type=file.content_type,
            content=content,
            maximum_bytes=settings.max_upload_bytes,
        )
        document = create_queued_document(
            session,
            upload=upload,
            title=title,
            created_by=current_user,
            storage=DocumentStorage(settings.document_storage_path),
            knowledge_base_id=knowledge_base_id,
            collection=collection,
            language=language,
        )
        session.commit()
        session.refresh(document)
    except DuplicateDocumentError as error:
        session.rollback()
        raise HTTPException(status_code=409, detail=str(error)) from error
    except IntegrityError as error:
        session.rollback()
        if _is_duplicate_checksum_conflict(error):
            raise HTTPException(
                status_code=409,
                detail="An identical document is already present in the ingested document library",
            ) from error
        raise
    except UploadValidationError as error:
        session.rollback()
        raise HTTPException(status_code=422, detail=str(error)) from error
    except ValueError as error:
        session.rollback()
        raise HTTPException(status_code=409, detail=str(error)) from error
    except (KnowledgeBaseAccessError, LookupError) as error:
        session.rollback()
        raise HTTPException(status_code=403, detail="Knowledge base is not available") from error
    except Exception:
        session.rollback()
        raise
    return DocumentResponse(
        document=_document_public(
            document, knowledge_base_ids=_document_space_ids(session, [document.id])[document.id]
        )
    )


@router.get("", response_model=DocumentListResponse)
def list_documents(
    current_user: StaffOnly,
    session: DbSession,
    limit: Annotated[int, Query(ge=1, le=100)] = 100,
) -> DocumentListResponse:
    del current_user
    documents = list(
        session.scalars(
            select(Document)
            .where(Document.status != DocumentStatus.DELETED)
            .order_by(Document.updated_at.desc(), Document.id.desc())
            .limit(limit)
        )
    )
    space_ids = _document_space_ids(session, [document.id for document in documents])
    return DocumentListResponse(
        items=[
            _document_public(document, knowledge_base_ids=space_ids[document.id])
            for document in documents
        ]
    )


@router.get("/{document_id}", response_model=DocumentResponse)
def read_document(
    document_id: str,
    current_user: StaffOnly,
    session: DbSession,
) -> DocumentResponse:
    del current_user
    document = _document_or_404(session, document_id)
    return DocumentResponse(
        document=_document_public(
            document, knowledge_base_ids=_document_space_ids(session, [document.id])[document.id]
        )
    )


@router.post("/{document_id}/assign", response_model=DocumentResponse)
def assign_document(
    document_id: str,
    payload: DocumentAssignmentRequest,
    current_user: StaffOnly,
    session: DbSession,
) -> DocumentResponse:
    document = _document_or_404(session, document_id)
    try:
        space = ensure_space_access(
            session,
            knowledge_base_id=payload.knowledge_base_id,
            user=current_user,
            require_published=False,
        )
        assign_document_to_space(session, document=document, space=space, actor=current_user)
        session.commit()
        session.refresh(document)
    except (DocumentAssignmentError, ValueError) as error:
        session.rollback()
        raise HTTPException(status_code=409, detail=str(error)) from error
    except (KnowledgeBaseAccessError, LookupError) as error:
        session.rollback()
        raise HTTPException(status_code=403, detail="Knowledge base is not available") from error
    return DocumentResponse(
        document=_document_public(
            document, knowledge_base_ids=_document_space_ids(session, [document.id])[document.id]
        )
    )


@router.post("/{document_id}/unassign", response_model=DocumentResponse)
def unassign_document(
    document_id: str,
    payload: DocumentAssignmentRequest,
    current_user: StaffOnly,
    session: DbSession,
) -> DocumentResponse:
    document = _document_or_404(session, document_id)
    try:
        space = ensure_space_access(
            session,
            knowledge_base_id=payload.knowledge_base_id,
            user=current_user,
            require_published=False,
        )
        unassign_document_from_space(session, document=document, space=space, actor=current_user)
        session.commit()
        session.refresh(document)
    except (DocumentAssignmentError, ValueError) as error:
        session.rollback()
        raise HTTPException(status_code=409, detail=str(error)) from error
    except (KnowledgeBaseAccessError, LookupError) as error:
        session.rollback()
        raise HTTPException(status_code=403, detail="Knowledge base is not available") from error
    return DocumentResponse(
        document=_document_public(
            document, knowledge_base_ids=_document_space_ids(session, [document.id])[document.id]
        )
    )


@router.get("/{document_id}/preview", response_model=DocumentPreviewResponse)
def preview_document(
    document_id: str,
    current_user: StaffOnly,
    session: DbSession,
) -> DocumentPreviewResponse:
    del current_user
    document = _document_or_404(session, document_id)
    chunks = list(
        session.scalars(
            select(DocumentChunk)
            .where(DocumentChunk.document_id == document.id)
            .order_by(DocumentChunk.chunk_index)
            .limit(100)
        )
    )
    preview_chunks = [
        DocumentChunkPreview(
            id=chunk.id,
            page_number=chunk.page_number,
            page_end=chunk.page_end,
            section_title=chunk.section_title,
            chunk_index=chunk.chunk_index,
            content=chunk.content[:4_000],
            token_count=chunk.token_count,
        )
        for chunk in chunks
    ]
    return DocumentPreviewResponse(
        document=_document_public(
            document, knowledge_base_ids=_document_space_ids(session, [document.id])[document.id]
        ),
        extracted_text="\n\n".join(chunk.content for chunk in chunks)[:20_000],
        chunks=preview_chunks,
    )


@router.post(
    "/{document_id}/reindex", response_model=DocumentResponse, status_code=status.HTTP_202_ACCEPTED
)
def reindex_document(
    document_id: str,
    current_user: StaffOnly,
    session: DbSession,
) -> DocumentResponse:
    document = _document_or_404(session, document_id)
    try:
        queue_reindex(session, document=document, actor=current_user)
        session.commit()
        session.refresh(document)
    except ValueError as error:
        session.rollback()
        raise HTTPException(status_code=409, detail=str(error)) from error
    return DocumentResponse(
        document=_document_public(
            document, knowledge_base_ids=_document_space_ids(session, [document.id])[document.id]
        )
    )


@router.post("/{document_id}/disable", response_model=DocumentResponse)
def disable_document_route(
    document_id: str,
    current_user: StaffOnly,
    session: DbSession,
) -> DocumentResponse:
    document = _document_or_404(session, document_id)
    disable_document(session, document=document, actor=current_user)
    session.commit()
    session.refresh(document)
    return DocumentResponse(
        document=_document_public(
            document, knowledge_base_ids=_document_space_ids(session, [document.id])[document.id]
        )
    )


@router.delete("/{document_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_document_route(
    document_id: str,
    current_user: StaffOnly,
    session: DbSession,
) -> None:
    document = _document_or_404(session, document_id)
    delete_document(
        session,
        document=document,
        actor=current_user,
        storage=DocumentStorage(get_settings().document_storage_path),
    )
    session.commit()
