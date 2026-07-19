from collections.abc import Generator

import pytest
from app import main
from app.core.config import Settings
from app.db.session import get_db
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session, sessionmaker


def test_live_and_ready_health(client: TestClient) -> None:
    live_response = client.get("/health/live")
    ready_response = client.get("/health/ready")

    assert live_response.status_code == 200
    assert live_response.json() == {"status": "ok"}
    assert ready_response.status_code == 200
    assert ready_response.json() == {"status": "ready"}


def test_cors_uses_an_explicit_origin(client: TestClient) -> None:
    response = client.options(
        "/api/v1/auth/login",
        headers={
            "Origin": "http://localhost:3000",
            "Access-Control-Request-Method": "POST",
        },
    )

    assert response.status_code == 200
    assert response.headers["access-control-allow-origin"] == "http://localhost:3000"
    assert response.headers.get("access-control-allow-credentials") is None


def test_request_limit_rejects_oversized_payloads(client: TestClient) -> None:
    response = client.post(
        "/api/v1/auth/login",
        content="x" * 1_048_577,
        headers={"Content-Type": "application/json"},
    )

    assert response.status_code == 413
    assert response.json() == {"detail": "Request body is too large"}


def test_rate_limit_returns_retryable_429_without_affecting_health(
    monkeypatch: pytest.MonkeyPatch,
    session_factory: sessionmaker[Session],
) -> None:
    monkeypatch.setattr(main, "settings", Settings(rate_limit_requests_per_minute=1))
    limited_app = main.create_app()

    def override_get_db() -> Generator[Session, None, None]:
        session = session_factory()
        try:
            yield session
        finally:
            session.close()

    limited_app.dependency_overrides[get_db] = override_get_db
    with TestClient(limited_app) as limited_client:
        first = limited_client.post(
            "/api/v1/auth/login",
            json={"email": "missing@example.com", "password": "wrong-password"},
        )
        second = limited_client.post(
            "/api/v1/auth/login",
            json={"email": "missing@example.com", "password": "wrong-password"},
        )
        health = limited_client.get("/health/live")
    limited_app.dependency_overrides.clear()

    assert first.status_code == 401
    assert second.status_code == 429
    assert second.json() == {"detail": "Too many requests"}
    assert second.headers["Retry-After"] == "60"
    assert health.status_code == 200
