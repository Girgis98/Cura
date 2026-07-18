"""Administrative user-management HTTP schemas."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator, model_validator

from app.models.user import UserRole, UserStatus
from app.schemas.auth import UserPublic


class UserPatch(BaseModel):
    """Editable account attributes; email is deliberately absent and forbidden."""

    model_config = ConfigDict(extra="forbid")

    display_name: str | None = Field(default=None, min_length=1, max_length=120)
    password: str | None = Field(default=None, min_length=8, max_length=256)
    role: UserRole | None = None
    status: UserStatus | None = None
    confirmation: str = Field(default="", max_length=120)

    @field_validator("display_name")
    @classmethod
    def normalize_display_name(cls, value: str | None) -> str | None:
        if value is None:
            return None
        normalized = " ".join(value.split())
        if not normalized:
            raise ValueError("Display name is required")
        return normalized

    @field_validator("password")
    @classmethod
    def reject_blank_password(cls, value: str | None) -> str | None:
        if value is not None and not value.strip():
            raise ValueError("Password cannot be blank")
        return value

    @model_validator(mode="after")
    def require_a_change_and_confirmation(self) -> UserPatch:
        if all(
            value is None for value in (self.display_name, self.password, self.role, self.status)
        ):
            raise ValueError("Provide at least one account change")
        if self.confirmation.strip().lower() != "confirm":
            raise ValueError("Set confirmation to CONFIRM before changing a user")
        return self


class UserCreate(BaseModel):
    """Administrator-created account; email is set once and cannot be patched."""

    model_config = ConfigDict(extra="forbid")

    email: EmailStr
    display_name: str = Field(min_length=1, max_length=120)
    password: str = Field(min_length=8, max_length=256)
    role: UserRole = UserRole.PATIENT
    status: UserStatus = UserStatus.ACTIVE
    confirmation: str = Field(default="", max_length=120)

    @field_validator("display_name")
    @classmethod
    def normalize_display_name(cls, value: str) -> str:
        normalized = " ".join(value.split())
        if not normalized:
            raise ValueError("Display name is required")
        return normalized

    @field_validator("password")
    @classmethod
    def reject_blank_password(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("Password cannot be blank")
        return value

    @model_validator(mode="after")
    def require_confirmation(self) -> UserCreate:
        if self.confirmation.strip().lower() != "confirm":
            raise ValueError("Set confirmation to CONFIRM before creating a user")
        return self


class UserDelete(BaseModel):
    model_config = ConfigDict(extra="forbid")

    confirmation: str = Field(default="", max_length=120)

    @model_validator(mode="after")
    def require_confirmation(self) -> UserDelete:
        if self.confirmation.strip().lower() != "confirm":
            raise ValueError("Set confirmation to CONFIRM before removing a user")
        return self


class UserResponse(BaseModel):
    user: UserPublic


class UserListResponse(BaseModel):
    items: list[UserPublic]
