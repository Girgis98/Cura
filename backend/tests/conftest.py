from __future__ import annotations

from collections.abc import Generator

import pytest
from app.api.v1 import health
from app.db.session import get_db
from app.main import app
from app.models.domain import AuditEvent
from app.models.user import User
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool


@pytest.fixture()
def session_factory(
    monkeypatch: pytest.MonkeyPatch,
) -> Generator[sessionmaker[Session], None, None]:
    engine = create_engine(
        "sqlite+pysqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    # The foundation auth tests intentionally stay SQLite-only. RAG/domain tables
    # include PostgreSQL-only pgvector and full-text types and are exercised by
    # PostgreSQL integration tests instead.
    User.__table__.create(engine)
    AuditEvent.__table__.create(engine)
    factory = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)
    monkeypatch.setattr(health, "SessionLocal", factory)
    yield factory
    AuditEvent.__table__.drop(engine)
    User.__table__.drop(engine)
    engine.dispose()


@pytest.fixture()
def client(session_factory: sessionmaker[Session]) -> Generator[TestClient, None, None]:
    def override_get_db() -> Generator[Session, None, None]:
        session = session_factory()
        try:
            yield session
        finally:
            session.close()

    app.dependency_overrides[get_db] = override_get_db
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()
