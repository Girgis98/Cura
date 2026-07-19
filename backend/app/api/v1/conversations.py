"""Patient chat and human-agent handoff HTTP/SSE endpoints."""

from __future__ import annotations

from typing import Annotated, Any

import orjson
import structlog
from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy import desc, select
from sqlalchemy.orm import Session
from sse_starlette.sse import EventSourceResponse

from app.api.dependencies import require_roles
from app.conversations.service import (
    ConversationAccessError,
    ConversationNotFoundError,
    conversation_public,
    create_conversation,
    get_conversation,
    get_patient_conversation,
    list_patient_conversations,
    message_public,
    visible_messages,
)
from app.db.session import get_db
from app.handoff.service import (
    HandoffConflictError,
    HandoffTransitionError,
    claim_conversation,
    close_conversation,
    continue_with_ai,
    create_agent_message,
    request_handoff,
    return_to_ai,
)
from app.knowledge_bases.service import KnowledgeBaseAccessError, ensure_space_access
from app.models.domain import Conversation, HandoffEvent, Message
from app.models.enums import ConversationState, ConversationType, MessageVisibility
from app.models.user import User, UserRole
from app.observability.metrics import active_stream
from app.rag.workflow import (
    WorkflowEvent,
    active_stream_stop,
    stream_conversation_response,
    stream_registry,
)
from app.schemas.conversations import (
    AgentClaimRequest,
    AgentMessageCreateRequest,
    AgentQueueResponse,
    ConversationCreateRequest,
    ConversationCreateResponse,
    ConversationDetailResponse,
    ConversationListResponse,
    ConversationMessagesResponse,
    ConversationWithEventResponse,
    HandoffEventPublic,
    HandoffRequest,
    HandoffResponse,
    InternalNoteCreateRequest,
    MessageCreateRequest,
    MessagePublic,
    QueueItemPublic,
    StateTransitionRequest,
    StopGenerationRequest,
    StopGenerationResponse,
)

logger = structlog.get_logger()
router = APIRouter(tags=["conversations and handoff"])
PatientOnly = Annotated[User, Depends(require_roles(UserRole.PATIENT))]
AgentOrAdmin = Annotated[User, Depends(require_roles(UserRole.AGENT, UserRole.ADMIN))]
DbSession = Annotated[Session, Depends(get_db)]


def _not_found_or_forbidden(error: Exception) -> HTTPException:
    if isinstance(error, ConversationNotFoundError):
        return HTTPException(status_code=404, detail="Conversation not found")
    return HTTPException(status_code=403, detail="Conversation is not available")


def _patient_conversation_with_current_space_access(
    session: Session, *, conversation_id: str, current_user: User
) -> Conversation:
    """Return an owned conversation only while its knowledge space is still accessible.

    Conversation and message rows deliberately remain durable for audit and
    retention purposes.  They are not, however, an authorization bypass: a
    patient who loses access to a restricted space must not recover its
    historic answers or cited excerpts through an old conversation ID.
    """

    conversation = get_patient_conversation(
        session,
        conversation_id=conversation_id,
        user_id=current_user.id,
    )
    if conversation.conversation_type != ConversationType.PATIENT:
        raise ConversationNotFoundError
    if conversation.knowledge_base_id is None:
        raise ConversationAccessError
    ensure_space_access(
        session,
        knowledge_base_id=conversation.knowledge_base_id,
        user=current_user,
        require_published=True,
    )
    return conversation


def _handoff_event_public(event: HandoffEvent) -> HandoffEventPublic:
    return HandoffEventPublic(
        id=event.id,
        conversation_id=event.conversation_id,
        previous_state=event.previous_state.value.upper() if event.previous_state else None,
        new_state=event.new_state.value.upper(),
        actor_id=event.actor_id,
        actor_type=event.actor_type.value,
        reason=event.reason,
        version=event.version,
        created_at=event.created_at,
    )


