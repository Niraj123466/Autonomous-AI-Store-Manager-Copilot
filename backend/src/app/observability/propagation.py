"""W3C Trace Context propagation helpers for PostgreSQL-backed background jobs."""

from typing import Any

from opentelemetry import context as otel_context
from opentelemetry import propagate, trace

TRACE_CONTEXT_KEY = "_trace_context"


def capture_trace_context() -> dict[str, str]:
    """Capture W3C traceparent/tracestate from the current OpenTelemetry context."""
    carrier: dict[str, str] = {}
    span = trace.get_current_span()
    if span is None or not span.get_span_context().is_valid:
        return carrier
    propagate.inject(carrier)
    return {
        k: v
        for k, v in carrier.items()
        if k.lower() in {"traceparent", "tracestate"} and isinstance(v, str) and v.strip()
    }


def inject_trace_context(payload: dict[str, Any] | None) -> dict[str, Any]:
    """Return a shallow copy of payload with W3C trace context embedded when active."""
    result = dict(payload) if payload else {}
    carrier = capture_trace_context()
    if carrier:
        result[TRACE_CONTEXT_KEY] = carrier
    return result


def extract_trace_context(payload: dict[str, Any] | None) -> otel_context.Context | None:
    """Extract an OpenTelemetry Context from a job payload's `_trace_context` field."""
    if not isinstance(payload, dict):
        return None
    raw = payload.get(TRACE_CONTEXT_KEY)
    if not isinstance(raw, dict):
        return None
    carrier: dict[str, str] = {}
    for key in ("traceparent", "tracestate"):
        val = raw.get(key)
        if isinstance(val, str) and val.strip():
            carrier[key] = val.strip()
    if "traceparent" not in carrier:
        return None
    return propagate.extract(carrier)


def strip_trace_context(payload: dict[str, Any] | None) -> dict[str, Any]:
    """Return a copy of payload without the internal `_trace_context` metadata key."""
    if not payload:
        return {}
    return {k: v for k, v in payload.items() if k != TRACE_CONTEXT_KEY}
