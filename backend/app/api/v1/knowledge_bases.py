"""Knowledge-base space access and review-gated submission endpoints."""

from __future__ import annotations

from typing import Annotated, NoReturn

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile, status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.api.dependencies import get_current_user, require_roles
from app.audit.service import record_audit_event
from app.core.config import get_settings
from app.db.session import get_db
from app.ingestion.normalization import normalize_document
from app.ingestion.parsers import DocumentParseError, parse_document
from app.ingestion.service import DuplicateDocumentError, create_pending_review_document
from app.ingestion.storage import DocumentStorage, UploadValidationError, validate_upload
from app.knowledge_bases.service import (
    KnowledgeBaseAccessError,
    KnowledgeBaseNotFoundError,
    KnowledgeBaseRequestTransitionError,
    accessible_spaces,
    approve_request,
    archive_space,
    begin_review,
    create_request,
    create_space,
    ensure_space_access,
    get_request_for_requester,
    get_request_for_reviewer,
    grant_membership,
    is_reviewer,
    is_staff,
    publish_space,
    reject_request,
    remove_request_document,
    request_changes,
    retry_request_processing,
    revoke_membership,
    submit_request,
    update_request,
    update_space,
)
from app.models.domain import (
    Document,
    KnowledgeBase,
    KnowledgeBaseMembership,
    KnowledgeBaseRequest,
    KnowledgeBaseRequestEvent,
)
from app.models.enums import KnowledgeBaseRequestState
from app.models.user import User, UserRole
from app.schemas.knowledge_bases import (
    KnowledgeBaseCreate,
    KnowledgeBaseListResponse,
    KnowledgeBaseMembershipInput,
    KnowledgeBaseMembershipListResponse,
    KnowledgeBaseMembershipPublic,
    KnowledgeBasePatch,
    KnowledgeBasePublic,
    KnowledgeBaseRequestAction,
    KnowledgeBaseRequestCreate,
    KnowledgeBaseRequestDetail,
    KnowledgeBaseRequestEventPublic,
    KnowledgeBaseRequestListResponse,
    KnowledgeBaseRequestPatch,
    KnowledgeBaseRequestPublic,
    KnowledgeBaseRequestResponse,
    KnowledgeBaseResponse,
    KnowledgeBaseReviewCapabilities,
    PendingRequestDocumentPreview,
    PendingRequestDocumentPublic,
)

router = APIRouter(tags=["knowledge-base spaces and review"])
CurrentUser = Annotated[User, Depends(get_current_user)]
StaffOnly = Annotated[User, Depends(require_roles(UserRole.ADMIN, UserRole.MODERATOR))]
ReviewerOnly = Annotated[
    User, Depends(require_roles(UserRole.ADMIN, UserRole.MODERATOR, UserRole.REVIEW_AGENT))
]
DbSession = Annotated[Session, Depends(get_db)]

_DUPLICATE_CHECKSUM_CONSTRAINT = "uq_documents_active_checksum"


def _is_duplicate_checksum_conflict(error: IntegrityError) -> bool:
    return _DUPLICATE_CHECKSUM_CONSTRAINT in str(error.orig)


def _space_public(space: KnowledgeBase) -> KnowledgeBasePublic:
    from app.knowledge_bases.settings import ingestion_settings, retrieval_settings

    return KnowledgeBasePublic(
        id=space.id,
        name=space.name,
        description=space.description,
        visibility=space.visibility,
        status=space.status,
        owner_id=space.owner_id,
        ingestion_settings=ingestion_settings(space),
        retrieval_settings=retrieval_settings(space),
        published_at=space.published_at,
        created_at=space.created_at,
        updated_at=space.updated_at,
    )


def _document_public(document: Document) -> PendingRequestDocumentPublic:
    return PendingRequestDocumentPublic(
        id=document.id,
        title=document.title,
        filename=document.filename,
        mime_type=document.mime_type,
        checksum=document.checksum,
        status=document.status,
        injection_risk_score=document.injection_risk_score,
        failure_reason=document.failure_detail,
        created_at=document.created_at,
    )


