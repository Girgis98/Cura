"""Guarded role/status transitions for administrative user management."""

from __future__ import annotations

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.audit.service import record_audit_event
from app.core.security import hash_password
from app.models.user import User, UserRole, UserStatus
from app.schemas.users import UserCreate, UserPatch


class UserManagementError(ValueError):
    """A requested role or account-status change is unsafe or invalid."""


def list_users(session: Session) -> list[User]:
    return list(session.scalars(select(User).order_by(User.email, User.id)))


def create_user(session: Session, *, payload: UserCreate, actor: User) -> User:
    email = payload.email.strip().casefold()
    if session.scalar(select(User.id).where(User.email == email)) is not None:
        raise UserManagementError("A user with this email already exists")
    user = User(
        email=email,
        display_name=payload.display_name,
        password_hash=hash_password(payload.password),
        role=payload.role,
        status=payload.status,
    )
    session.add(user)
    session.flush()
    record_audit_event(
        session,
        action="user.created",
        resource_type="user",
        resource_id=user.id,
        actor_id=actor.id,
        metadata={"role": user.role.value, "status": user.status.value},
    )
    return user


def update_user(
    session: Session,
    *,
    target: User,
    payload: UserPatch,
    actor: User,
) -> User:
    """Apply a confirmed, non-escalating administrative account change.

    Administrators cannot alter their own authority through this endpoint and
    the last active administrator is protected.  Authentication resolves the
    user from the database per request, so a successful change takes effect on
    the target's next request even when its JWT was issued earlier.
    """

    access_change_requested = payload.role is not None or payload.status is not None
    if target.id == actor.id and access_change_requested:
        raise UserManagementError("Administrators cannot change their own role or account status")

    new_role = payload.role if payload.role is not None else target.role
    new_status = payload.status if payload.status is not None else target.status
    display_name_changed = (
        payload.display_name is not None and payload.display_name != target.display_name
    )
    password_changed = payload.password is not None
    role_changed = new_role != target.role
    status_changed = new_status != target.status
    if not any((display_name_changed, password_changed, role_changed, status_changed)):
        raise UserManagementError("The requested account values are already active")

    currently_last_active_admin = (
        target.role == UserRole.ADMIN
        and target.status == UserStatus.ACTIVE
        and (new_role != UserRole.ADMIN or new_status != UserStatus.ACTIVE)
    )
    if currently_last_active_admin:
        other_active_admins = session.scalar(
            select(func.count(User.id)).where(
                User.id != target.id,
                User.role == UserRole.ADMIN,
                User.status == UserStatus.ACTIVE,
            )
        )
        if not other_active_admins:
            raise UserManagementError("At least one active administrator must remain")

    changed_fields: dict[str, str] = {}
    if display_name_changed:
        target.display_name = payload.display_name  # type: ignore[assignment]
        changed_fields["display_name"] = "updated"
    if password_changed:
        target.password_hash = hash_password(payload.password)  # type: ignore[arg-type]
        changed_fields["password"] = "reset"
    if role_changed:
        changed_fields["role"] = new_role.value
        target.role = new_role
    if status_changed:
        changed_fields["status"] = new_status.value
        target.status = new_status

    record_audit_event(
        session,
        action="user.access_updated",
        resource_type="user",
        resource_id=target.id,
        actor_id=actor.id,
        metadata={"changed_fields": changed_fields},
    )
    session.flush()
    return target


def remove_user(session: Session, *, target: User, actor: User) -> User:
    """Remove access while retaining the account for audit and history."""

    if target.id == actor.id:
        raise UserManagementError("Administrators cannot remove their own account")
    if target.status == UserStatus.DISABLED:
        raise UserManagementError("This user has already been removed")
    if target.role == UserRole.ADMIN:
        other_active_admins = session.scalar(
            select(func.count(User.id)).where(
                User.id != target.id,
                User.role == UserRole.ADMIN,
                User.status == UserStatus.ACTIVE,
            )
        )
        if not other_active_admins:
            raise UserManagementError("At least one active administrator must remain")
    target.status = UserStatus.DISABLED
    record_audit_event(
        session,
        action="user.removed",
        resource_type="user",
        resource_id=target.id,
        actor_id=actor.id,
        metadata={"retained_for_audit": True},
    )
    session.flush()
    return target
