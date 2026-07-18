"""Application-owned observability primitives.

The modules in this package deliberately record operational metadata only. They
must never receive raw prompts, patient messages, retrieved passages, or
provider credentials.
"""

from app.observability.metrics import active_stream, observe_http_request
from app.observability.tracing import (
    ApplicationStageSpan,
    application_stage_span,
    configure_tracing,
    current_trace_id,
    instrument_application,
    sanitize_stage_attributes,
)

__all__ = [
    "active_stream",
    "ApplicationStageSpan",
    "application_stage_span",
    "configure_tracing",
    "current_trace_id",
    "instrument_application",
    "observe_http_request",
    "sanitize_stage_attributes",
]
