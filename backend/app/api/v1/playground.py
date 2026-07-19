"""Admin-only LLM playground endpoints."""

from __future__ import annotations

from collections.abc import AsyncIterator
from typing import Annotated, Any

import orjson
import structlog
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session
from sse_starlette.sse import EventSourceResponse

from app.api.dependencies import require_roles
from app.conversations.memory import ConversationMemoryError
from app.conversations.playground import (
    PlaygroundError,
    ensure_playground_conversation,
    get_playground_conversation,
    list_playground_messages,
    playground_conversation_public,
    playground_message_public,
    prepared_public,
    preview_playground_request,
    reset_playground_conversation,
    stream_playground_message,
    update_playground_settings,
)
from app.db.session import get_db
from app.models.user import User, UserRole
from app.schemas.playground import (
    PlaygroundConversationCreateRequest,
    PlaygroundConversationPublic,
    PlaygroundConversationResponse,
    PlaygroundConversationUpdateRequest,
    PlaygroundMessageCreateRequest,
    PlaygroundMessagePublic,
    PlaygroundMessagesResponse,
    PlaygroundPreviewRequest,
    PlaygroundPreviewResponse,
    PlaygroundRequestContextPublic,
)

logger = structlog.get_logger()
router = APIRouter(prefix="/admin/playground", tags=["admin playground"])
AdminOnly = Annotated[User, Depends(require_roles(UserRole.ADMIN))]
DbSession = Annotated[Session, Depends(get_db)]


def _http_error(error: Exception) -> HTTPException:
    if isinstance(error, PlaygroundError):
        status_code = {
            "CONVERSATION_NOT_FOUND": status.HTTP_404_NOT_FOUND,
            "PROVIDER_NOT_FOUND": status.HTTP_404_NOT_FOUND,
            "PROVIDER_NOT_CONFIGURED": status.HTTP_409_CONFLICT,
            "CONVERSATION_CLOSED": status.HTTP_409_CONFLICT,
            "PROVIDER_REQUIRED": status.HTTP_400_BAD_REQUEST,
            "PROVIDER_UNAVAILABLE": status.HTTP_502_BAD_GATEWAY,
        }.get(error.code, status.HTTP_400_BAD_REQUEST)
        return HTTPException(
            status_code=status_code,
            detail={"code": error.code, "message": str(error)},
        )
    if isinstance(error, ConversationMemoryError):
        status_code = (
            status.HTTP_409_CONFLICT
            if error.code == "CONVERSATION_CONFLICT"
            else status.HTTP_400_BAD_REQUEST
        )
        return HTTPException(
            status_code=status_code,
            detail={"code": error.code, "message": str(error)},
        )
    return HTTPException(status_code=500, detail="Unexpected playground error")


def _conversation_response(conversation_data: dict[str, Any]) -> PlaygroundConversationResponse:
    return PlaygroundConversationResponse(
        conversation=PlaygroundConversationPublic.model_validate(conversation_data)
    )


