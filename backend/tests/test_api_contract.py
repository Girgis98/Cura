"""API-wide contract and authentication coverage.

This manifest is intentionally explicit. Adding, removing, or changing a
public HTTP operation requires a test-review decision rather than silently
expanding the attack surface. The parameterized authentication check exercises
every protected method before any request body, database action, provider call,
or document operation can run.
"""

from __future__ import annotations

from collections.abc import Generator

import pytest
from app import main
from app.core.config import Settings
from fastapi.testclient import TestClient

EXPECTED_OPERATIONS: dict[str, frozenset[str]] = {
    "/health/live": frozenset({"get"}),
    "/health/ready": frozenset({"get"}),
    "/api/v1/auth/login": frozenset({"post"}),
    "/api/v1/auth/me": frozenset({"get"}),
    "/api/v1/assistant/status": frozenset({"get"}),
    "/api/v1/users": frozenset({"get", "post"}),
    "/api/v1/users/{user_id}": frozenset({"patch", "delete"}),
    "/api/v1/audit-events": frozenset({"get"}),
    "/api/v1/agent/status": frozenset({"get"}),
    "/api/v1/admin/status": frozenset({"get"}),
    "/api/v1/conversations": frozenset({"get", "post"}),
    "/api/v1/conversations/{conversation_id}": frozenset({"get"}),
    "/api/v1/conversations/{conversation_id}/messages": frozenset({"get", "post"}),
    "/api/v1/conversations/{conversation_id}/stop": frozenset({"post"}),
    "/api/v1/conversations/{conversation_id}/handoff/request": frozenset({"post"}),
    "/api/v1/conversations/{conversation_id}/handoff/continue-with-ai": frozenset({"post"}),
    "/api/v1/admin/playground/conversations": frozenset({"post"}),
    "/api/v1/admin/playground/conversations/active": frozenset({"get"}),
    "/api/v1/admin/playground/conversations/{conversation_id}": frozenset({"get", "patch"}),
    "/api/v1/admin/playground/conversations/{conversation_id}/reset": frozenset({"post"}),
    "/api/v1/admin/playground/conversations/{conversation_id}/messages": frozenset({"get", "post"}),
    "/api/v1/admin/playground/conversations/{conversation_id}/preview": frozenset({"post"}),
    "/api/v1/agent/queue": frozenset({"get"}),
    "/api/v1/agent/active": frozenset({"get"}),
    "/api/v1/agent/conversations/{conversation_id}": frozenset({"get"}),
    "/api/v1/agent/conversations/{conversation_id}/messages": frozenset({"get", "post"}),
    "/api/v1/agent/conversations/{conversation_id}/claim": frozenset({"post"}),
    "/api/v1/agent/conversations/{conversation_id}/notes": frozenset({"post"}),
    "/api/v1/agent/conversations/{conversation_id}/return-to-ai": frozenset({"post"}),
    "/api/v1/agent/conversations/{conversation_id}/close": frozenset({"post"}),
    "/api/v1/knowledge-bases": frozenset({"get", "post"}),
    "/api/v1/knowledge-bases/{knowledge_base_id}": frozenset({"get", "patch"}),
    "/api/v1/knowledge-bases/{knowledge_base_id}/publish": frozenset({"post"}),
    "/api/v1/knowledge-bases/{knowledge_base_id}/archive": frozenset({"post"}),
    "/api/v1/knowledge-bases/{knowledge_base_id}/memberships": frozenset({"get", "post"}),
    "/api/v1/knowledge-bases/{knowledge_base_id}/memberships/{membership_id}": frozenset(
        {"delete"}
    ),
    "/api/v1/knowledge-base-requests": frozenset({"post"}),
    "/api/v1/knowledge-base-requests/mine": frozenset({"get"}),
    "/api/v1/knowledge-base-requests/review-queue": frozenset({"get"}),
    "/api/v1/knowledge-base-requests/review-capabilities": frozenset({"get"}),
    "/api/v1/knowledge-base-requests/{request_id}": frozenset({"get", "patch"}),
    "/api/v1/knowledge-base-requests/{request_id}/documents": frozenset({"post"}),
    "/api/v1/knowledge-base-requests/{request_id}/documents/{document_id}": frozenset({"delete"}),
    "/api/v1/knowledge-base-requests/{request_id}/documents/{document_id}/preview": frozenset(
        {"get"}
    ),
    "/api/v1/knowledge-base-requests/{request_id}/submit": frozenset({"post"}),
    "/api/v1/knowledge-base-requests/{request_id}/review/start": frozenset({"post"}),
    "/api/v1/knowledge-base-requests/{request_id}/review/request-changes": frozenset({"post"}),
    "/api/v1/knowledge-base-requests/{request_id}/review/reject": frozenset({"post"}),
    "/api/v1/knowledge-base-requests/{request_id}/review/approve": frozenset({"post"}),
    "/api/v1/knowledge-base-requests/{request_id}/retry-processing": frozenset({"post"}),
    "/api/v1/documents": frozenset({"get", "post"}),
    "/api/v1/documents/{document_id}": frozenset({"get", "delete"}),
    "/api/v1/documents/{document_id}/preview": frozenset({"get"}),
    "/api/v1/documents/{document_id}/reindex": frozenset({"post"}),
    "/api/v1/documents/{document_id}/disable": frozenset({"post"}),
    "/api/v1/documents/{document_id}/assign": frozenset({"post"}),
    "/api/v1/documents/{document_id}/unassign": frozenset({"post"}),
    "/api/v1/retrieval/test": frozenset({"post"}),
    "/api/v1/providers/catalog": frozenset({"get"}),
    "/api/v1/provider-connections/test": frozenset({"post"}),
    "/api/v1/provider-connections/local-discovery": frozenset({"post"}),
    "/api/v1/provider-connections": frozenset({"get", "post"}),
    "/api/v1/provider-connections/{connection_id}": frozenset({"get", "patch", "delete"}),
    "/api/v1/provider-connections/{connection_id}/discover-models": frozenset({"post"}),
    "/api/v1/provider-connections/{connection_id}/models": frozenset({"get"}),
    "/api/v1/provider-connections/{connection_id}/models/pull": frozenset({"post"}),
    "/api/v1/provider-connections/{connection_id}/models/{model_id}/validate": frozenset({"post"}),
    "/api/v1/model-profiles": frozenset({"get", "post"}),
    "/api/v1/model-profiles/{profile_id}": frozenset({"patch", "delete"}),
    "/api/v1/embedding-indexes": frozenset({"get"}),
    "/api/v1/embedding-indexes/rebuild": frozenset({"post"}),
    "/api/v1/embedding-indexes/{version}/activate": frozenset({"post"}),
    "/api/v1/runtime-configurations/current": frozenset({"get"}),
    "/api/v1/runtime-configurations/validate": frozenset({"post"}),
    "/api/v1/runtime-configurations/activate": frozenset({"post"}),
    "/api/v1/runtime-configurations/history": frozenset({"get"}),
    "/api/v1/runtime-configurations/{version}/rollback": frozenset({"post"}),
}