def _request_id(request: Request) -> str | None:
    state_value = getattr(request.state, "request_id", None)
    if isinstance(state_value, str) and state_value:
        return state_value
    value = request.headers.get("X-Request-ID")
    return value if value and len(value) <= 128 else None


def _trace_id(request: Request) -> str | None:
    value = getattr(request.state, "trace_id", None)
    return value if isinstance(value, str) and value else None


def _agent_conversation_or_raise(
    session: Session, *, conversation_id: str, current_user: User
) -> Conversation:
    """Allow queue inspection, but keep active human transcripts owner-scoped.

    Administrators retain operational read access. An ordinary agent may inspect
    a claimable queue item and may continue only a conversation assigned to
    them; this prevents one representative from reading another's active
    patient transcript through a direct URL.
    """

    conversation = get_conversation(session, conversation_id=conversation_id)
    if current_user.role == UserRole.ADMIN:
        return conversation
    if conversation.state == ConversationState.HUMAN_QUEUED:
        return conversation
    if conversation.assigned_agent_id == current_user.id:
        return conversation
    raise ConversationAccessError


def _queue_items(session: Session, conversations: list[Conversation]) -> list[QueueItemPublic]:
    items: list[QueueItemPublic] = []
    for conversation in conversations:
        user = session.get(User, conversation.user_id)
        last_message = session.scalar(
            select(Message)
            .where(
                Message.conversation_id == conversation.id,
                Message.visibility == MessageVisibility.PATIENT,
            )
            .order_by(desc(Message.created_at), desc(Message.id))
            .limit(1)
        )
        items.append(
            QueueItemPublic(
                conversation=conversation_public(session, conversation),
                user_display_name=user.display_name if user else "Patient",
                waiting_since=conversation.updated_at,
                last_message_preview=last_message.content[:300] if last_message else None,
                risk_category=conversation.handoff_reason,
            )
        )
    return items


async def _sse_events(events: Any) -> Any:
    """Encode transport-neutral workflow events as JSON SSE frames."""

    with active_stream():
        try:
            async for item in events:
                event = item if isinstance(item, WorkflowEvent) else None
                if event is None:  # pragma: no cover - workflow contract guard
                    continue
                yield {"event": event.event, "data": orjson.dumps(event.data).decode("utf-8")}
        except Exception as error:  # pragma: no cover - final SSE boundary
            logger.exception("chat.sse_failed", error_type=type(error).__name__)
            yield {
                "event": "error",
                "data": orjson.dumps(
                    {"code": "CHAT_FAILED", "message": "The response could not be completed."}
                ).decode("utf-8"),
            }


@router.post(
    "/conversations", response_model=ConversationCreateResponse, status_code=status.HTTP_201_CREATED
)
def create_patient_conversation(
    payload: ConversationCreateRequest,
    current_user: PatientOnly,
    session: DbSession,
) -> ConversationCreateResponse:
    try:
        ensure_space_access(
            session,
            knowledge_base_id=payload.knowledge_base_id,
            user=current_user,
            require_published=True,
        )
    except (KnowledgeBaseAccessError, LookupError) as error:
        raise HTTPException(status_code=403, detail="Knowledge base is not available") from error
    conversation = create_conversation(
        session, user=current_user, knowledge_base_id=payload.knowledge_base_id
    )
    session.commit()
    session.refresh(conversation)
    return ConversationCreateResponse(conversation=conversation_public(session, conversation))


@router.get("/conversations", response_model=ConversationListResponse)
def list_patient_conversations_route(
    current_user: PatientOnly,
    session: DbSession,
) -> ConversationListResponse:
    conversations = list_patient_conversations(session, user_id=current_user.id)
    return ConversationListResponse(
        items=[conversation_public(session, conversation) for conversation in conversations]
    )


@router.get("/conversations/{conversation_id}", response_model=ConversationDetailResponse)
def read_patient_conversation(
    conversation_id: str,
    current_user: PatientOnly,
    session: DbSession,
) -> ConversationDetailResponse:
    try:
        conversation = _patient_conversation_with_current_space_access(
            session,
            conversation_id=conversation_id,
            current_user=current_user,
        )
    except (ConversationAccessError, KnowledgeBaseAccessError, LookupError) as error:
        raise _not_found_or_forbidden(error) from error
    return ConversationDetailResponse(conversation=conversation_public(session, conversation))


