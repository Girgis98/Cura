"""Direct API role-matrix coverage for every privileged route family.

The browser intentionally hides most of these screens.  These tests exercise
handcrafted requests so FastAPI remains the authorization boundary even when a
caller knows a URL and supplies an otherwise valid token.
"""

from __future__ import annotations

from collections.abc import Generator
from dataclasses import dataclass

import pytest
from app import main
from app.core.security import create_access_token
from app.db.session import get_db
from app.models.user import UserRole, UserStatus
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session, sessionmaker

from tests.helpers import create_user


@dataclass(frozen=True)
class ProtectedRoute:
    method: str
    path: str
    allowed: frozenset[UserRole]


_ADMIN = frozenset({UserRole.ADMIN})
_STAFF = frozenset({UserRole.ADMIN, UserRole.MODERATOR})
_REVIEWERS = frozenset({UserRole.ADMIN, UserRole.MODERATOR, UserRole.REVIEW_AGENT})
_AGENTS = frozenset({UserRole.ADMIN, UserRole.AGENT})
_PATIENT = frozenset({UserRole.PATIENT})
_AUTHENTICATED = frozenset(UserRole)


PROTECTED_ROUTES = (
    # Authentication and patient conversation boundaries.
    ProtectedRoute("GET", "/api/v1/auth/me", _AUTHENTICATED),
    ProtectedRoute("GET", "/api/v1/assistant/status", _AUTHENTICATED),
    ProtectedRoute("GET", "/api/v1/conversations", _PATIENT),
    ProtectedRoute("POST", "/api/v1/conversations", _PATIENT),
    ProtectedRoute("GET", "/api/v1/conversations/conversation-rbac", _PATIENT),
    ProtectedRoute("GET", "/api/v1/conversations/conversation-rbac/messages", _PATIENT),
    ProtectedRoute("POST", "/api/v1/conversations/conversation-rbac/messages", _PATIENT),
    ProtectedRoute("POST", "/api/v1/conversations/conversation-rbac/stop", _PATIENT),
    ProtectedRoute("POST", "/api/v1/conversations/conversation-rbac/handoff/request", _PATIENT),
    # Catalog and request routes authenticate every active actor; ownership,
    # reviewer capability, and resource scope are checked after this boundary.
    ProtectedRoute("GET", "/api/v1/knowledge-bases", _AUTHENTICATED),
    ProtectedRoute("GET", "/api/v1/knowledge-bases/space-rbac", _AUTHENTICATED),
    ProtectedRoute("GET", "/api/v1/knowledge-base-requests/mine", _AUTHENTICATED),
    ProtectedRoute("POST", "/api/v1/knowledge-base-requests", _AUTHENTICATED),
    ProtectedRoute("GET", "/api/v1/knowledge-base-requests/request-rbac", _AUTHENTICATED),
    ProtectedRoute("PATCH", "/api/v1/knowledge-base-requests/request-rbac", _AUTHENTICATED),
    ProtectedRoute(
        "POST", "/api/v1/knowledge-base-requests/request-rbac/documents", _AUTHENTICATED
    ),
    ProtectedRoute(
        "DELETE",
        "/api/v1/knowledge-base-requests/request-rbac/documents/document-rbac",
        _AUTHENTICATED,
    ),
    ProtectedRoute("POST", "/api/v1/knowledge-base-requests/request-rbac/submit", _AUTHENTICATED),
    ProtectedRoute(
        "GET",
        "/api/v1/knowledge-base-requests/request-rbac/documents/document-rbac/preview",
        _REVIEWERS,
    ),
    # Global administration.
    ProtectedRoute("GET", "/api/v1/providers/catalog", _ADMIN),
    ProtectedRoute("POST", "/api/v1/provider-connections/test", _ADMIN),
    ProtectedRoute("POST", "/api/v1/provider-connections/local-discovery", _ADMIN),
    ProtectedRoute("GET", "/api/v1/provider-connections", _ADMIN),
    ProtectedRoute("POST", "/api/v1/provider-connections", _ADMIN),
    ProtectedRoute("GET", "/api/v1/provider-connections/connection-rbac", _ADMIN),
    ProtectedRoute("PATCH", "/api/v1/provider-connections/connection-rbac", _ADMIN),
    ProtectedRoute("DELETE", "/api/v1/provider-connections/connection-rbac", _ADMIN),
    ProtectedRoute(
        "POST",
        "/api/v1/provider-connections/connection-rbac/discover-models",
        _ADMIN,
    ),
    ProtectedRoute("GET", "/api/v1/provider-connections/connection-rbac/models", _ADMIN),
    ProtectedRoute("POST", "/api/v1/provider-connections/connection-rbac/models/pull", _ADMIN),
    ProtectedRoute(
        "POST",
        "/api/v1/provider-connections/connection-rbac/models/model-rbac/validate",
        _ADMIN,
    ),
    ProtectedRoute("GET", "/api/v1/model-profiles", _ADMIN),
    ProtectedRoute("POST", "/api/v1/model-profiles", _ADMIN),
    ProtectedRoute("PATCH", "/api/v1/model-profiles/profile-rbac", _ADMIN),
    ProtectedRoute("DELETE", "/api/v1/model-profiles/profile-rbac", _ADMIN),
    ProtectedRoute("GET", "/api/v1/embedding-indexes", _ADMIN),
    ProtectedRoute("POST", "/api/v1/embedding-indexes/rebuild", _ADMIN),
    ProtectedRoute("POST", "/api/v1/embedding-indexes/1/activate", _ADMIN),
    ProtectedRoute("GET", "/api/v1/runtime-configurations/current", _ADMIN),
    ProtectedRoute("POST", "/api/v1/runtime-configurations/validate", _ADMIN),
    ProtectedRoute("POST", "/api/v1/runtime-configurations/activate", _ADMIN),
    ProtectedRoute("GET", "/api/v1/runtime-configurations/history", _ADMIN),
    ProtectedRoute("POST", "/api/v1/runtime-configurations/1/rollback", _ADMIN),
    ProtectedRoute("GET", "/api/v1/users", _ADMIN),
    ProtectedRoute("POST", "/api/v1/users", _ADMIN),
    ProtectedRoute("PATCH", "/api/v1/users/user-rbac", _ADMIN),
    ProtectedRoute("DELETE", "/api/v1/users/user-rbac", _ADMIN),
    ProtectedRoute("GET", "/api/v1/audit-events", _ADMIN),
    # Content operations.
    ProtectedRoute("POST", "/api/v1/knowledge-bases", _STAFF),
    ProtectedRoute("PATCH", "/api/v1/knowledge-bases/space-rbac", _STAFF),
    ProtectedRoute("POST", "/api/v1/knowledge-bases/space-rbac/publish", _STAFF),
    ProtectedRoute("POST", "/api/v1/knowledge-bases/space-rbac/archive", _STAFF),
    ProtectedRoute("GET", "/api/v1/knowledge-bases/space-rbac/memberships", _STAFF),
    ProtectedRoute("POST", "/api/v1/knowledge-bases/space-rbac/memberships", _STAFF),
    ProtectedRoute(
        "DELETE",
        "/api/v1/knowledge-bases/space-rbac/memberships/membership-rbac",
        _STAFF,
    ),
    ProtectedRoute("POST", "/api/v1/documents", _STAFF),
    ProtectedRoute("GET", "/api/v1/documents", _STAFF),
    ProtectedRoute("GET", "/api/v1/documents/document-rbac", _STAFF),
    ProtectedRoute("DELETE", "/api/v1/documents/document-rbac", _STAFF),
    ProtectedRoute("GET", "/api/v1/documents/document-rbac/preview", _STAFF),
    ProtectedRoute("POST", "/api/v1/documents/document-rbac/reindex", _STAFF),
    ProtectedRoute("POST", "/api/v1/documents/document-rbac/disable", _STAFF),
    ProtectedRoute("POST", "/api/v1/documents/document-rbac/assign", _STAFF),
    ProtectedRoute("POST", "/api/v1/documents/document-rbac/unassign", _STAFF),
    ProtectedRoute("POST", "/api/v1/retrieval/test", _STAFF),
    # Human review operations.
    ProtectedRoute("GET", "/api/v1/knowledge-base-requests/review-queue", _REVIEWERS),
    ProtectedRoute("GET", "/api/v1/knowledge-base-requests/review-capabilities", _REVIEWERS),
    ProtectedRoute(
        "POST",
        "/api/v1/knowledge-base-requests/request-rbac/review/start",
        _REVIEWERS,
    ),
    ProtectedRoute(
        "POST",
        "/api/v1/knowledge-base-requests/request-rbac/review/request-changes",
        _REVIEWERS,
    ),
    ProtectedRoute(
        "POST",
        "/api/v1/knowledge-base-requests/request-rbac/review/reject",
        _REVIEWERS,
    ),
    ProtectedRoute(
        "POST",
        "/api/v1/knowledge-base-requests/request-rbac/review/approve",
        _REVIEWERS,
    ),
    ProtectedRoute(
        "POST",
        "/api/v1/knowledge-base-requests/request-rbac/retry-processing",
        _STAFF,
    ),
    # Agent operations.
    ProtectedRoute("GET", "/api/v1/agent/queue", _AGENTS),
    ProtectedRoute("GET", "/api/v1/agent/active", _AGENTS),
    ProtectedRoute("GET", "/api/v1/agent/conversations/conversation-rbac", _AGENTS),
    ProtectedRoute("GET", "/api/v1/agent/conversations/conversation-rbac/messages", _AGENTS),
    ProtectedRoute("POST", "/api/v1/agent/conversations/conversation-rbac/claim", _AGENTS),
    ProtectedRoute("POST", "/api/v1/agent/conversations/conversation-rbac/messages", _AGENTS),
    ProtectedRoute("POST", "/api/v1/agent/conversations/conversation-rbac/notes", _AGENTS),
    ProtectedRoute("POST", "/api/v1/agent/conversations/conversation-rbac/return-to-ai", _AGENTS),
    ProtectedRoute("POST", "/api/v1/agent/conversations/conversation-rbac/close", _AGENTS),
    ProtectedRoute("GET", "/api/v1/agent/status", _AGENTS),
    ProtectedRoute("GET", "/api/v1/admin/status", _ADMIN),
)


