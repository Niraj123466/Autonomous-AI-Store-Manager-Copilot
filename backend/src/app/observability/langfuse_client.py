"""Optional Langfuse v4 integration sharing the active OpenTelemetry TracerProvider."""

import logging
from collections.abc import Iterator
from contextlib import contextmanager, suppress
from typing import Any, Literal

from langfuse import Langfuse, is_langfuse_span, propagate_attributes
from opentelemetry import trace
from opentelemetry.sdk.trace.export import SpanExporter

from app.core.config import Settings
from app.observability.redaction import langfuse_mask, mask_ai_payload, redact_string
from app.observability.telemetry import get_tracer, get_tracer_provider

logger = logging.getLogger(__name__)

_langfuse_client: Langfuse | None = None
_capture_ai_content: bool = False
_langfuse_env: str = "development"


def init_langfuse(
    settings: Settings,
    *,
    span_exporter_override: SpanExporter | None = None,
) -> str:
    """Initialize Langfuse v4 client when enabled and credentials are provided.

    Returns a safe status string: 'disabled' | 'missing_credentials' | 'enabled' | 'init_failed'.
    """
    global _langfuse_client, _capture_ai_content, _langfuse_env

    _capture_ai_content = settings.observability_capture_ai_content
    _langfuse_env = settings.langfuse_tracing_environment or settings.app_env

    if not settings.langfuse_enabled:
        _langfuse_client = None
        logger.info(
            "Langfuse observability is disabled.",
            extra={"event": "observability.langfuse.status", "status": "disabled"},
        )
        return "disabled"

    public_key = (settings.langfuse_public_key or "").strip()
    secret_key = (settings.langfuse_secret_key or "").strip()
    if not public_key or not secret_key:
        _langfuse_client = None
        logger.warning(
            "Langfuse is enabled but credentials are missing; degrading gracefully.",
            extra={"event": "observability.langfuse.status", "status": "missing_credentials"},
        )
        return "missing_credentials"

    try:
        kwargs: dict[str, Any] = {
            "public_key": public_key,
            "secret_key": secret_key,
            "host": settings.langfuse_host.strip() or "https://cloud.langfuse.com",
            "environment": _langfuse_env,
            "release": settings.otel_service_version,
            "tracing_enabled": True,
            "sample_rate": settings.otel_trace_sample_rate,
            "mask": langfuse_mask,
            "should_export_span": is_langfuse_span,
            "timeout": max(1, int(settings.otel_exporter_timeout_ms / 1000)),
        }
        shared_tp = get_tracer_provider()
        if shared_tp is not None:
            kwargs["tracer_provider"] = shared_tp
        if span_exporter_override is not None:
            kwargs["span_exporter"] = span_exporter_override

        _langfuse_client = Langfuse(**kwargs)
        logger.info(
            "Langfuse observability initialized.",
            extra={
                "event": "observability.langfuse.status",
                "status": "enabled",
                "environment": _langfuse_env,
                "capture_ai_content": _capture_ai_content,
            },
        )
        return "enabled"
    except Exception as exc:
        _langfuse_client = None
        logger.warning(
            "Langfuse initialization failed; continuing without Langfuse.",
            extra={
                "event": "observability.langfuse.status",
                "status": "init_failed",
                "error_type": type(exc).__name__,
                "error_message": redact_string(str(exc), max_length=300),
            },
        )
        return "init_failed"


def get_langfuse_client() -> Langfuse | None:
    """Return active Langfuse client or None if disabled/unavailable."""
    return _langfuse_client


def set_langfuse_client_for_tests(
    client: Langfuse | None, *, capture_ai_content: bool = False
) -> None:
    """Helper for unit tests using an in-memory span exporter."""
    global _langfuse_client, _capture_ai_content
    _langfuse_client = client
    _capture_ai_content = capture_ai_content


def should_capture_ai_content() -> bool:
    """Return whether masked AI content capture is enabled."""
    return _capture_ai_content


def shutdown_langfuse() -> None:
    """Flush and shut down Langfuse client safely without raising."""
    if _langfuse_client is None:
        return
    with suppress(Exception):
        _langfuse_client.flush()


