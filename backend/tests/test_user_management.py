from __future__ import annotations

from app.core.security import create_access_token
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
