from __future__ import annotations

from collections.abc import Mapping
from typing import Any

import structlog
from sqlalchemy.orm import Session

from app.models.domain import AuditEvent

_SENSITIVE_KEYS = frozenset(
    {
        "api_key",
        "authorization",
        "credential",
        "credentials",
        "password",
        "secret",
        "token",
        "content",
        "message",
        "prompt",
        "response",
        "text",
    }
)


def redacted_metadata(value: Mapping[str, Any] | None) -> dict[str, Any]:
    """Keep low-risk audit fields while dropping raw health content and secrets."""

    if not value:
        return {}
    return {
        key: _redact_value(key, item)
        for key, item in value.items()
        if key.lower() not in _SENSITIVE_KEYS
    }


def _redact_value(key: str, value: Any) -> Any:
    if key.lower() in _SENSITIVE_KEYS:
        return "[redacted]"
    if isinstance(value, Mapping):
        return redacted_metadata(value)
    if isinstance(value, (str, int, float, bool)) or value is None:
        return value
    if isinstance(value, (list, tuple)):
        return [_redact_value(key, item) for item in value[:20]]
    return str(type(value).__name__)


def record_audit_event(
    session: Session,
    *,
    action: str,
    resource_type: str,
    resource_id: str | None = None,
    actor_id: str | None = None,
    request_id: str | None = None,
    trace_id: str | None = None,
    ip_address: str | None = None,
    metadata: Mapping[str, Any] | None = None,
) -> AuditEvent:
    """Persist one safe audit event; callers commit it with their state change."""

    event = AuditEvent(
        actor_id=actor_id,
        action=action[:120],
        resource_type=resource_type[:120],
        resource_id=resource_id,
        request_id=request_id,
        trace_id=trace_id,
        ip_address=ip_address,
        metadata_json=redacted_metadata(metadata),
    )
    session.add(event)
    structlog.get_logger().info(
        "audit.recorded",
        action=event.action,
        resource_type=event.resource_type,
    )
    return event