class ObservationHandle:
    """Minimal safe handle allowing callers to attach masked outputs/usage without raising."""

    def __init__(self, *, lf_obs: Any | None, otel_span: trace.Span | None) -> None:
        self._lf_obs = lf_obs
        self._otel_span = otel_span

    def update(
        self,
        *,
        output: Any | None = None,
        metadata: dict[str, Any] | None = None,
        model: str | None = None,
        usage_details: dict[str, int] | None = None,
        level: Literal["DEBUG", "DEFAULT", "WARNING", "ERROR"] | None = None,
        status_message: str | None = None,
    ) -> None:
        masked_output = (
            mask_ai_payload(output, capture_content=_capture_ai_content)
            if output is not None
            else None
        )
        if self._lf_obs is not None:
            try:
                kwargs: dict[str, Any] = {}
                if masked_output is not None:
                    kwargs["output"] = masked_output
                if metadata is not None:
                    kwargs["metadata"] = metadata
                if model is not None:
                    kwargs["model"] = model
                if usage_details is not None:
                    kwargs["usage_details"] = usage_details
                if level is not None:
                    kwargs["level"] = level
                if status_message is not None:
                    kwargs["status_message"] = redact_string(status_message, max_length=300)
                if kwargs:
                    self._lf_obs.update(**kwargs)
            except Exception:
                pass
        if self._otel_span is not None:
            try:
                if model is not None:
                    self._otel_span.set_attribute("gen_ai.request.model", model)
                if usage_details:
                    if "input" in usage_details:
                        self._otel_span.set_attribute(
                            "gen_ai.usage.input_tokens", int(usage_details["input"])
                        )
                    if "output" in usage_details:
                        self._otel_span.set_attribute(
                            "gen_ai.usage.output_tokens", int(usage_details["output"])
                        )
                if metadata:
                    for key, val in metadata.items():
                        if isinstance(val, str | int | float | bool):
                            self._otel_span.set_attribute(f"asm.{key}", val)
                if level == "ERROR" and status_message:
                    self._otel_span.set_status(
                        trace.Status(
                            trace.StatusCode.ERROR,
                            redact_string(status_message, max_length=200),
                        )
                    )
            except Exception:
                pass


@contextmanager
def observe_operation(
    name: str,
    *,
    as_type: Literal["span", "agent", "tool", "chain", "generation", "guardrail"] = "span",
    input_data: Any | None = None,
    metadata: dict[str, Any] | None = None,
    model: str | None = None,
    tags: list[str] | None = None,
    trace_name: str | None = None,
) -> Iterator[ObservationHandle]:
    """Emit a single nested observation in Langfuse (if enabled) or OpenTelemetry otherwise.

    Guarantees:
    - Never creates duplicate Langfuse+OTel spans for the same operation.
    - Masks input_data before export according to `observability_capture_ai_content`.
    - Never lets observability exceptions break application logic.
    """
    masked_input = (
        mask_ai_payload(input_data, capture_content=_capture_ai_content)
        if input_data is not None
        else None
    )
    lf = _langfuse_client
    if lf is not None:
        try:
            obs_cm = lf.start_as_current_observation(
                name=name,
                as_type=as_type,  # type: ignore[arg-type]
                input=masked_input,
                metadata=metadata,
                model=model,
            )
            obs = obs_cm.__enter__()
        except Exception:
            # Fall back to standard OTel span if Langfuse observation creation fails
            lf = None
            obs_cm = None
            obs = None
        if lf is not None and obs_cm is not None:
            attr_cm = None
            if tags or trace_name:
                try:
                    attr_cm = propagate_attributes(
                        tags=tags,
                        trace_name=trace_name,
                        environment=_langfuse_env,
                    )
                    attr_cm.__enter__()
                except Exception:
                    attr_cm = None
            handle = ObservationHandle(lf_obs=obs, otel_span=trace.get_current_span())
            exc_info: tuple[Any, Any, Any] = (None, None, None)
            try:
                yield handle
            except Exception as exc:
                exc_info = (type(exc), exc, exc.__traceback__)
                handle.update(level="ERROR", status_message=type(exc).__name__)
                raise
            finally:
                if attr_cm is not None:
                    with suppress(Exception):
                        attr_cm.__exit__(*exc_info)
                with suppress(Exception):
                    obs_cm.__exit__(*exc_info)
            return

    tracer = get_tracer("app.observability")
    with tracer.start_as_current_span(name) as span:
        if model:
            span.set_attribute("gen_ai.request.model", model)
        if metadata:
            for key, val in metadata.items():
                if isinstance(val, str | int | float | bool):
                    span.set_attribute(f"asm.{key}", val)
        handle = ObservationHandle(lf_obs=None, otel_span=span)
        try:
            yield handle
        except Exception as exc:
            span.record_exception(exc)
            span.set_status(trace.Status(trace.StatusCode.ERROR, type(exc).__name__))
            raise
