from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends

from app.api.dependencies import require_roles
from app.models.user import User, UserRole
from app.schemas.auth import RoleStatusResponse

router = APIRouter(tags=["authorization"])
_agent_or_admin = require_roles(UserRole.AGENT, UserRole.ADMIN)
_admin_only = require_roles(UserRole.ADMIN)
AgentOrAdmin = Annotated[User, Depends(_agent_or_admin)]
AdminOnly = Annotated[User, Depends(_admin_only)]


@router.get("/agent/status", response_model=RoleStatusResponse)
def agent_status(current_user: AgentOrAdmin) -> RoleStatusResponse:
    return RoleStatusResponse(role=current_user.role, status=current_user.status)


@router.get("/admin/status", response_model=RoleStatusResponse)
def admin_status(current_user: AdminOnly) -> RoleStatusResponse:
    return RoleStatusResponse(role=current_user.role, status=current_user.status)
