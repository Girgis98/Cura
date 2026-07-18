from __future__ import annotations

from app.core.security import hash_password
from app.models.user import User, UserRole, UserStatus
from sqlalchemy.orm import Session


def create_user(
    session: Session,
    *,
    email: str,
    role: UserRole = UserRole.PATIENT,
    status: UserStatus = UserStatus.ACTIVE,
    password: str = "correct-horse-battery-staple",
) -> User:
    user = User(
        email=email,
        display_name=email.split("@", maxsplit=1)[0].title(),
        password_hash=hash_password(password),
        role=role,
        status=status,
    )
    session.add(user)
    session.commit()
    session.refresh(user)
    return user
