"""Application-owned knowledge-base authorization and approval workflow."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from sqlalchemy import exists, or_, select
from sqlalchemy.orm import Session

from app.audit.service import record_audit_event
from app.ingestion.normalization import normalize_document
from app.ingestion.parsers import DocumentParseError, parse_document
from app.ingestion.scanner import scan_document
from app.ingestion.storage import DocumentStorage
from app.knowledge_bases.settings import ingestion_settings as ingestion_settings
from app.knowledge_bases.settings import retrieval_settings as retrieval_settings
from app.models.domain import (
    Document,
    DocumentKnowledgeBaseAssignment,
    IngestionJob,
    KnowledgeBase,
    KnowledgeBaseMembership,
    KnowledgeBaseRequest,
    KnowledgeBaseRequestEvent,
)
from app.models.enums import (
    ActorType,
    DocumentStatus,
    IngestionJobStatus,
    KnowledgeBaseRequestState,
    KnowledgeBaseStatus,
    KnowledgeBaseVisibility,
)
from app.models.user import User, UserRole
from app.schemas.knowledge_bases import (
    KnowledgeBaseCreate,
    KnowledgeBasePatch,
    KnowledgeBaseRequestCreate,
    KnowledgeBaseRequestPatch,
)

_STAFF_ROLES = frozenset({UserRole.ADMIN, UserRole.MODERATOR})
_REVIEW_ROLES = _STAFF_ROLES | frozenset({UserRole.REVIEW_AGENT})


class KnowledgeBaseNotFoundError(LookupError):
    """The requested space or submission does not exist."""


class KnowledgeBaseAccessError(PermissionError):
    """The authenticated actor is not authorized for the requested resource."""


class KnowledgeBaseRequestTransitionError(ValueError):
    """A request state change would bypass the review workflow."""


def is_staff(user: User) -> bool:
    return user.role in _STAFF_ROLES


def is_reviewer(user: User) -> bool:
    return user.role in _REVIEW_ROLES


def _actor_type(user: User | None) -> ActorType:
    return ActorType(user.role.value) if user is not None else ActorType.SYSTEM


def _space_or_raise(session: Session, knowledge_base_id: str) -> KnowledgeBase:
    space = session.get(KnowledgeBase, knowledge_base_id)
    if space is None:
        raise KnowledgeBaseNotFoundError("Knowledge base not found")
    return space


def _request_or_raise(session: Session, request_id: str) -> KnowledgeBaseRequest:
    request = session.get(KnowledgeBaseRequest, request_id)
    if request is None:
        raise KnowledgeBaseNotFoundError("Knowledge-base request not found")
    return request


def accessible_spaces(session: Session, *, user: User) -> list[KnowledgeBase]:
    """Return published spaces that the authenticated user may select."""

    statement = select(KnowledgeBase).where(KnowledgeBase.status == KnowledgeBaseStatus.PUBLISHED)
    if not is_staff(user):
        membership_exists = exists(
            select(KnowledgeBaseMembership.id).where(
                KnowledgeBaseMembership.knowledge_base_id == KnowledgeBase.id,
                KnowledgeBaseMembership.user_id == user.id,
            )
        )
        statement = statement.where(
            or_(
                KnowledgeBase.visibility == KnowledgeBaseVisibility.PUBLIC,
                KnowledgeBase.owner_id == user.id,
                membership_exists,
            )
        )
    return list(session.scalars(statement.order_by(KnowledgeBase.name, KnowledgeBase.id)))


def ensure_space_access(
    session: Session,
    *,
    knowledge_base_id: str,
    user: User,
    require_published: bool = True,
) -> KnowledgeBase:
    """Authorize a user against a persisted space, never a client supplied filter."""

    space = _space_or_raise(session, knowledge_base_id)
    if is_staff(user):
        return space
    if require_published and space.status != KnowledgeBaseStatus.PUBLISHED:
        raise KnowledgeBaseAccessError("Knowledge base is not available")
    if space.visibility == KnowledgeBaseVisibility.PUBLIC:
        return space
    if space.owner_id == user.id:
        return space
    membership = session.scalar(
        select(KnowledgeBaseMembership.id).where(
            KnowledgeBaseMembership.knowledge_base_id == space.id,
            KnowledgeBaseMembership.user_id == user.id,
        )
    )
    if membership is None:
        raise KnowledgeBaseAccessError("Knowledge base is not available")
    return space


def create_space(session: Session, *, payload: KnowledgeBaseCreate, actor: User) -> KnowledgeBase:
    if not is_staff(actor):
        raise KnowledgeBaseAccessError("Only staff can create a published-space draft")
    space = KnowledgeBase(
        name=payload.name,
        description=payload.description,
        visibility=payload.visibility,
        status=KnowledgeBaseStatus.DRAFT,
        owner_id=actor.id if payload.visibility == KnowledgeBaseVisibility.PRIVATE else None,
        created_by=actor.id,
        access_rules_json=dict(payload.access_rules),
        ingestion_settings_json=payload.ingestion_settings.model_dump(),
        retrieval_settings_json=payload.retrieval_settings.model_dump(),
    )
    session.add(space)
    session.flush()
    if space.owner_id:
        _grant_membership(session, space=space, user_id=space.owner_id, actor=actor)
    record_audit_event(
        session,
        action="knowledge_base.created",
        resource_type="knowledge_base",
        resource_id=space.id,
        actor_id=actor.id,
        metadata={"visibility": space.visibility.value, "status": space.status.value},
    )
    return space


def update_space(
    session: Session, *, space: KnowledgeBase, payload: KnowledgeBasePatch, actor: User
) -> KnowledgeBase:
    if not is_staff(actor):
        raise KnowledgeBaseAccessError("Only staff can update a knowledge base")
    if space.status == KnowledgeBaseStatus.ARCHIVED:
        raise KnowledgeBaseRequestTransitionError("Archived spaces cannot be edited")
    if payload.name is not None:
        space.name = payload.name
    if payload.description is not None:
        space.description = payload.description
    if payload.visibility is not None:
        space.visibility = payload.visibility
    if payload.access_rules is not None:
        space.access_rules_json = dict(payload.access_rules)
    if payload.ingestion_settings is not None:
        space.ingestion_settings_json = payload.ingestion_settings.model_dump()
    if payload.retrieval_settings is not None:
        space.retrieval_settings_json = payload.retrieval_settings.model_dump()
    record_audit_event(
        session,
        action="knowledge_base.updated",
        resource_type="knowledge_base",
        resource_id=space.id,
        actor_id=actor.id,
    )
    session.flush()
    return space


def publish_space(session: Session, *, space: KnowledgeBase, actor: User) -> KnowledgeBase:
    if not is_staff(actor):
        raise KnowledgeBaseAccessError("Only staff can publish a knowledge base")
    if space.status not in {KnowledgeBaseStatus.DRAFT, KnowledgeBaseStatus.PROCESSING}:
        raise KnowledgeBaseRequestTransitionError(
            "Knowledge base cannot be published from its state"
        )
    documents = list(
        session.scalars(
            select(Document)
            .join(
                DocumentKnowledgeBaseAssignment,
                DocumentKnowledgeBaseAssignment.document_id == Document.id,
            )
            .where(
                DocumentKnowledgeBaseAssignment.knowledge_base_id == space.id,
                Document.status != DocumentStatus.DELETED,
            )
        )
    )
    # A published space may intentionally have no source memberships.  It is
    # still a valid conversational boundary: deterministic small-talk intents
    # (greetings, thanks, capabilities, and goodbyes) can be answered, while
    # knowledge questions correctly receive the no-evidence response.
    if any(document.status != DocumentStatus.READY for document in documents):
        raise KnowledgeBaseRequestTransitionError(
            "All assigned knowledge-base documents must be ready before publication"
        )
    space.status = KnowledgeBaseStatus.PUBLISHED
    space.published_at = datetime.now(UTC)
    record_audit_event(
        session,
        action="knowledge_base.published",
        resource_type="knowledge_base",
        resource_id=space.id,
        actor_id=actor.id,
        metadata={"document_count": len(documents)},
    )
    session.flush()
    return space


def archive_space(session: Session, *, space: KnowledgeBase, actor: User) -> KnowledgeBase:
    if not is_staff(actor):
        raise KnowledgeBaseAccessError("Only staff can archive a knowledge base")
    space.status = KnowledgeBaseStatus.ARCHIVED
    space.archived_at = datetime.now(UTC)
    record_audit_event(
        session,
        action="knowledge_base.archived",
        resource_type="knowledge_base",
        resource_id=space.id,
        actor_id=actor.id,
    )
    session.flush()
    return space


def grant_membership(
    session: Session, *, space: KnowledgeBase, user_id: str, actor: User
) -> KnowledgeBaseMembership:
    if not is_staff(actor):
        raise KnowledgeBaseAccessError("Only staff can manage knowledge-base access")
    if session.get(User, user_id) is None:
        raise KnowledgeBaseNotFoundError("User not found")
    return _grant_membership(session, space=space, user_id=user_id, actor=actor)


def revoke_membership(
    session: Session, *, space: KnowledgeBase, membership: KnowledgeBaseMembership, actor: User
) -> None:
    if not is_staff(actor):
        raise KnowledgeBaseAccessError("Only staff can manage knowledge-base access")
    if membership.knowledge_base_id != space.id:
        raise KnowledgeBaseNotFoundError("Knowledge-base membership not found")
    record_audit_event(
        session,
        action="knowledge_base.access_revoked",
        resource_type="knowledge_base",
        resource_id=space.id,
        actor_id=actor.id,
        metadata={"grantee_id": membership.user_id},
    )
    session.delete(membership)
    session.flush()


def _grant_membership(
    session: Session, *, space: KnowledgeBase, user_id: str, actor: User
) -> KnowledgeBaseMembership:
    membership = session.scalar(
        select(KnowledgeBaseMembership).where(
            KnowledgeBaseMembership.knowledge_base_id == space.id,
            KnowledgeBaseMembership.user_id == user_id,
        )
    )
    if membership is not None:
        return membership
    membership = KnowledgeBaseMembership(
        knowledge_base_id=space.id,
        user_id=user_id,
        created_by=actor.id,
    )
    session.add(membership)
    record_audit_event(
        session,
        action="knowledge_base.access_granted",
        resource_type="knowledge_base",
        resource_id=space.id,
        actor_id=actor.id,
        metadata={"grantee_id": user_id},
    )
    session.flush()
    return membership


def create_request(
    session: Session, *, payload: KnowledgeBaseRequestCreate, requester: User
) -> KnowledgeBaseRequest:
    request = KnowledgeBaseRequest(
        requester_id=requester.id,
        name=payload.name,
        description=payload.description,
        requested_visibility=payload.requested_visibility,
        access_preferences_json=dict(payload.access_preferences),
    )
    session.add(request)
    session.flush()
    _record_request_event(
        session, request=request, previous_state=None, actor=requester, reason="draft"
    )
    record_audit_event(
        session,
        action="knowledge_base_request.created",
        resource_type="knowledge_base_request",
        resource_id=request.id,
        actor_id=requester.id,
    )
    return request


def get_request_for_requester(
    session: Session, *, request_id: str, requester: User
) -> KnowledgeBaseRequest:
    request = _request_or_raise(session, request_id)
    if request.requester_id != requester.id:
        raise KnowledgeBaseAccessError("Knowledge-base request is not available")
    return request


def get_request_for_reviewer(
    session: Session, *, request_id: str, reviewer: User
) -> KnowledgeBaseRequest:
    request = _request_or_raise(session, request_id)
    if not is_reviewer(reviewer):
        raise KnowledgeBaseAccessError("Review permission is required")
    return request


def update_request(
    session: Session,
    *,
    request: KnowledgeBaseRequest,
    payload: KnowledgeBaseRequestPatch,
    requester: User,
) -> KnowledgeBaseRequest:
    if request.requester_id != requester.id:
        raise KnowledgeBaseAccessError("Knowledge-base request is not available")
    if request.state not in {
        KnowledgeBaseRequestState.DRAFT,
        KnowledgeBaseRequestState.CHANGES_REQUESTED,
    }:
        raise KnowledgeBaseRequestTransitionError(
            "Only draft or changes-requested submissions may change"
        )
    if payload.name is not None:
        request.name = payload.name
    if payload.description is not None:
        request.description = payload.description
    if payload.requested_visibility is not None:
        request.requested_visibility = payload.requested_visibility
    if payload.access_preferences is not None:
        request.access_preferences_json = dict(payload.access_preferences)
    record_audit_event(
        session,
        action="knowledge_base_request.updated",
        resource_type="knowledge_base_request",
        resource_id=request.id,
        actor_id=requester.id,
    )
    session.flush()
    return request


def submit_request(
    session: Session, *, request: KnowledgeBaseRequest, requester: User
) -> KnowledgeBaseRequest:
    if request.requester_id != requester.id:
        raise KnowledgeBaseAccessError("Knowledge-base request is not available")
    if request.state not in {
        KnowledgeBaseRequestState.DRAFT,
        KnowledgeBaseRequestState.CHANGES_REQUESTED,
    }:
        raise KnowledgeBaseRequestTransitionError(
            "Request cannot be submitted from its current state"
        )
    documents = _request_documents(session, request=request)
    if not documents:
        raise KnowledgeBaseRequestTransitionError(
            "At least one document is required before submission"
        )
    if any(document.status != DocumentStatus.PENDING_REVIEW for document in documents):
        raise KnowledgeBaseRequestTransitionError("Only pending-review documents may be submitted")
    request.review_reason = None
    request.reviewer_id = None
    request.submitted_at = datetime.now(UTC)
    _transition_request(
        session,
        request=request,
        new_state=KnowledgeBaseRequestState.SUBMITTED,
        actor=requester,
        reason="submitted_for_review",
    )
    record_audit_event(
        session,
        action="knowledge_base_request.submitted",
        resource_type="knowledge_base_request",
        resource_id=request.id,
        actor_id=requester.id,
        metadata={"document_count": len(documents)},
    )
    return request


def begin_review(
    session: Session,
    *,
    request: KnowledgeBaseRequest,
    reviewer: User,
    storage: DocumentStorage,
) -> KnowledgeBaseRequest:
    if not is_reviewer(reviewer):
        raise KnowledgeBaseAccessError("Review permission is required")
    if request.state not in {
        KnowledgeBaseRequestState.SUBMITTED,
        KnowledgeBaseRequestState.UNDER_REVIEW,
    }:
        raise KnowledgeBaseRequestTransitionError("Only submitted requests can enter review")
    if request.reviewer_id not in {None, reviewer.id} and reviewer.role != UserRole.ADMIN:
        raise KnowledgeBaseAccessError("This submission is assigned to another reviewer")
    request.reviewer_id = reviewer.id
    request.validation_json = _preflight_request_documents(
        session, request=request, storage=storage
    )
    if request.state == KnowledgeBaseRequestState.SUBMITTED:
        _transition_request(
            session,
            request=request,
            new_state=KnowledgeBaseRequestState.UNDER_REVIEW,
            actor=reviewer,
            reason="review_started",
        )
    record_audit_event(
        session,
        action="knowledge_base_request.reviewed",
        resource_type="knowledge_base_request",
        resource_id=request.id,
        actor_id=reviewer.id,
        metadata={"valid": bool(request.validation_json.get("valid", False))},
    )
    return request


def request_changes(
    session: Session, *, request: KnowledgeBaseRequest, reviewer: User, reason: str | None
) -> KnowledgeBaseRequest:
    _require_active_review(request=request, reviewer=reviewer)
    if not reason:
        raise KnowledgeBaseRequestTransitionError("A reason is required when requesting changes")
    request.review_reason = reason
    request.reviewed_at = datetime.now(UTC)
    _transition_request(
        session,
        request=request,
        new_state=KnowledgeBaseRequestState.CHANGES_REQUESTED,
        actor=reviewer,
        reason=reason,
    )
    _audit_review_decision(session, request=request, reviewer=reviewer, action="changes_requested")
    return request


def reject_request(
    session: Session, *, request: KnowledgeBaseRequest, reviewer: User, reason: str | None
) -> KnowledgeBaseRequest:
    _require_active_review(request=request, reviewer=reviewer)
    if not reason:
        raise KnowledgeBaseRequestTransitionError("A reason is required when rejecting a request")
    request.review_reason = reason
    request.reviewed_at = datetime.now(UTC)
    _transition_request(
        session,
        request=request,
        new_state=KnowledgeBaseRequestState.REJECTED,
        actor=reviewer,
        reason=reason,
    )
    _audit_review_decision(session, request=request, reviewer=reviewer, action="rejected")
    return request


def approve_request(
    session: Session,
    *,
    request: KnowledgeBaseRequest,
    reviewer: User,
    allow_review_agent_approval: bool,
) -> KnowledgeBaseRequest:
    if (
        request.state
        in {
            KnowledgeBaseRequestState.PROCESSING,
            KnowledgeBaseRequestState.READY,
        }
        and request.knowledge_base_id
    ):
        # A retried approval request cannot create a second space or queue a
        # second ingestion job.  The persisted processing state is the
        # idempotent outcome of the first approval.
        return request
    _require_active_review(request=request, reviewer=reviewer)
    if reviewer.role == UserRole.REVIEW_AGENT and not allow_review_agent_approval:
        raise KnowledgeBaseAccessError("Review-agent approval is disabled by governance policy")
    if not bool(request.validation_json.get("valid", False)):
        raise KnowledgeBaseRequestTransitionError(
            "A successful file validation is required before approval"
        )
    documents = _request_documents(session, request=request)
    if not documents:
        raise KnowledgeBaseRequestTransitionError("A request without documents cannot be approved")
    _transition_request(
        session,
        request=request,
        new_state=KnowledgeBaseRequestState.APPROVED,
        actor=reviewer,
        reason="approved",
    )
    request.reviewed_at = datetime.now(UTC)
    request.review_reason = None
    space = KnowledgeBase(
        name=request.name,
        description=request.description,
        visibility=request.requested_visibility,
        status=KnowledgeBaseStatus.PROCESSING,
        owner_id=request.requester_id,
        created_by=reviewer.id,
        access_rules_json=dict(request.access_preferences_json),
    )
    session.add(space)
    session.flush()
    request.knowledge_base_id = space.id
    _grant_membership(session, space=space, user_id=request.requester_id, actor=reviewer)
    for document in documents:
        document.knowledge_base_id = space.id
        session.add(
            DocumentKnowledgeBaseAssignment(
                document_id=document.id,
                knowledge_base_id=space.id,
                created_by=reviewer.id,
            )
        )
        document.status = DocumentStatus.QUEUED
        document.failure_code = None
        document.failure_detail = None
        job = session.scalar(select(IngestionJob).where(IngestionJob.document_id == document.id))
        if job is None:
            session.add(IngestionJob(document_id=document.id, status=IngestionJobStatus.QUEUED))
        else:
            job.status = IngestionJobStatus.QUEUED
            job.leased_until = None
            job.last_error_code = None
            job.last_error_detail = None
    _transition_request(
        session,
        request=request,
        new_state=KnowledgeBaseRequestState.PROCESSING,
        actor=reviewer,
        reason="approved_documents_queued",
    )
    _audit_review_decision(session, request=request, reviewer=reviewer, action="approved")
    return request


def remove_request_document(
    session: Session,
    *,
    request: KnowledgeBaseRequest,
    document: Document,
    requester: User,
    storage: DocumentStorage,
) -> None:
    """Remove an unsubmitted/revision attachment without touching active corpora."""

    if request.requester_id != requester.id:
        raise KnowledgeBaseAccessError("Knowledge-base request is not available")
    if request.state not in {
        KnowledgeBaseRequestState.DRAFT,
        KnowledgeBaseRequestState.CHANGES_REQUESTED,
    }:
        raise KnowledgeBaseRequestTransitionError(
            "Documents may only be changed while the request is editable"
        )
    if (
        document.knowledge_base_request_id != request.id
        or document.status == DocumentStatus.DELETED
    ):
        raise KnowledgeBaseNotFoundError("Pending document not found")
    if document.status != DocumentStatus.PENDING_REVIEW:
        raise KnowledgeBaseRequestTransitionError("Only pending-review documents may be removed")
    storage.delete(document.storage_path)
    document.status = DocumentStatus.DELETED
    record_audit_event(
        session,
        action="knowledge_base_request.document_removed",
        resource_type="knowledge_base_request",
        resource_id=request.id,
        actor_id=requester.id,
        metadata={"document_id": document.id},
    )
    session.flush()


def retry_request_processing(
    session: Session,
    *,
    request: KnowledgeBaseRequest,
    actor: User,
) -> KnowledgeBaseRequest:
    """Requeue failed approved attachments without creating another space.

    A retry remains staff-controlled. It is intentionally unavailable for a
    missing space or an altered/deleted attachment because those conditions
    require a human investigation rather than silent provenance changes.
    """

    if not is_staff(actor):
        raise KnowledgeBaseAccessError("Only staff can retry request processing")
    if request.state != KnowledgeBaseRequestState.PROCESSING_FAILED:
        raise KnowledgeBaseRequestTransitionError("Only failed processing requests can be retried")
    if not request.knowledge_base_id:
        raise KnowledgeBaseRequestTransitionError("The failed request has no space to retry")
    space = session.get(KnowledgeBase, request.knowledge_base_id)
    if space is None:
        raise KnowledgeBaseRequestTransitionError("The failed request space is no longer available")
    documents = _request_documents(session, request=request)
    failed_documents = [
        document for document in documents if document.status == DocumentStatus.FAILED
    ]
    if not failed_documents:
        raise KnowledgeBaseRequestTransitionError("No failed documents are available to retry")
    if any(
        document.status in {DocumentStatus.DELETED, DocumentStatus.DISABLED}
        for document in documents
    ):
        raise KnowledgeBaseRequestTransitionError(
            "Disabled or deleted documents require a new reviewed submission"
        )

    space.status = KnowledgeBaseStatus.PROCESSING
    space.archived_at = None
    for document in failed_documents:
        document.status = DocumentStatus.QUEUED
        document.failure_code = None
        document.failure_detail = None
        job = session.scalar(select(IngestionJob).where(IngestionJob.document_id == document.id))
        if job is None:
            job = IngestionJob(document_id=document.id)
            session.add(job)
        job.status = IngestionJobStatus.QUEUED
        job.leased_until = None
        job.last_error_code = None
        job.last_error_detail = None
    _transition_request(
        session,
        request=request,
        new_state=KnowledgeBaseRequestState.PROCESSING,
        actor=actor,
        reason="processing_retry_requested",
    )
    record_audit_event(
        session,
        action="knowledge_base_request.processing_retry_requested",
        resource_type="knowledge_base_request",
        resource_id=request.id,
        actor_id=actor.id,
        metadata={"retried_document_count": len(failed_documents)},
    )
    return request


def finalize_request_processing(session: Session, *, request_id: str) -> None:
    """Publish an approved private space only once every approved document succeeds."""

    request = session.get(KnowledgeBaseRequest, request_id)
    if request is None or request.state != KnowledgeBaseRequestState.PROCESSING:
        return
    documents = _request_documents(session, request=request)
    if any(document.status == DocumentStatus.FAILED for document in documents):
        if request.knowledge_base_id:
            space = session.get(KnowledgeBase, request.knowledge_base_id)
            if space is not None:
                space.status = KnowledgeBaseStatus.ARCHIVED
                space.archived_at = datetime.now(UTC)
        _transition_request(
            session,
            request=request,
            new_state=KnowledgeBaseRequestState.PROCESSING_FAILED,
            actor=None,
            reason="ingestion_failed",
        )
        record_audit_event(
            session,
            action="knowledge_base_request.processing_failed",
            resource_type="knowledge_base_request",
            resource_id=request.id,
            metadata={"document_count": len(documents)},
        )
        return
    if not documents or any(document.status != DocumentStatus.READY for document in documents):
        return
    space = (
        session.get(KnowledgeBase, request.knowledge_base_id) if request.knowledge_base_id else None
    )
    if space is None:
        _transition_request(
            session,
            request=request,
            new_state=KnowledgeBaseRequestState.PROCESSING_FAILED,
            actor=None,
            reason="space_missing",
        )
        return
    space.status = KnowledgeBaseStatus.PUBLISHED
    space.published_at = datetime.now(UTC)
    _transition_request(
        session,
        request=request,
        new_state=KnowledgeBaseRequestState.READY,
        actor=None,
        reason="documents_indexed",
    )
    record_audit_event(
        session,
        action="knowledge_base_request.ready",
        resource_type="knowledge_base_request",
        resource_id=request.id,
        metadata={"document_count": len(documents), "knowledge_base_id": space.id},
    )


def purge_expired_pending_review_documents(
    session: Session,
    *,
    storage: DocumentStorage,
    retention_days: int,
) -> int:
    """Remove only rejected/archived pending files after the configured retention.

    Request and audit records remain for accountability. This never operates
    on an approved attachment because approval moves it to ``QUEUED`` and
    associates it with a real knowledge base first.
    """

    if retention_days < 0:
        raise ValueError("Pending-review retention must not be negative")
    cutoff = datetime.now(UTC) - timedelta(days=retention_days)
    documents = list(
        session.scalars(
            select(Document)
            .join(
                KnowledgeBaseRequest,
                KnowledgeBaseRequest.id == Document.knowledge_base_request_id,
            )
            .where(
                Document.status == DocumentStatus.PENDING_REVIEW,
                KnowledgeBaseRequest.state.in_(
                    (KnowledgeBaseRequestState.REJECTED, KnowledgeBaseRequestState.ARCHIVED)
                ),
                KnowledgeBaseRequest.updated_at < cutoff,
            )
        )
    )
    for document in documents:
        storage.delete(document.storage_path)
        document.status = DocumentStatus.DELETED
        record_audit_event(
            session,
            action="knowledge_base_request.pending_document_purged",
            resource_type="knowledge_base_request",
            resource_id=document.knowledge_base_request_id or "unknown",
            metadata={"document_id": document.id, "retention_days": retention_days},
        )
    session.flush()
    return len(documents)


def _request_documents(session: Session, *, request: KnowledgeBaseRequest) -> list[Document]:
    return list(
        session.scalars(
            select(Document)
            .where(
                Document.knowledge_base_request_id == request.id,
                Document.status != DocumentStatus.DELETED,
            )
            .order_by(Document.created_at, Document.id)
        )
    )


def _preflight_request_documents(
    session: Session, *, request: KnowledgeBaseRequest, storage: DocumentStorage
) -> dict[str, object]:
    results: list[dict[str, object]] = []
    valid = True
    for document in _request_documents(session, request=request):
        try:
            parsed = parse_document(
                storage.path_for(document.storage_path), media_type=document.mime_type
            )
            normalized = normalize_document(parsed)
            injection = scan_document(normalized.document)
            document.parser_name = normalized.document.parser_name
            document.parser_version = normalized.document.parser_version
            document.page_count = len(normalized.document.pages)
            document.injection_risk_score = injection.score
            document.failure_code = None
            document.failure_detail = None
            results.append(
                {
                    "document_id": document.id,
                    "valid": True,
                    "injection_risk": injection.risk.value,
                    "injection_score": injection.score,
                    "page_count": document.page_count,
                }
            )
        except (DocumentParseError, FileNotFoundError, ValueError):
            valid = False
            document.failure_code = "REVIEW_VALIDATION_FAILED"
            document.failure_detail = "The file could not be validated for review."
            results.append({"document_id": document.id, "valid": False})
    return {"valid": valid, "documents": results, "checked_at": datetime.now(UTC).isoformat()}


def _require_active_review(*, request: KnowledgeBaseRequest, reviewer: User) -> None:
    if not is_reviewer(reviewer):
        raise KnowledgeBaseAccessError("Review permission is required")
    if request.state != KnowledgeBaseRequestState.UNDER_REVIEW:
        raise KnowledgeBaseRequestTransitionError("Request must be under review")
    if request.reviewer_id not in {None, reviewer.id} and reviewer.role != UserRole.ADMIN:
        raise KnowledgeBaseAccessError("This submission is assigned to another reviewer")


def _transition_request(
    session: Session,
    *,
    request: KnowledgeBaseRequest,
    new_state: KnowledgeBaseRequestState,
    actor: User | None,
    reason: str | None,
) -> None:
    previous = request.state
    request.state = new_state
    _record_request_event(
        session,
        request=request,
        previous_state=previous,
        actor=actor,
        reason=reason,
    )
    record_audit_event(
        session,
        action="knowledge_base_request.state_changed",
        resource_type="knowledge_base_request",
        resource_id=request.id,
        actor_id=actor.id if actor else None,
        metadata={
            "previous_state": previous.value if previous else None,
            "new_state": new_state.value,
            "has_reason": bool(reason),
        },
    )
    session.flush()


def _record_request_event(
    session: Session,
    *,
    request: KnowledgeBaseRequest,
    previous_state: KnowledgeBaseRequestState | None,
    actor: User | None,
    reason: str | None,
) -> KnowledgeBaseRequestEvent:
    event = KnowledgeBaseRequestEvent(
        request_id=request.id,
        previous_state=previous_state,
        new_state=request.state,
        actor_id=actor.id if actor else None,
        actor_type=_actor_type(actor),
        reason=reason,
    )
    session.add(event)
    session.flush()
    return event


def _audit_review_decision(
    session: Session,
    *,
    request: KnowledgeBaseRequest,
    reviewer: User,
    action: str,
) -> None:
    record_audit_event(
        session,
        action=f"knowledge_base_request.{action}",
        resource_type="knowledge_base_request",
        resource_id=request.id,
        actor_id=reviewer.id,
        metadata={"state": request.state.value},
    )
