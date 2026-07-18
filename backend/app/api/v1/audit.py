"""Read-only, redacted audit-history endpoints for administrators."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.dependencies import require_roles
from app.db.session import get_db
from app.models.domain import AuditEvent
from app.models.user import User, UserRole
from app.schemas.audit import AuditEventListResponse, AuditEventPublic

router = APIRouter(prefix="/audit-events", tags=["audit administration"])
AdminOnly = Annotated[User, Depends(require_roles(UserRole.ADMIN))]
DbSession = Annotated[Session, Depends(get_db)]


def _public(event: AuditEvent) -> AuditEventPublic:
    return AuditEventPublic(
        id=event.id,
        actor_id=event.actor_id,
        action=event.action,
        resource_type=event.resource_type,
        resource_id=event.resource_id,
        request_id=event.request_id,
        trace_id=event.trace_id,
        metadata=dict(event.metadata_json or {}),
        created_at=event.created_at,
    )


@router.get("", response_model=AuditEventListResponse)
def list_audit_events(
    current_user: AdminOnly,
    session: DbSession,
    resource_type: Annotated[str | None, Query(max_length=120)] = None,
    resource_id: Annotated[str | None, Query(max_length=36)] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 100,
) -> AuditEventListResponse:
    del current_user
    statement = select(AuditEvent)
    if resource_type:
        statement = statement.where(AuditEvent.resource_type == resource_type)
    if resource_id:
        statement = statement.where(AuditEvent.resource_id == resource_id)
    events = list(
        session.scalars(
            statement.order_by(AuditEvent.created_at.desc(), AuditEvent.id.desc()).limit(limit)
        )
    )
    return AuditEventListResponse(items=[_public(event) for event in events])
