"""Safe administrative audit-log schemas.

Audit events deliberately expose only the redacted metadata persisted by the
server.  Raw messages, document contents, and credentials are never part of
this administrative read model.
"""

from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, Field


class AuditEventPublic(BaseModel):
    id: str
    actor_id: str | None = None
    action: str
    resource_type: str
    resource_id: str | None = None
    request_id: str | None = None
    trace_id: str | None = None
    metadata: dict[str, object] = Field(default_factory=dict)
    created_at: datetime


class AuditEventListResponse(BaseModel):
    items: list[AuditEventPublic]
