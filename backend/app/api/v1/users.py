"""Administrator-only account and role management."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.api.dependencies import require_roles
from app.db.session import get_db
from app.models.user import User, UserRole
from app.schemas.auth import UserPublic
from app.schemas.users import UserListResponse, UserPatch, UserResponse
from app.user_management.service import UserManagementError, list_users, update_user

router = APIRouter(prefix="/users", tags=["user administration"])
AdminOnly = Annotated[User, Depends(require_roles(UserRole.ADMIN))]
DbSession = Annotated[Session, Depends(get_db)]


def _public(user: User) -> UserPublic:
    return UserPublic.model_validate(user)


@router.get("", response_model=UserListResponse)
def list_users_route(current_user: AdminOnly, session: DbSession) -> UserListResponse:
    del current_user
    return UserListResponse(items=[_public(user) for user in list_users(session)])


@router.patch("/{user_id}", response_model=UserResponse)
def patch_user(
    user_id: str,
    payload: UserPatch,
    current_user: AdminOnly,
    session: DbSession,
) -> UserResponse:
    target = session.get(User, user_id)
    if target is None:
        raise HTTPException(status_code=404, detail="User not found")
    try:
        update_user(session, target=target, payload=payload, actor=current_user)
        session.commit()
        session.refresh(target)
    except UserManagementError as error:
        session.rollback()
        raise HTTPException(status_code=409, detail=str(error)) from error
    return UserResponse(user=_public(target))
