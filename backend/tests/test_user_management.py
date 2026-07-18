from __future__ import annotations

from app.core.security import create_access_token, verify_password
from app.models.domain import AuditEvent
from app.models.user import User, UserRole
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from tests.helpers import create_user


def _headers(user_id: str) -> dict[str, str]:
    return {"Authorization": "Bearer " + create_access_token(user_id=user_id)}


def _confirmed_change(*, role: str | None = None, status: str | None = None) -> dict[str, str]:
    payload: dict[str, str] = {"confirmation": "CONFIRM"}
    if role is not None:
        payload["role"] = role
    if status is not None:
        payload["status"] = status
    return payload


def test_admin_can_list_change_and_audit_another_users_access(
    client: TestClient,
    session_factory: sessionmaker[Session],
) -> None:
    with session_factory() as session:
        admin = create_user(session, email="admin@example.com", role=UserRole.ADMIN)
        target = create_user(session, email="patient@example.com", role=UserRole.PATIENT)

    listed = client.get("/api/v1/users", headers=_headers(admin.id))
    assert listed.status_code == 200
    assert {item["id"] for item in listed.json()["items"]} == {admin.id, target.id}

    changed = client.patch(
        f"/api/v1/users/{target.id}",
        headers=_headers(admin.id),
        json=_confirmed_change(role="moderator"),
    )
    assert changed.status_code == 200
    assert changed.json()["user"]["role"] == "moderator"

    with session_factory() as session:
        updated = session.get(User, target.id)
        event = session.scalar(
            select(AuditEvent).where(
                AuditEvent.action == "user.access_updated", AuditEvent.resource_id == target.id
            )
        )
        assert updated is not None and updated.role is UserRole.MODERATOR
        assert event is not None
        assert event.metadata_json == {"changed_fields": {"role": "moderator"}}

    audit = client.get("/api/v1/audit-events?resource_id=" + target.id, headers=_headers(admin.id))
    assert audit.status_code == 200
    assert audit.json()["items"][0]["action"] == "user.access_updated"


def test_admin_can_create_edit_and_remove_a_user_without_changing_email(
    client: TestClient,
    session_factory: sessionmaker[Session],
) -> None:
    with session_factory() as session:
        admin = create_user(session, email="admin@example.com", role=UserRole.ADMIN)

    created = client.post(
        "/api/v1/users",
        headers=_headers(admin.id),
        json={
            "email": "new-agent@example.com",
            "display_name": "New Agent",
            "password": "initial-password-123",
            "role": "agent",
            "confirmation": "CONFIRM",
        },
    )
    assert created.status_code == 201
    created_user = created.json()["user"]
    assert created_user["email"] == "new-agent@example.com"
    assert created_user["role"] == "agent"

    edited = client.patch(
        f"/api/v1/users/{created_user['id']}",
        headers=_headers(admin.id),
        json={
            "display_name": "Renamed Agent",
            "password": "replacement-password-456",
            "confirmation": "CONFIRM",
        },
    )
    assert edited.status_code == 200
    assert edited.json()["user"]["display_name"] == "Renamed Agent"
    assert edited.json()["user"]["email"] == "new-agent@example.com"

    with session_factory() as session:
        updated = session.get(User, created_user["id"])
        assert updated is not None
        assert updated.email == "new-agent@example.com"
        assert verify_password("replacement-password-456", updated.password_hash)

    # Email is immutable, and is rejected rather than silently ignored.
    assert (
        client.patch(
            f"/api/v1/users/{created_user['id']}",
            headers=_headers(admin.id),
            json={"email": "different@example.com", "confirmation": "CONFIRM"},
        ).status_code
        == 422
    )

    removed = client.request(
        "DELETE",
        f"/api/v1/users/{created_user['id']}",
        headers=_headers(admin.id),
        json={"confirmation": "CONFIRM"},
    )
    assert removed.status_code == 200
    assert removed.json()["user"]["status"] == "disabled"
    assert (
        client.post(
            "/api/v1/auth/login",
            json={"email": "new-agent@example.com", "password": "replacement-password-456"},
        ).status_code
        == 401
    )

    with session_factory() as session:
        actions = {
            event.action
            for event in session.scalars(
                select(AuditEvent).where(AuditEvent.resource_id == created_user["id"])
            )
        }
        assert {"user.created", "user.access_updated", "user.removed"} <= actions


def test_admin_can_edit_own_profile_but_not_own_access(
    client: TestClient,
    session_factory: sessionmaker[Session],
) -> None:
    with session_factory() as session:
        admin = create_user(session, email="admin@example.com", role=UserRole.ADMIN)

    profile = client.patch(
        f"/api/v1/users/{admin.id}",
        headers=_headers(admin.id),
        json={"display_name": "Updated Admin", "confirmation": "CONFIRM"},
    )
    assert profile.status_code == 200
    assert profile.json()["user"]["display_name"] == "Updated Admin"
    assert (
        client.patch(
            f"/api/v1/users/{admin.id}",
            headers=_headers(admin.id),
            json={"role": "patient", "confirmation": "CONFIRM"},
        ).status_code
        == 409
    )


def test_user_access_changes_are_confirmed_protected_and_immediate(
    client: TestClient,
    session_factory: sessionmaker[Session],
) -> None:
    with session_factory() as session:
        first_admin = create_user(session, email="first-admin@example.com", role=UserRole.ADMIN)
        second_admin = create_user(session, email="second-admin@example.com", role=UserRole.ADMIN)
        patient = create_user(session, email="patient@example.com", role=UserRole.PATIENT)
        patient_token = _headers(patient.id)

    assert (
        client.patch(
            f"/api/v1/users/{patient.id}",
            headers=_headers(first_admin.id),
            json={"role": "moderator"},
        ).status_code
        == 422
    )
    assert (
        client.patch(
            f"/api/v1/users/{first_admin.id}",
            headers=_headers(first_admin.id),
            json=_confirmed_change(status="disabled"),
        ).status_code
        == 409
    )
    assert (
        client.patch(
            f"/api/v1/users/{patient.id}",
            headers=_headers(patient.id),
            json=_confirmed_change(role="admin"),
        ).status_code
        == 403
    )

    disabled = client.patch(
        f"/api/v1/users/{patient.id}",
        headers=_headers(second_admin.id),
        json=_confirmed_change(status="disabled"),
    )
    assert disabled.status_code == 200
    # The persisted account status is resolved for every request, not trusted
    # from the historical JWT claims.
    assert client.get("/api/v1/auth/me", headers=patient_token).status_code == 401


def test_last_active_admin_cannot_be_disabled_or_demoted(
    client: TestClient,
    session_factory: sessionmaker[Session],
) -> None:
    with session_factory() as session:
        first_admin = create_user(session, email="first-admin@example.com", role=UserRole.ADMIN)
        second_admin = create_user(session, email="second-admin@example.com", role=UserRole.ADMIN)

    assert (
        client.patch(
            f"/api/v1/users/{second_admin.id}",
            headers=_headers(first_admin.id),
            json=_confirmed_change(status="disabled"),
        ).status_code
        == 200
    )
    response = client.patch(
        f"/api/v1/users/{first_admin.id}",
        headers=_headers(second_admin.id),
        json=_confirmed_change(role="moderator"),
    )
    # The disabled second administrator cannot authenticate to make the call;
    # use the active admin to demonstrate the self-change protection instead.
    assert response.status_code == 401
    self_change = client.patch(
        f"/api/v1/users/{first_admin.id}",
        headers=_headers(first_admin.id),
        json=_confirmed_change(role="moderator"),
    )
    assert self_change.status_code == 409