@router.get(
    "/conversations/{conversation_id}/messages", response_model=ConversationMessagesResponse
)
def list_patient_messages(
    conversation_id: str,
    current_user: PatientOnly,
    session: DbSession,
) -> ConversationMessagesResponse:
    try:
        conversation = _patient_conversation_with_current_space_access(
            session,
            conversation_id=conversation_id,
            current_user=current_user,
        )
    except (ConversationAccessError, KnowledgeBaseAccessError, LookupError) as error:
        raise _not_found_or_forbidden(error) from error
    rows, next_cursor = visible_messages(session, conversation=conversation, include_internal=False)
    return ConversationMessagesResponse(
        conversation=conversation_public(session, conversation),
        items=[message_public(session, item) for item in rows],
        next_cursor=next_cursor,
    )


@router.post("/conversations/{conversation_id}/messages")
async def create_patient_message_stream(
    conversation_id: str,
    payload: MessageCreateRequest,
    request: Request,
    current_user: PatientOnly,
    session: DbSession,
) -> EventSourceResponse:
    try:
        conversation = _patient_conversation_with_current_space_access(
            session,
            conversation_id=conversation_id,
            current_user=current_user,
        )
    except (ConversationAccessError, KnowledgeBaseAccessError, LookupError) as error:
        raise _not_found_or_forbidden(error) from error
    events = stream_conversation_response(
        session,
        conversation=conversation,
        user=current_user,
        content=payload.content,
        request_id=_request_id(request),
        trace_id=_trace_id(request),
    )
    return EventSourceResponse(
        _sse_events(events),
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@router.post("/conversations/{conversation_id}/stop", response_model=StopGenerationResponse)
def stop_patient_generation(
    conversation_id: str,
    payload: StopGenerationRequest,
    current_user: PatientOnly,
    session: DbSession,
) -> StopGenerationResponse:
    try:
        _patient_conversation_with_current_space_access(
            session,
            conversation_id=conversation_id,
            current_user=current_user,
        )
    except (ConversationAccessError, KnowledgeBaseAccessError, LookupError) as error:
        raise _not_found_or_forbidden(error) from error
    if not active_stream_stop(
        session, conversation_id=conversation_id, message_id=payload.assistant_message_id
    ):
        raise HTTPException(status_code=409, detail="The response is no longer streaming")
    session.commit()
    return StopGenerationResponse(assistant_message_id=payload.assistant_message_id)


@router.post("/conversations/{conversation_id}/handoff/request", response_model=HandoffResponse)
def request_patient_handoff(
    conversation_id: str,
    payload: HandoffRequest,
    request: Request,
    current_user: PatientOnly,
    session: DbSession,
) -> HandoffResponse:
    try:
        conversation = _patient_conversation_with_current_space_access(
            session,
            conversation_id=conversation_id,
            current_user=current_user,
        )
        event = request_handoff(
            session,
            conversation=conversation,
            actor=current_user,
            reason=payload.reason or "patient_requested_human",
            request_id=_request_id(request),
            trace_id=_trace_id(request),
        )
    except (ConversationAccessError, KnowledgeBaseAccessError, LookupError) as error:
        raise _not_found_or_forbidden(error) from error
    except HandoffTransitionError as error:
        raise HTTPException(status_code=409, detail=str(error)) from error
    stream_registry.cancel_conversation(conversation_id)
    session.commit()
    return HandoffResponse(
        conversation=conversation_public(session, conversation),
        handoff_event=_handoff_event_public(event),
    )


@router.post(
    "/conversations/{conversation_id}/handoff/continue-with-ai",
    response_model=HandoffResponse,
)
def continue_patient_with_ai(
    conversation_id: str,
    request: Request,
    current_user: PatientOnly,
    session: DbSession,
) -> HandoffResponse:
    """Dismiss an unclaimed handoff so the patient can keep talking to the AI."""

    try:
        conversation = _patient_conversation_with_current_space_access(
            session,
            conversation_id=conversation_id,
            current_user=current_user,
        )
        conversation, event = continue_with_ai(
            session,
            conversation=conversation,
            patient=current_user,
            request_id=_request_id(request),
            trace_id=_trace_id(request),
        )
    except (ConversationAccessError, KnowledgeBaseAccessError, LookupError) as error:
        raise _not_found_or_forbidden(error) from error
    except (HandoffConflictError, HandoffTransitionError) as error:
        raise HTTPException(status_code=409, detail=str(error)) from error
    session.commit()
    return HandoffResponse(
        conversation=conversation_public(session, conversation),
        handoff_event=_handoff_event_public(event),
    )


@router.get("/agent/queue", response_model=AgentQueueResponse)
def read_agent_queue(current_user: AgentOrAdmin, session: DbSession) -> AgentQueueResponse:
    del current_user
    conversations = list(
        session.scalars(
            select(Conversation)
            .where(Conversation.state == ConversationState.HUMAN_QUEUED)
            .order_by(Conversation.updated_at.asc(), Conversation.id.asc())
        )
    )
    return AgentQueueResponse(items=_queue_items(session, conversations))


@router.get("/agent/active", response_model=AgentQueueResponse)
def read_active_agent_conversations(
    current_user: AgentOrAdmin, session: DbSession
) -> AgentQueueResponse:
    statement = select(Conversation).where(
        Conversation.state == ConversationState.HUMAN_ACTIVE,
    )
    if current_user.role != UserRole.ADMIN:
        statement = statement.where(Conversation.assigned_agent_id == current_user.id)
    conversations = list(
        session.scalars(statement.order_by(Conversation.updated_at.desc(), Conversation.id.desc()))
    )
    return AgentQueueResponse(items=_queue_items(session, conversations))


@router.get("/agent/conversations/{conversation_id}", response_model=ConversationDetailResponse)
def read_agent_conversation(
    conversation_id: str,
    current_user: AgentOrAdmin,
    session: DbSession,
) -> ConversationDetailResponse:
    try:
        conversation = _agent_conversation_or_raise(
            session, conversation_id=conversation_id, current_user=current_user
        )
    except (ConversationNotFoundError, ConversationAccessError) as error:
        raise _not_found_or_forbidden(error) from error
    return ConversationDetailResponse(conversation=conversation_public(session, conversation))


@router.get(
    "/agent/conversations/{conversation_id}/messages", response_model=ConversationMessagesResponse
)
def list_agent_messages(
    conversation_id: str,
    current_user: AgentOrAdmin,
    session: DbSession,
) -> ConversationMessagesResponse:
    try:
        conversation = _agent_conversation_or_raise(
            session, conversation_id=conversation_id, current_user=current_user
        )
    except (ConversationNotFoundError, ConversationAccessError) as error:
        raise _not_found_or_forbidden(error) from error
    rows, next_cursor = visible_messages(session, conversation=conversation, include_internal=True)
    return ConversationMessagesResponse(
        conversation=conversation_public(session, conversation),
        items=[message_public(session, item) for item in rows],
        next_cursor=next_cursor,
    )


@router.post(
    "/agent/conversations/{conversation_id}/claim", response_model=ConversationWithEventResponse
)
def claim_agent_conversation(
    conversation_id: str,
    payload: AgentClaimRequest,
    request: Request,
    current_user: AgentOrAdmin,
    session: DbSession,
) -> ConversationWithEventResponse:
    try:
        conversation, event = claim_conversation(
            session,
            conversation_id=conversation_id,
            agent=current_user,
            expected_version=payload.expected_version,
            request_id=_request_id(request),
            trace_id=_trace_id(request),
        )
    except HandoffConflictError as error:
        raise HTTPException(status_code=409, detail=str(error)) from error
    except HandoffTransitionError as error:
        raise HTTPException(status_code=403, detail=str(error)) from error
    stream_registry.cancel_conversation(conversation_id)
    session.commit()
    return ConversationWithEventResponse(
        conversation=conversation_public(session, conversation),
        handoff_event=_handoff_event_public(event),
    )


def _agent_message_response(
    *,
    conversation_id: str,
    content: str,
    internal: bool,
    current_user: User,
    session: Session,
) -> MessagePublic:
    try:
        conversation = _agent_conversation_or_raise(
            session, conversation_id=conversation_id, current_user=current_user
        )
        message = create_agent_message(
            session,
            conversation=conversation,
            agent=current_user,
            content=content,
            internal=internal,
        )
    except (ConversationNotFoundError, ConversationAccessError) as error:
        raise _not_found_or_forbidden(error) from error
    except HandoffTransitionError as error:
        raise HTTPException(status_code=409, detail=str(error)) from error
    session.commit()
    return message_public(session, message)


@router.post("/agent/conversations/{conversation_id}/messages", response_model=MessagePublic)
def create_agent_reply(
    conversation_id: str,
    payload: AgentMessageCreateRequest,
    current_user: AgentOrAdmin,
    session: DbSession,
) -> MessagePublic:
    return _agent_message_response(
        conversation_id=conversation_id,
        content=payload.content,
        internal=False,
        current_user=current_user,
        session=session,
    )


@router.post("/agent/conversations/{conversation_id}/notes", response_model=MessagePublic)
def create_agent_note(
    conversation_id: str,
    payload: InternalNoteCreateRequest,
    current_user: AgentOrAdmin,
    session: DbSession,
) -> MessagePublic:
    return _agent_message_response(
        conversation_id=conversation_id,
        content=payload.content,
        internal=True,
        current_user=current_user,
        session=session,
    )


@router.post(
    "/agent/conversations/{conversation_id}/return-to-ai",
    response_model=ConversationWithEventResponse,
)
def return_agent_conversation_to_ai(
    conversation_id: str,
    payload: StateTransitionRequest,
    request: Request,
    current_user: AgentOrAdmin,
    session: DbSession,
) -> ConversationWithEventResponse:
    try:
        conversation = _agent_conversation_or_raise(
            session, conversation_id=conversation_id, current_user=current_user
        )
        conversation, event = return_to_ai(
            session,
            conversation=conversation,
            agent=current_user,
            expected_version=payload.expected_version,
            request_id=_request_id(request),
            trace_id=_trace_id(request),
        )
    except (ConversationNotFoundError, ConversationAccessError) as error:
        raise _not_found_or_forbidden(error) from error
    except (HandoffConflictError, HandoffTransitionError) as error:
        raise HTTPException(status_code=409, detail=str(error)) from error
    session.commit()
    return ConversationWithEventResponse(
        conversation=conversation_public(session, conversation),
        handoff_event=_handoff_event_public(event),
    )


@router.post(
    "/agent/conversations/{conversation_id}/close", response_model=ConversationWithEventResponse
)
def close_agent_conversation(
    conversation_id: str,
    payload: StateTransitionRequest,
    request: Request,
    current_user: AgentOrAdmin,
    session: DbSession,
) -> ConversationWithEventResponse:
    try:
        conversation = _agent_conversation_or_raise(
            session, conversation_id=conversation_id, current_user=current_user
        )
        conversation, event = close_conversation(
            session,
            conversation=conversation,
            actor=current_user,
            expected_version=payload.expected_version,
            request_id=_request_id(request),
            trace_id=_trace_id(request),
        )
    except (ConversationNotFoundError, ConversationAccessError) as error:
        raise _not_found_or_forbidden(error) from error
    except (HandoffConflictError, HandoffTransitionError) as error:
        raise HTTPException(status_code=409, detail=str(error)) from error
    stream_registry.cancel_conversation(conversation_id)
    session.commit()
    return ConversationWithEventResponse(
        conversation=conversation_public(session, conversation),
        handoff_event=_handoff_event_public(event),
    )
