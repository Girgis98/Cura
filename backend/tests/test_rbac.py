from __future__ import annotations

from app.core.security import create_access_token
from app.models.user import UserRole
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session, sessionmaker

from tests.helpers import create_user


def _headers(user_id: str) -> dict[str, str]:
    return {"Authorization": "Bearer " + create_access_token(user_id=user_id)}


def test_role_matrix(
    client: TestClient,
    session_factory: sessionmaker[Session],
) -> None:
    with session_factory() as session:
        patient = create_user(session, email="patient@example.com", role=UserRole.PATIENT)
        agent = create_user(session, email="agent@example.com", role=UserRole.AGENT)
        admin = create_user(session, email="admin@example.com", role=UserRole.ADMIN)

    assert client.get("/api/v1/agent/status", headers=_headers(patient.id)).status_code == 403
    assert client.get("/api/v1/admin/status", headers=_headers(patient.id)).status_code == 403
    assert client.get("/api/v1/agent/status", headers=_headers(agent.id)).status_code == 200
    assert client.get("/api/v1/admin/status", headers=_headers(agent.id)).status_code == 403
    assert client.get("/api/v1/agent/status", headers=_headers(admin.id)).status_code == 200
    assert client.get("/api/v1/admin/status", headers=_headers(admin.id)).status_code == 200