def _request_public(request: KnowledgeBaseRequest) -> KnowledgeBaseRequestPublic:
    return KnowledgeBaseRequestPublic(
        id=request.id,
        name=request.name,
        description=request.description,
        requested_visibility=request.requested_visibility,
        state=request.state,
        requester_id=request.requester_id,
        reviewer_id=request.reviewer_id,
        review_reason=request.review_reason,
        knowledge_base_id=request.knowledge_base_id,
        validation=dict(request.validation_json or {}),
        submitted_at=request.submitted_at,
        reviewed_at=request.reviewed_at,
        created_at=request.created_at,
        updated_at=request.updated_at,
    )


def _request_detail(session: Session, request: KnowledgeBaseRequest) -> KnowledgeBaseRequestDetail:
    documents = list(
        session.scalars(
            select(Document)
            .where(Document.knowledge_base_request_id == request.id)
            .order_by(Document.created_at, Document.id)
        )
    )
    events = list(
        session.scalars(
            select(KnowledgeBaseRequestEvent)
            .where(KnowledgeBaseRequestEvent.request_id == request.id)
            .order_by(KnowledgeBaseRequestEvent.created_at, KnowledgeBaseRequestEvent.id)
        )
    )
    return KnowledgeBaseRequestDetail(
        **_request_public(request).model_dump(),
        documents=[_document_public(document) for document in documents],
        events=[
            KnowledgeBaseRequestEventPublic(
                id=event.id,
                previous_state=event.previous_state,
                new_state=event.new_state,
                actor_type=event.actor_type.value,
                reason=event.reason,
                created_at=event.created_at,
            )
            for event in events
        ],
    )


def _raise_workflow_error(error: Exception) -> NoReturn:
    if isinstance(error, KnowledgeBaseNotFoundError):
        raise HTTPException(status_code=404, detail="Knowledge-base resource not found") from error
    if isinstance(error, KnowledgeBaseAccessError):
        raise HTTPException(status_code=403, detail=str(error)) from error
    if isinstance(error, KnowledgeBaseRequestTransitionError):
        raise HTTPException(status_code=409, detail=str(error)) from error
    raise error


@router.get("/knowledge-bases", response_model=KnowledgeBaseListResponse)
def list_knowledge_bases(
    current_user: CurrentUser, session: DbSession
) -> KnowledgeBaseListResponse:
    if is_staff(current_user):
        spaces = list(
            session.scalars(select(KnowledgeBase).order_by(KnowledgeBase.name, KnowledgeBase.id))
        )
    else:
        spaces = accessible_spaces(session, user=current_user)
    return KnowledgeBaseListResponse(items=[_space_public(space) for space in spaces])


@router.get("/knowledge-bases/{knowledge_base_id}", response_model=KnowledgeBaseResponse)
def read_knowledge_base(
    knowledge_base_id: str, current_user: CurrentUser, session: DbSession
) -> KnowledgeBaseResponse:
    try:
        space = ensure_space_access(
            session, knowledge_base_id=knowledge_base_id, user=current_user, require_published=True
        )
    except (KnowledgeBaseAccessError, KnowledgeBaseNotFoundError) as error:
        _raise_workflow_error(error)
    return KnowledgeBaseResponse(knowledge_base=_space_public(space))


@router.post(
    "/knowledge-bases", response_model=KnowledgeBaseResponse, status_code=status.HTTP_201_CREATED
)
def create_knowledge_base(
    payload: KnowledgeBaseCreate, current_user: StaffOnly, session: DbSession
) -> KnowledgeBaseResponse:
    try:
        space = create_space(session, payload=payload, actor=current_user)
        session.commit()
        session.refresh(space)
    except Exception as error:
        session.rollback()
        _raise_workflow_error(error)
    return KnowledgeBaseResponse(knowledge_base=_space_public(space))


@router.patch("/knowledge-bases/{knowledge_base_id}", response_model=KnowledgeBaseResponse)
def patch_knowledge_base(
    knowledge_base_id: str,
    payload: KnowledgeBasePatch,
    current_user: StaffOnly,
    session: DbSession,
) -> KnowledgeBaseResponse:
    try:
        space = ensure_space_access(
            session, knowledge_base_id=knowledge_base_id, user=current_user, require_published=False
        )
        update_space(session, space=space, payload=payload, actor=current_user)
        session.commit()
        session.refresh(space)
    except Exception as error:
        session.rollback()
        _raise_workflow_error(error)
    return KnowledgeBaseResponse(knowledge_base=_space_public(space))


