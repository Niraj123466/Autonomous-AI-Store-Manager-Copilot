"""Application-wide observability package (structured logging, OpenTelemetry, Langfuse)."""

from app.observability.langfuse_client import (
    get_langfuse_client,
    init_langfuse,
    observe_operation,
    shutdown_langfuse,
)
from app.observability.logging import (
    configure_logging,
    get_current_trace_fields,
    get_request_id,
    reset_request_id,
    set_request_id,
)
from app.observability.propagation import (
    TRACE_CONTEXT_KEY,
    capture_trace_context,
    extract_trace_context,
    inject_trace_context,
    strip_trace_context,
)
from app.observability.redaction import (
    langfuse_mask,
    mask_ai_payload,
    redact_data,
    redact_string,
    summarize_payload,
)
from app.observability.telemetry import (
    ObservabilityMiddleware,
    get_metrics,
    get_tracer,
    get_tracer_provider,
    init_telemetry,
    instrument_fastapi_app,
    instrument_httpx,
    instrument_sqlalchemy_engine,
    record_worker_queue_snapshot,
    shutdown_telemetry,
)

__all__ = [
    "ObservabilityMiddleware",
    "TRACE_CONTEXT_KEY",
    "capture_trace_context",
    "configure_logging",
    "extract_trace_context",
    "get_current_trace_fields",
    "get_langfuse_client",
    "get_metrics",
    "get_request_id",
    "get_tracer",
    "get_tracer_provider",
    "init_langfuse",
    "init_telemetry",
    "inject_trace_context",
    "instrument_fastapi_app",
    "instrument_httpx",
    "instrument_sqlalchemy_engine",
    "langfuse_mask",
    "mask_ai_payload",
    "observe_operation",
    "record_worker_queue_snapshot",
    "redact_data",
    "redact_string",
    "reset_request_id",
    "set_request_id",
    "shutdown_langfuse",
    "shutdown_telemetry",
    "strip_trace_context",
    "summarize_payload",
]
