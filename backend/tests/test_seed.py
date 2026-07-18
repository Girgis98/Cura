from __future__ import annotations

from app.core.config import Settings
from app.core.security import verify_password
from app.models.user import User
from app.services.auth import DEMO_USERS, synchronize_demo_users
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker


def test_demo_seed_is_idempotent_and_hashes_password(
    session_factory: sessionmaker[Session],
) -> None:
    settings = Settings(seed_demo_users=True)
    with session_factory.begin() as session:
        assert synchronize_demo_users(session, settings) == len(DEMO_USERS)
        assert synchronize_demo_users(session, settings) == len(DEMO_USERS)

    with session_factory() as session:
        users = list(session.scalars(select(User).order_by(User.email)))
        assert len(users) == len(DEMO_USERS)
        assert all(user.password_hash != "demo-password-2026" for user in users)
        assert all(verify_password("demo-password-2026", user.password_hash) for user in users)


def test_seed_is_a_noop_when_disabled(session_factory: sessionmaker[Session]) -> None:
    with session_factory.begin() as session:
        assert synchronize_demo_users(session, Settings(seed_demo_users=False)) == 0

    with session_factory() as session:
        assert list(session.scalars(select(User))) == []
