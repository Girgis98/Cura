"""Guarded role/status transitions for administrative user management."""

from __future__ import annotations

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.audit.service import record_audit_event
from app.models.user import User, UserRole, UserStatus
from app.schemas.users import UserPatch


class UserManagementError(ValueError):
    """A requested role or account-status change is unsafe or invalid."""


def list_users(session: Session) -> list[User]:
    return list(session.scalars(select(User).order_by(User.email, User.id)))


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

    if target.id == actor.id:
        raise UserManagementError("Administrators cannot change their own role or account status")

    new_role = payload.role if payload.role is not None else target.role
    new_status = payload.status if payload.status is not None else target.status
    if new_role == target.role and new_status == target.status:
        raise UserManagementError("The requested role and status are already active")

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
    if new_role != target.role:
        changed_fields["role"] = new_role.value
        target.role = new_role
    if new_status != target.status:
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
