from __future__ import annotations

from app.core.security import create_access_token
from app.models.user import UserStatus
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session, sessionmaker

from tests.helpers import create_user


def test_login_and_read_current_user(
    client: TestClient,
    session_factory: sessionmaker[Session],
) -> None:
    with session_factory() as session:
        user = create_user(session, email="patient@example.com")

    login_response = client.post(
        "/api/v1/auth/login",
        json={"email": "PATIENT@example.com", "password": "correct-horse-battery-staple"},
    )

    assert login_response.status_code == 200
    payload = login_response.json()
    assert payload["token_type"] == "bearer"
    assert payload["expires_in"] > 0
    assert "password" not in payload["user"]
    assert "password_hash" not in payload["user"]

    me_response = client.get(
        "/api/v1/auth/me",
        headers={"Authorization": "Bearer " + payload["access_token"]},
    )

    assert me_response.status_code == 200
    assert me_response.json()["id"] == user.id
    assert me_response.json()["email"] == "patient@example.com"


def test_invalid_credentials_do_not_reveal_account_existence(
    client: TestClient,
    session_factory: sessionmaker[Session],
) -> None:
    with session_factory() as session:
        create_user(session, email="patient@example.com")

    missing_user = client.post(
        "/api/v1/auth/login",
        json={"email": "missing@example.com", "password": "correct-horse-battery-staple"},
    )
    wrong_password = client.post(
        "/api/v1/auth/login",
        json={"email": "patient@example.com", "password": "wrong-password-value"},
    )

    assert missing_user.status_code == 401
    assert wrong_password.status_code == 401
    assert missing_user.json() == wrong_password.json() == {"detail": "Invalid email or password"}


def test_disabled_users_cannot_login_or_use_existing_token(
    client: TestClient,
    session_factory: sessionmaker[Session],
) -> None:
    with session_factory() as session:
        user = create_user(session, email="disabled@example.com", status=UserStatus.DISABLED)
        token = create_access_token(user_id=user.id)

    login_response = client.post(
        "/api/v1/auth/login",
        json={"email": "disabled@example.com", "password": "correct-horse-battery-staple"},
    )
    me_response = client.get(
        "/api/v1/auth/me",
        headers={"Authorization": "Bearer " + token},
    )

    assert login_response.status_code == 401
    assert me_response.status_code == 401


def test_tampered_access_token_is_rejected(
    client: TestClient,
    session_factory: sessionmaker[Session],
) -> None:
    with session_factory() as session:
        user = create_user(session, email="token@example.com")

    token = create_access_token(user_id=user.id) + "tampered"
    response = client.get(
        "/api/v1/auth/me",
        headers={"Authorization": "Bearer " + token},
    )

    assert response.status_code == 401