@router.post("/knowledge-bases/{knowledge_base_id}/publish", response_model=KnowledgeBaseResponse)
def publish_knowledge_base(
    knowledge_base_id: str, current_user: StaffOnly, session: DbSession
) -> KnowledgeBaseResponse:
    try:
        space = ensure_space_access(
            session, knowledge_base_id=knowledge_base_id, user=current_user, require_published=False
        )
        publish_space(session, space=space, actor=current_user)
        session.commit()
        session.refresh(space)
    except Exception as error:
        session.rollback()
        _raise_workflow_error(error)
    return KnowledgeBaseResponse(knowledge_base=_space_public(space))


@router.post("/knowledge-bases/{knowledge_base_id}/archive", response_model=KnowledgeBaseResponse)
def archive_knowledge_base(
    knowledge_base_id: str, current_user: StaffOnly, session: DbSession
) -> KnowledgeBaseResponse:
    try:
        space = ensure_space_access(
            session, knowledge_base_id=knowledge_base_id, user=current_user, require_published=False
        )
        archive_space(session, space=space, actor=current_user)
        session.commit()
        session.refresh(space)
    except Exception as error:
        session.rollback()
        _raise_workflow_error(error)
    return KnowledgeBaseResponse(knowledge_base=_space_public(space))


@router.post(
    "/knowledge-bases/{knowledge_base_id}/memberships", status_code=status.HTTP_204_NO_CONTENT
)
def grant_knowledge_base_membership(
    knowledge_base_id: str,
    payload: KnowledgeBaseMembershipInput,
    current_user: StaffOnly,
    session: DbSession,
) -> None:
    try:
        space = ensure_space_access(
            session, knowledge_base_id=knowledge_base_id, user=current_user, require_published=False
        )
        user_id = payload.user_id
        if payload.email is not None:
            target = session.scalar(select(User).where(User.email == str(payload.email)))
            if target is None:
                raise KnowledgeBaseNotFoundError("User not found")
            user_id = target.id
        if user_id is None:  # pragma: no cover - schema guarantees one reference
            raise KnowledgeBaseNotFoundError("User not found")
        grant_membership(session, space=space, user_id=user_id, actor=current_user)
        session.commit()
    except Exception as error:
        session.rollback()
        _raise_workflow_error(error)


@router.get(
    "/knowledge-bases/{knowledge_base_id}/memberships",
    response_model=KnowledgeBaseMembershipListResponse,
)
def list_knowledge_base_memberships(
    knowledge_base_id: str,
    current_user: StaffOnly,
    session: DbSession,
) -> KnowledgeBaseMembershipListResponse:
    try:
        space = ensure_space_access(
            session, knowledge_base_id=knowledge_base_id, user=current_user, require_published=False
        )
    except (KnowledgeBaseAccessError, KnowledgeBaseNotFoundError) as error:
        _raise_workflow_error(error)
    memberships = list(
        session.execute(
            select(KnowledgeBaseMembership, User)
            .join(User, User.id == KnowledgeBaseMembership.user_id)
            .where(KnowledgeBaseMembership.knowledge_base_id == space.id)
            .order_by(User.email, KnowledgeBaseMembership.id)
        )
    )
    return KnowledgeBaseMembershipListResponse(
        items=[
            KnowledgeBaseMembershipPublic(
                id=membership.id,
                user_id=membership.user_id,
                email=user.email,
                display_name=user.display_name,
                created_by=membership.created_by,
                created_at=membership.created_at,
            )
            for membership, user in memberships
        ]
    )