_PUBLIC_OPERATIONS = frozenset(
    {
        ("GET", "/health/live"),
        ("GET", "/health/ready"),
        ("POST", "/api/v1/auth/login"),
    }
)


def _flatten_operations(operations: dict[str, frozenset[str]]) -> frozenset[tuple[str, str]]:
    return frozenset(
        (method.upper(), path) for path, methods in operations.items() for method in methods
    )


def _concrete_path(path: str) -> str:
    replacements = {
        "{conversation_id}": "conversation-contract-test",
        "{knowledge_base_id}": "knowledge-base-contract-test",
        "{membership_id}": "membership-contract-test",
        "{request_id}": "request-contract-test",
        "{document_id}": "document-contract-test",
        "{connection_id}": "connection-contract-test",
        "{model_id}": "model-contract-test",
        "{profile_id}": "profile-contract-test",
        "{user_id}": "user-contract-test",
        "{version}": "1",
    }
    for placeholder, value in replacements.items():
        path = path.replace(placeholder, value)
    return path


@pytest.fixture()
def api_contract_client(monkeypatch: pytest.MonkeyPatch) -> Generator[TestClient, None, None]:
    # Keep the complete auth matrix below independent of an in-memory rate
    # limiter shared by unrelated TestClient instances.
    monkeypatch.setattr(main, "settings", Settings(rate_limit_requests_per_minute=10_000))
    app = main.create_app()
    with TestClient(app, raise_server_exceptions=False) as client:
        yield client


def test_openapi_contract_contains_every_supported_operation() -> None:
    schema = main.app.openapi()
    documented = {
        path: frozenset(
            method for method in operations if method in {"get", "post", "patch", "delete"}
        )
        for path, operations in schema["paths"].items()
    }

    assert documented == EXPECTED_OPERATIONS


def test_metrics_is_deliberately_available_but_not_in_openapi(
    api_contract_client: TestClient,
) -> None:
    assert api_contract_client.get("/metrics").status_code == 200
    assert "/metrics" not in main.app.openapi()["paths"]


def test_development_api_documentation_is_available(api_contract_client: TestClient) -> None:
    assert api_contract_client.get("/openapi.json").status_code == 200
    assert api_contract_client.get("/docs").status_code == 200


@pytest.mark.parametrize(
    ("method", "path"),
    sorted(_flatten_operations(EXPECTED_OPERATIONS) - _PUBLIC_OPERATIONS),
)
def test_every_protected_operation_rejects_anonymous_access(
    api_contract_client: TestClient,
    method: str,
    path: str,
) -> None:
    response = api_contract_client.request(method, _concrete_path(path))

    assert response.status_code == 401, f"{method} {path} unexpectedly allowed anonymous access"
