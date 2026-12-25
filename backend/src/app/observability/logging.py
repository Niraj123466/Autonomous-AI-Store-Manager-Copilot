"""Structured JSON logging with OpenTelemetry trace and request ID correlation."""

import json
import logging
import sys
import traceback
from contextvars import ContextVar, Token
from datetime import UTC, datetime
from typing import Any

from opentelemetry import trace

from app.observability.redaction import redact_data, redact_string

_request_id_var: ContextVar[str | None] = ContextVar("observability_request_id", default=None)

_STANDARD_LOG_ATTRS = frozenset(
    {
        "args",
        "asctime",
        "created",
        "exc_info",
        "exc_text",
        "filename",
        "funcName",
        "levelname",
        "levelno",
        "lineno",
        "module",
        "msecs",
        "message",
        "msg",
        "name",
        "pathname",
        "process",
        "processName",
        "relativeCreated",
        "stack_info",
        "thread",
        "threadName",
        "taskName",
    }
)


def set_request_id(request_id: str | None) -> Token[str | None]:
    """Bind the active request ID into contextvars for log correlation."""
    return _request_id_var.set(request_id)


def reset_request_id(token: Token[str | None]) -> None:
    """Restore previous request ID contextvar value."""
    _request_id_var.reset(token)


def get_request_id() -> str | None:
    """Return the active request ID, if any."""
    return _request_id_var.get()


def get_current_trace_fields() -> tuple[str | None, str | None]:
    """Return (trace_id, span_id) hex strings for the active OpenTelemetry span."""
    span = trace.get_current_span()
    if span is None:
        return None, None
    ctx = span.get_span_context()
    if ctx is None or not ctx.is_valid:
        return None, None
    return format(ctx.trace_id, "032x"), format(ctx.span_id, "016x")


class JsonLogFormatter(logging.Formatter):
    """Structured single-line JSON log formatter with redaction and trace correlation."""

    def __init__(self, *, service_name: str, environment: str) -> None:
        super().__init__()
        self._service_name = service_name
        self._environment = environment

    def format(self, record: logging.LogRecord) -> str:
        trace_id, span_id = get_current_trace_fields()
        request_id = get_request_id()

        extra_fields: dict[str, Any] = {}
        for key, value in record.__dict__.items():
            if key not in _STANDARD_LOG_ATTRS and not key.startswith("_"):
                extra_fields[key] = value

        event_name = str(extra_fields.pop("event", f"{record.name}.{record.levelname.lower()}"))
        operation = extra_fields.pop("operation", None)
        error_type = extra_fields.pop("error_type", None)
        error_message = extra_fields.pop("error_message", None)

        payload: dict[str, Any] = {
            "timestamp": datetime.fromtimestamp(record.created, tz=UTC).isoformat(),
            "level": record.levelname,
            "service_name": self._service_name,
            "environment": self._environment,
            "logger": record.name,
            "event": event_name,
            "message": redact_string(record.getMessage(), max_length=2000),
            "trace_id": trace_id,
            "span_id": span_id,
            "request_id": request_id,
        }
        if operation is not None:
            payload["operation"] = redact_string(str(operation), max_length=200)

        if record.exc_info and record.exc_info[0] is not None:
            exc_cls = record.exc_info[0]
            exc_val = record.exc_info[1]
            payload["error_type"] = str(error_type or exc_cls.__name__)
            payload["error_message"] = redact_string(
                str(error_message if error_message is not None else exc_val),
                max_length=1000,
            )
            tb_text = "".join(traceback.format_exception(*record.exc_info))
            payload["exception"] = redact_string(tb_text, max_length=4000)
        elif error_type is not None or error_message is not None:
            if error_type is not None:
                payload["error_type"] = redact_string(str(error_type), max_length=200)
            if error_message is not None:
                payload["error_message"] = redact_string(str(error_message), max_length=1000)

        if extra_fields:
            redacted = redact_data(extra_fields, max_string_length=1000)
            if isinstance(redacted, dict):
                for key, value in redacted.items():
                    if key not in payload:
                        payload[key] = value

        return json.dumps(payload, default=str, ensure_ascii=False)


def configure_logging(
    *,
    service_name: str = "autonomous-store-manager-backend",
    environment: str = "development",
    level: str = "INFO",
    log_format: str = "json",
) -> None:
    """Idempotently configure the root logger for structured JSON output."""
    root = logging.getLogger()
    numeric_level = getattr(logging, level.upper(), logging.INFO)
    root.setLevel(numeric_level)

    # Avoid duplicating handlers if called repeatedly (e.g., tests or reload)
    for existing in list(root.handlers):
        if getattr(existing, "_asm_observability", False):
            root.removeHandler(existing)

    handler = logging.StreamHandler(sys.stdout)
    handler.setLevel(numeric_level)
    if log_format.lower() == "json":
        handler.setFormatter(JsonLogFormatter(service_name=service_name, environment=environment))
    else:
        handler.setFormatter(
            logging.Formatter("%(asctime)s %(levelname)s %(name)s %(message)s")
        )
    handler._asm_observability = True  # type: ignore[attr-defined]
    root.addHandler(handler)

    # Keep noisy third-party loggers from flooding structured logs
    for noisy_logger in ("httpx", "httpcore", "urllib3", "opentelemetry.exporter"):
        logging.getLogger(noisy_logger).setLevel(max(numeric_level, logging.WARNING))
