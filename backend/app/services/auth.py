from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.security import hash_password, verify_password
from app.models.user import User, UserRole, UserStatus

DEMO_USERS: tuple[tuple[str, str, UserRole], ...] = (
    ("patient@cura.example.com", "Demo Patient", UserRole.PATIENT),
    ("agent@cura.example.com", "Demo Agent", UserRole.AGENT),
    ("moderator@cura.example.com", "Demo Moderator", UserRole.MODERATOR),
    ("review@cura.example.com", "Demo Review Agent", UserRole.REVIEW_AGENT),
    ("admin@cura.example.com", "Demo Administrator", UserRole.ADMIN),
)


def normalize_email(email: str) -> str:
    return email.strip().casefold()


def authenticate_user(session: Session, *, email: str, password: str) -> User | None:
    user = session.scalar(select(User).where(User.email == normalize_email(email)))
    if user is None or user.status != UserStatus.ACTIVE:
        return None
    if not verify_password(password, user.password_hash):
        return None
    return user


def get_user_by_id(session: Session, user_id: str) -> User | None:
    return session.scalar(select(User).where(User.id == user_id))


def synchronize_demo_users(session: Session, settings: Settings) -> int:
    """Create or reset predictable users only for the local synthetic demo."""

    if not settings.seed_demo_users:
        return 0

    password_hash = hash_password(settings.demo_user_password.get_secret_value())
    for email, display_name, role in DEMO_USERS:
        user = session.scalar(select(User).where(User.email == email))
        if user is None:
            user = User(
                email=email,
                display_name=display_name,
                password_hash=password_hash,
                role=role,
                status=UserStatus.ACTIVE,
            )
            session.add(user)
            continue

        user.display_name = display_name
        user.password_hash = password_hash
        user.role = role
        user.status = UserStatus.ACTIVE
    session.flush()
    return len(DEMO_USERS)
