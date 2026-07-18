"""Administrative user-management HTTP schemas."""

from __future__ import annotations

from pydantic import BaseModel, Field, model_validator

from app.models.user import UserRole, UserStatus
from app.schemas.auth import UserPublic


class UserPatch(BaseModel):
    """The narrow, auditable set of user attributes an administrator may change."""

    role: UserRole | None = None
    status: UserStatus | None = None
    confirmation: str = Field(default="", max_length=120)

    @model_validator(mode="after")
    def require_a_change_and_confirmation(self) -> UserPatch:
        if self.role is None and self.status is None:
            raise ValueError("Provide a role or status change")
        if self.confirmation.strip().lower() != "confirm":
            raise ValueError("Set confirmation to CONFIRM before changing a user")
        return self


class UserResponse(BaseModel):
    user: UserPublic


class UserListResponse(BaseModel):
    items: list[UserPublic]