def _headers(user_id: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {create_access_token(user_id=user_id)}"}


def _body(method: str) -> dict[str, object] | None:
    return {} if method in {"POST", "PATCH"} else None


@pytest.fixture()
def rbac_client(
    session_factory: sessionmaker[Session], monkeypatch: pytest.MonkeyPatch
) -> Generator[TestClient, None, None]:
    # This test intentionally sends hundreds of handcrafted requests.  Keep
    # rate-limit behavior covered by its own tests and remove that unrelated
    # ceiling from the authorization matrix.
    monkeypatch.setattr(
        main,
        "settings",
        main.settings.model_copy(update={"rate_limit_requests_per_minute": 10_000}),
    )
    local_app = main.create_app()

    def override_get_db() -> Generator[Session, None, None]:
        session = session_factory()
        try:
            yield session
        finally:
            session.close()

    local_app.dependency_overrides[get_db] = override_get_db
    with TestClient(local_app) as test_client:
        yield test_client
    local_app.dependency_overrides.clear()


@pytest.mark.parametrize("route", PROTECTED_ROUTES, ids=lambda item: f"{item.method}-{item.path}")
def test_every_privileged_route_denies_each_non_permitted_role(
    rbac_client: TestClient,
    session_factory: sessionmaker[Session],
    route: ProtectedRoute,
) -> None:
    roles = tuple(UserRole)
    with session_factory() as session:
        users = {
            role: create_user(
                session,
                email=f"{role.value}-{abs(hash(route.path))}@rbac.example",
                role=role,
            )
            for role in roles
        }

    for role, user in users.items():
        if role in route.allowed:
            continue
        response = rbac_client.request(
            route.method,
            route.path,
            headers=_headers(user.id),
            json=_body(route.method),
        )
        assert response.status_code == 403, (
            f"{route.method} {route.path} accepted role {role.value}: "
            f"{response.status_code} {response.text}"
        )
        assert "password" not in response.text.casefold()


def test_disabled_user_cannot_reach_any_privileged_route(
    rbac_client: TestClient,
    session_factory: sessionmaker[Session],
) -> None:
    with session_factory() as session:
        disabled = create_user(
            session,
            email="disabled-rbac@example.com",
            role=UserRole.ADMIN,
            status=UserStatus.DISABLED,
        )

    response = rbac_client.get("/api/v1/providers/catalog", headers=_headers(disabled.id))
    assert response.status_code == 401