@router.delete(
    "/knowledge-bases/{knowledge_base_id}/memberships/{membership_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
def revoke_knowledge_base_membership(
    knowledge_base_id: str,
    membership_id: str,
    current_user: StaffOnly,
    session: DbSession,
) -> None:
    try:
        space = ensure_space_access(
            session, knowledge_base_id=knowledge_base_id, user=current_user, require_published=False
        )
        membership = session.get(KnowledgeBaseMembership, membership_id)
        if membership is None:
            raise KnowledgeBaseNotFoundError("Knowledge-base membership not found")
        revoke_membership(session, space=space, membership=membership, actor=current_user)
        session.commit()
    except Exception as error:
        session.rollback()
        _raise_workflow_error(error)


@router.get("/knowledge-base-requests/mine", response_model=KnowledgeBaseRequestListResponse)
def list_my_knowledge_base_requests(
    current_user: CurrentUser, session: DbSession
) -> KnowledgeBaseRequestListResponse:
    requests = list(
        session.scalars(
            select(KnowledgeBaseRequest)
            .where(KnowledgeBaseRequest.requester_id == current_user.id)
            .order_by(KnowledgeBaseRequest.updated_at.desc(), KnowledgeBaseRequest.id.desc())
        )
    )
    return KnowledgeBaseRequestListResponse(
        items=[_request_public(request) for request in requests]
    )


@router.get(
    "/knowledge-base-requests/review-queue", response_model=KnowledgeBaseRequestListResponse
)
def review_queue(
    current_user: ReviewerOnly, session: DbSession
) -> KnowledgeBaseRequestListResponse:
    if not is_reviewer(current_user):  # pragma: no cover - dependency guard
        raise HTTPException(status_code=403, detail="Review permission is required")
    requests = list(
        session.scalars(
            select(KnowledgeBaseRequest)
            .where(
                KnowledgeBaseRequest.state.in_(
                    (
                        KnowledgeBaseRequestState.SUBMITTED,
                        KnowledgeBaseRequestState.UNDER_REVIEW,
                        KnowledgeBaseRequestState.PROCESSING,
                        KnowledgeBaseRequestState.PROCESSING_FAILED,
                    )
                )
            )
            .order_by(KnowledgeBaseRequest.updated_at.asc(), KnowledgeBaseRequest.id.asc())
        )
    )
    return KnowledgeBaseRequestListResponse(
        items=[_request_public(request) for request in requests]
    )


@router.get(
    "/knowledge-base-requests/review-capabilities",
    response_model=KnowledgeBaseReviewCapabilities,
)
def review_capabilities(current_user: ReviewerOnly) -> KnowledgeBaseReviewCapabilities:
    """Expose the policy-gated approval capability without trusting UI role checks."""

    settings = get_settings()
    return KnowledgeBaseReviewCapabilities(
        can_approve=(
            current_user.role != UserRole.REVIEW_AGENT or settings.review_agent_can_approve
        ),
        can_retry_processing=is_staff(current_user),
    )


@router.post(
    "/knowledge-base-requests",
    response_model=KnowledgeBaseRequestResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_knowledge_base_request(
    payload: KnowledgeBaseRequestCreate, current_user: CurrentUser, session: DbSession
) -> KnowledgeBaseRequestResponse:
    request = create_request(session, payload=payload, requester=current_user)
    session.commit()
    session.refresh(request)
    return KnowledgeBaseRequestResponse(request=_request_detail(session, request))


@router.get("/knowledge-base-requests/{request_id}", response_model=KnowledgeBaseRequestResponse)
def read_knowledge_base_request(
    request_id: str, current_user: CurrentUser, session: DbSession
) -> KnowledgeBaseRequestResponse:
    try:
        request = (
            get_request_for_reviewer(session, request_id=request_id, reviewer=current_user)
            if is_reviewer(current_user)
            else get_request_for_requester(session, request_id=request_id, requester=current_user)
        )
    except Exception as error:
        _raise_workflow_error(error)
    return KnowledgeBaseRequestResponse(request=_request_detail(session, request))


@router.get(
    "/knowledge-base-requests/{request_id}/documents/{document_id}/preview",
    response_model=PendingRequestDocumentPreview,
)
def preview_request_document(
    request_id: str,
    document_id: str,
    current_user: ReviewerOnly,
    session: DbSession,
) -> PendingRequestDocumentPreview:
    """Return bounded parsed text for an authorized reviewer, never raw bytes."""

    try:
        request = get_request_for_reviewer(session, request_id=request_id, reviewer=current_user)
        document = session.scalar(
            select(Document).where(
                Document.id == document_id,
                Document.knowledge_base_request_id == request.id,
            )
        )
        if document is None:
            raise KnowledgeBaseNotFoundError("Pending document not found")
        normalized = normalize_document(
            parse_document(
                DocumentStorage(get_settings().document_storage_path).path_for(
                    document.storage_path
                ),
                media_type=document.mime_type,
            )
        )
        extracted_text = "\n\n".join(page.markdown for page in normalized.document.pages)[:20_000]
        record_audit_event(
            session,
            action="knowledge_base_request.document_previewed",
            resource_type="knowledge_base_request",
            resource_id=request.id,
            actor_id=current_user.id,
            metadata={"document_id": document.id, "page_count": len(normalized.document.pages)},
        )
        session.commit()
    except (DocumentParseError, FileNotFoundError, ValueError) as error:
        session.rollback()
        raise HTTPException(
            status_code=422, detail="The pending document could not be rendered for review"
        ) from error
    except Exception as error:
        session.rollback()
        _raise_workflow_error(error)
    return PendingRequestDocumentPreview(
        document=_document_public(document),
        extracted_text=extracted_text,
        page_count=len(normalized.document.pages),
        parser_name=normalized.document.parser_name,
        parser_version=normalized.document.parser_version,
    )


@router.patch("/knowledge-base-requests/{request_id}", response_model=KnowledgeBaseRequestResponse)
def patch_knowledge_base_request(
    request_id: str,
    payload: KnowledgeBaseRequestPatch,
    current_user: CurrentUser,
    session: DbSession,
) -> KnowledgeBaseRequestResponse:
    try:
        request = get_request_for_requester(session, request_id=request_id, requester=current_user)
        update_request(session, request=request, payload=payload, requester=current_user)
        session.commit()
        session.refresh(request)
    except Exception as error:
        session.rollback()
        _raise_workflow_error(error)
    return KnowledgeBaseRequestResponse(request=_request_detail(session, request))


@router.post(
    "/knowledge-base-requests/{request_id}/documents",
    response_model=KnowledgeBaseRequestResponse,
    status_code=status.HTTP_201_CREATED,
)
async def upload_request_document(
    request_id: str,
    current_user: CurrentUser,
    session: DbSession,
    file: Annotated[UploadFile, File(...)],
    title: Annotated[str, Form(max_length=500)] = "",
    language: Annotated[str | None, Form(max_length=32)] = None,
) -> KnowledgeBaseRequestResponse:
    settings = get_settings()
    content = await file.read(settings.max_upload_bytes + 1)
    await file.close()
    try:
        request = get_request_for_requester(session, request_id=request_id, requester=current_user)
        if request.state not in {
            KnowledgeBaseRequestState.DRAFT,
            KnowledgeBaseRequestState.CHANGES_REQUESTED,
        }:
            raise KnowledgeBaseRequestTransitionError(
                "Documents may only be changed while the request is editable"
            )
        upload = validate_upload(
            filename=file.filename,
            declared_media_type=file.content_type,
            content=content,
            maximum_bytes=settings.max_upload_bytes,
        )
        create_pending_review_document(
            session,
            upload=upload,
            title=title,
            created_by=current_user,
            knowledge_base_request_id=request.id,
            storage=DocumentStorage(settings.document_storage_path),
            language=language,
        )
        session.commit()
        session.refresh(request)
    except UploadValidationError as error:
        session.rollback()
        raise HTTPException(status_code=422, detail=str(error)) from error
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
    except Exception as error:
        session.rollback()
        _raise_workflow_error(error)
    return KnowledgeBaseRequestResponse(request=_request_detail(session, request))


@router.delete(
    "/knowledge-base-requests/{request_id}/documents/{document_id}",
    response_model=KnowledgeBaseRequestResponse,
)
def remove_uploaded_request_document(
    request_id: str,
    document_id: str,
    current_user: CurrentUser,
    session: DbSession,
) -> KnowledgeBaseRequestResponse:
    """Let a requester replace an attachment while a submission is editable."""

    try:
        request = get_request_for_requester(session, request_id=request_id, requester=current_user)
        document = session.get(Document, document_id)
        if document is None:
            raise KnowledgeBaseNotFoundError("Pending document not found")
        remove_request_document(
            session,
            request=request,
            document=document,
            requester=current_user,
            storage=DocumentStorage(get_settings().document_storage_path),
        )
        session.commit()
        session.refresh(request)
    except Exception as error:
        session.rollback()
        _raise_workflow_error(error)
    return KnowledgeBaseRequestResponse(request=_request_detail(session, request))


@router.post(
    "/knowledge-base-requests/{request_id}/submit", response_model=KnowledgeBaseRequestResponse
)
def submit_knowledge_base_request(
    request_id: str, current_user: CurrentUser, session: DbSession
) -> KnowledgeBaseRequestResponse:
    try:
        request = get_request_for_requester(session, request_id=request_id, requester=current_user)
        submit_request(session, request=request, requester=current_user)
        session.commit()
        session.refresh(request)
    except Exception as error:
        session.rollback()
        _raise_workflow_error(error)
    return KnowledgeBaseRequestResponse(request=_request_detail(session, request))


@router.post(
    "/knowledge-base-requests/{request_id}/review/start",
    response_model=KnowledgeBaseRequestResponse,
)
def start_knowledge_base_review(
    request_id: str, current_user: ReviewerOnly, session: DbSession
) -> KnowledgeBaseRequestResponse:
    try:
        request = get_request_for_reviewer(session, request_id=request_id, reviewer=current_user)
        begin_review(
            session,
            request=request,
            reviewer=current_user,
            storage=DocumentStorage(get_settings().document_storage_path),
        )
        session.commit()
        session.refresh(request)
    except Exception as error:
        session.rollback()
        _raise_workflow_error(error)
    return KnowledgeBaseRequestResponse(request=_request_detail(session, request))


@router.post(
    "/knowledge-base-requests/{request_id}/review/request-changes",
    response_model=KnowledgeBaseRequestResponse,
)
def request_knowledge_base_changes(
    request_id: str,
    payload: KnowledgeBaseRequestAction,
    current_user: ReviewerOnly,
    session: DbSession,
) -> KnowledgeBaseRequestResponse:
    try:
        request = get_request_for_reviewer(session, request_id=request_id, reviewer=current_user)
        request_changes(session, request=request, reviewer=current_user, reason=payload.reason)
        session.commit()
        session.refresh(request)
    except Exception as error:
        session.rollback()
        _raise_workflow_error(error)
    return KnowledgeBaseRequestResponse(request=_request_detail(session, request))


@router.post(
    "/knowledge-base-requests/{request_id}/review/reject",
    response_model=KnowledgeBaseRequestResponse,
)
def reject_knowledge_base_request(
    request_id: str,
    payload: KnowledgeBaseRequestAction,
    current_user: ReviewerOnly,
    session: DbSession,
) -> KnowledgeBaseRequestResponse:
    try:
        request = get_request_for_reviewer(session, request_id=request_id, reviewer=current_user)
        reject_request(session, request=request, reviewer=current_user, reason=payload.reason)
        session.commit()
        session.refresh(request)
    except Exception as error:
        session.rollback()
        _raise_workflow_error(error)
    return KnowledgeBaseRequestResponse(request=_request_detail(session, request))


@router.post(
    "/knowledge-base-requests/{request_id}/review/approve",
    response_model=KnowledgeBaseRequestResponse,
)
def approve_knowledge_base_request(
    request_id: str,
    current_user: ReviewerOnly,
    session: DbSession,
) -> KnowledgeBaseRequestResponse:
    try:
        request = get_request_for_reviewer(session, request_id=request_id, reviewer=current_user)
        approve_request(
            session,
            request=request,
            reviewer=current_user,
            allow_review_agent_approval=get_settings().review_agent_can_approve,
        )
        session.commit()
        session.refresh(request)
    except Exception as error:
        session.rollback()
        _raise_workflow_error(error)
    return KnowledgeBaseRequestResponse(request=_request_detail(session, request))


@router.post(
    "/knowledge-base-requests/{request_id}/retry-processing",
    response_model=KnowledgeBaseRequestResponse,
)
def retry_knowledge_base_request_processing(
    request_id: str,
    current_user: StaffOnly,
    session: DbSession,
) -> KnowledgeBaseRequestResponse:
    try:
        request = get_request_for_reviewer(session, request_id=request_id, reviewer=current_user)
        retry_request_processing(session, request=request, actor=current_user)
        session.commit()
        session.refresh(request)
    except Exception as error:
        session.rollback()
        _raise_workflow_error(error)
    return KnowledgeBaseRequestResponse(request=_request_detail(session, request))