@router.post(
    "/conversations",
    response_model=PlaygroundConversationResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_or_resume_playground(
    payload: PlaygroundConversationCreateRequest,
    current_user: AdminOnly,
    session: DbSession,
) -> PlaygroundConversationResponse:
    try:
        conversation = ensure_playground_conversation(
            session,
            user=current_user,
            system_prompt=payload.system_prompt or None,
            provider_connection_id=payload.provider_connection_id,
            provider_model_id=payload.provider_model_id,
        )
        session.commit()
        session.refresh(conversation)
    except PlaygroundError as error:
        raise _http_error(error) from error
    return _conversation_response(playground_conversation_public(conversation))


@router.get("/conversations/active", response_model=PlaygroundConversationResponse)
def read_active_playground(
    current_user: AdminOnly,
    session: DbSession,
) -> PlaygroundConversationResponse:
    try:
        conversation = ensure_playground_conversation(session, user=current_user)
        session.commit()
        session.refresh(conversation)
    except PlaygroundError as error:
        raise _http_error(error) from error
    return _conversation_response(playground_conversation_public(conversation))


@router.get("/conversations/{conversation_id}", response_model=PlaygroundConversationResponse)
def read_playground_conversation(
    conversation_id: str,
    current_user: AdminOnly,
    session: DbSession,
) -> PlaygroundConversationResponse:
    try:
        conversation = get_playground_conversation(
            session, conversation_id=conversation_id, user=current_user
        )
    except PlaygroundError as error:
        raise _http_error(error) from error
    return _conversation_response(playground_conversation_public(conversation))


@router.patch("/conversations/{conversation_id}", response_model=PlaygroundConversationResponse)
def patch_playground_conversation(
    conversation_id: str,
    payload: PlaygroundConversationUpdateRequest,
    current_user: AdminOnly,
    session: DbSession,
) -> PlaygroundConversationResponse:
    try:
        conversation = get_playground_conversation(
            session, conversation_id=conversation_id, user=current_user
        )
        update_playground_settings(
            session,
            conversation=conversation,
            system_prompt=payload.system_prompt,
            provider_connection_id=payload.provider_connection_id,
            provider_model_id=payload.provider_model_id,
        )
        session.commit()
        session.refresh(conversation)
    except PlaygroundError as error:
        raise _http_error(error) from error
    return _conversation_response(playground_conversation_public(conversation))


@router.post(
    "/conversations/{conversation_id}/reset",
    response_model=PlaygroundConversationResponse,
)
def reset_playground(
    conversation_id: str,
    current_user: AdminOnly,
    session: DbSession,
) -> PlaygroundConversationResponse:
    try:
        conversation = get_playground_conversation(
            session, conversation_id=conversation_id, user=current_user
        )
        replacement = reset_playground_conversation(
            session, conversation=conversation, user=current_user
        )
        session.commit()
        session.refresh(replacement)
    except PlaygroundError as error:
        raise _http_error(error) from error
    return _conversation_response(playground_conversation_public(replacement))


@router.get(
    "/conversations/{conversation_id}/messages",
    response_model=PlaygroundMessagesResponse,
)
def list_messages(
    conversation_id: str,
    current_user: AdminOnly,
    session: DbSession,
) -> PlaygroundMessagesResponse:
    try:
        conversation = get_playground_conversation(
            session, conversation_id=conversation_id, user=current_user
        )
    except PlaygroundError as error:
        raise _http_error(error) from error
    rows = list_playground_messages(session, conversation=conversation)
    return PlaygroundMessagesResponse(
        conversation=PlaygroundConversationPublic.model_validate(
            playground_conversation_public(conversation)
        ),
        items=[
            PlaygroundMessagePublic.model_validate(playground_message_public(row)) for row in rows
        ],
    )


@router.post(
    "/conversations/{conversation_id}/preview",
    response_model=PlaygroundPreviewResponse,
)
async def preview_request(
    conversation_id: str,
    payload: PlaygroundPreviewRequest,
    current_user: AdminOnly,
    session: DbSession,
) -> PlaygroundPreviewResponse:
    try:
        conversation = get_playground_conversation(
            session, conversation_id=conversation_id, user=current_user
        )
        prepared = await preview_playground_request(
            session, conversation=conversation, user_message=payload.content
        )
        # Preview must not persist summarization side effects.
        session.rollback()
        conversation = get_playground_conversation(
            session, conversation_id=conversation_id, user=current_user
        )
    except (PlaygroundError, ConversationMemoryError) as error:
        session.rollback()
        raise _http_error(error) from error
    return PlaygroundPreviewResponse(
        conversation=PlaygroundConversationPublic.model_validate(
            playground_conversation_public(conversation)
        ),
        request_context=PlaygroundRequestContextPublic.model_validate(prepared_public(prepared)),
    )


@router.post("/conversations/{conversation_id}/messages")
async def send_playground_message(
    conversation_id: str,
    payload: PlaygroundMessageCreateRequest,
    current_user: AdminOnly,
    session: DbSession,
) -> EventSourceResponse:
    try:
        conversation = get_playground_conversation(
            session, conversation_id=conversation_id, user=current_user
        )
    except PlaygroundError as error:
        raise _http_error(error) from error

    async def event_stream() -> AsyncIterator[dict[str, str]]:
        try:
            async for item in stream_playground_message(
                session,
                conversation=conversation,
                user=current_user,
                user_message=payload.content,
                continue_conversation=payload.continue_conversation,
            ):
                yield {
                    "event": item.event,
                    "data": orjson.dumps(item.data).decode("utf-8"),
                }
        except PlaygroundError as error:
            yield {
                "event": "error",
                "data": orjson.dumps({"code": error.code, "message": str(error)}).decode("utf-8"),
            }
        except Exception:
            logger.exception("playground_stream_failed", conversation_id=conversation_id)
            yield {
                "event": "error",
                "data": orjson.dumps(
                    {
                        "code": "PLAYGROUND_FAILED",
                        "message": "Playground generation failed.",
                    }
                ).decode("utf-8"),
            }

    return EventSourceResponse(event_stream())
