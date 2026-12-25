"""OpenTelemetry tracing, metrics, middleware, and safe instrumentation setup."""

import contextlib
import logging
import re
import time
import uuid
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlsplit, urlunsplit

from fastapi import FastAPI
from opentelemetry import metrics, trace
from opentelemetry.exporter.otlp.proto.http.metric_exporter import OTLPMetricExporter
from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor
from opentelemetry.instrumentation.httpx import HTTPXClientInstrumentor
from opentelemetry.instrumentation.sqlalchemy import SQLAlchemyInstrumentor
from opentelemetry.sdk.metrics import MeterProvider
from opentelemetry.sdk.metrics.export import MetricExporter, PeriodicExportingMetricReader
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import ReadableSpan, TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor, SpanExporter, SpanExportResult
from opentelemetry.sdk.trace.sampling import ParentBased, TraceIdRatioBased
from sqlalchemy import Engine, event
from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint
from starlette.requests import Request
from starlette.responses import Response

from app.core.config import Settings
from app.observability.logging import reset_request_id, set_request_id
from app.observability.redaction import redact_string

logger = logging.getLogger(__name__)

EXCLUDED_URLS_REGEX = r".*/(health|ready|metrics)$"
_REQUEST_ID_RE = re.compile(r"^[A-Za-z0-9\-_.:]{1,128}$")
_URL_ATTR_KEYS = frozenset({"http.url", "url.full", "http.target"})
_DROP_ATTR_KEYS = frozenset(
    {
        "url.query",
        "http.request.header.authorization",
        "http.request.header.cookie",
        "http.request.header.x-api-key",
    }
)


def _strip_url_query(raw_url: str) -> str:
    """Remove query string and fragment from URL attributes before export."""
    parts = urlsplit(raw_url)
    if parts.query or parts.fragment:
        return urlunsplit((parts.scheme, parts.netloc, parts.path, "", ""))
    return raw_url


def sanitize_span_attributes(attrs: dict[str, Any] | None) -> dict[str, Any]:
    """Sanitize a span's attributes dictionary before export to any external backend."""
    if not attrs:
        return {}
    cleaned: dict[str, Any] = {}
    for key, val in attrs.items():
        lowered = key.lower()
        if lowered in _DROP_ATTR_KEYS or lowered.startswith("http.request.header."):
            continue
        if isinstance(val, str):
            if lowered in _URL_ATTR_KEYS:
                cleaned[key] = redact_string(_strip_url_query(val), max_length=500)
            else:
                cleaned[key] = redact_string(val, max_length=1000)
        else:
            cleaned[key] = val
    return cleaned


class RedactingSpanExporter(SpanExporter):
    """Wraps any SpanExporter to redact secrets and strip URL query params before export."""

    def __init__(self, wrapped: SpanExporter) -> None:
        self._wrapped = wrapped

    def export(self, spans: Any) -> SpanExportResult:
        sanitized: list[ReadableSpan] = []
        for span in spans:
            if hasattr(span, "_attributes") and isinstance(span._attributes, dict):
                span._attributes = sanitize_span_attributes(span._attributes)
            if hasattr(span, "_events") and span._events:
                for ev in span._events:
                    if hasattr(ev, "_attributes") and isinstance(ev._attributes, dict):
                        ev._attributes = sanitize_span_attributes(ev._attributes)
            sanitized.append(span)
        return self._wrapped.export(sanitized)

    def shutdown(self) -> None:
        self._wrapped.shutdown()

    def force_flush(self, timeout_millis: int = 30000) -> bool:
        return self._wrapped.force_flush(timeout_millis=timeout_millis)

_tracer_provider: TracerProvider | None = None
_meter_provider: MeterProvider | None = None
_metrics_bundle: "ObservabilityMetrics | None" = None
_httpx_instrumented = False
_instrumented_engine_ids: set[int] = set()


def _parse_otlp_headers(raw: str) -> dict[str, str]:
    headers: dict[str, str] = {}
    for pair in raw.split(","):
        if "=" not in pair:
            continue
        key, val = pair.split("=", 1)
        k = key.strip()
        v = val.strip()
        if k and v:
            headers[k] = v
    return headers


def _normalize_otlp_signal_url(endpoint: str, signal_path: str) -> str:
    cleaned = endpoint.strip().rstrip("/")
    if cleaned.endswith(signal_path):
        return cleaned
    if cleaned.endswith("/v1/traces") or cleaned.endswith("/v1/metrics"):
        return cleaned.rsplit("/v1/", 1)[0] + signal_path
    return cleaned + signal_path


@dataclass
class ObservabilityState:
    """Safe startup status for OpenTelemetry initialization."""

    status: str  # disabled | local_only | enabled | init_failed
    tracing_enabled: bool
    metrics_enabled: bool
    otlp_configured: bool
    sample_rate: float
    error_type: str | None = None


class ObservabilityMetrics:
    """Low-cardinality OpenTelemetry metric instruments for API, AI, worker, and DB."""

    def __init__(self, meter: metrics.Meter) -> None:
        # API metrics
        self.http_requests_total = meter.create_counter(
            name="asm.http.requests.total",
            description="Total inbound HTTP requests processed.",
            unit="1",
        )
        self.http_request_duration_ms = meter.create_histogram(
            name="asm.http.request.duration",
            description="Inbound HTTP request duration.",
            unit="ms",
        )
        self.http_errors_total = meter.create_counter(
            name="asm.http.errors.total",
            description="Total HTTP 5xx or unhandled request errors.",
            unit="1",
        )

        # AI / Copilot metrics
        self.llm_requests_total = meter.create_counter(
            name="asm.llm.requests.total",
            description="Total LLM provider calls.",
            unit="1",
        )
        self.llm_request_duration_ms = meter.create_histogram(
            name="asm.llm.request.duration",
            description="LLM provider call latency.",
            unit="ms",
        )
        self.llm_tokens_total = meter.create_counter(
            name="asm.llm.tokens.total",
            description="Total tokens reported by LLM providers.",
            unit="1",
        )
        self.llm_errors_total = meter.create_counter(
            name="asm.llm.errors.total",
            description="Total LLM provider errors.",
            unit="1",
        )
        self.copilot_tool_duration_ms = meter.create_histogram(
            name="asm.copilot.tool.duration",
            description="Copilot tool execution latency.",
            unit="ms",
        )
        self.copilot_tool_errors_total = meter.create_counter(
            name="asm.copilot.tool.errors.total",
            description="Total Copilot tool execution failures.",
            unit="1",
        )

        # Background worker metrics
        self.worker_jobs_total = meter.create_counter(
            name="asm.worker.jobs.total",
            description="Total background worker jobs processed.",
            unit="1",
        )
        self.worker_job_duration_ms = meter.create_histogram(
            name="asm.worker.job.duration",
            description="Background worker job execution duration.",
            unit="ms",
        )
        self.worker_job_retries_total = meter.create_counter(
            name="asm.worker.job.retries.total",
            description="Total background worker job retries.",
            unit="1",
        )
        self.worker_queue_pending = meter.create_gauge(
            name="asm.worker.queue.pending",
            description="Number of pending jobs observed in the PostgreSQL queue.",
            unit="1",
        )
        self.worker_oldest_pending_age_seconds = meter.create_gauge(
            name="asm.worker.queue.oldest_pending_age",
            description="Age in seconds of the oldest pending job in the queue.",
            unit="s",
        )

        # Database metrics
        self.db_checkout_failures_total = meter.create_counter(
            name="asm.db.pool.checkout_failures.total",
            description="Total SQLAlchemy connection pool checkout failures.",
            unit="1",
        )
        self.db_pool_checked_out = meter.create_gauge(
            name="asm.db.pool.checked_out",
            description="Current checked-out connections in the SQLAlchemy pool.",
            unit="1",
        )
        self.db_pool_overflow = meter.create_gauge(
            name="asm.db.pool.overflow",
            description="Current overflow connections in the SQLAlchemy pool.",
            unit="1",
        )


def get_tracer_provider() -> TracerProvider | None:
    """Return the configured SDK TracerProvider, if initialized."""
    return _tracer_provider


def get_tracer(name: str = "app") -> trace.Tracer:
    """Return a tracer from the active provider (safe no-op if unconfigured)."""
    if _tracer_provider is not None:
        return _tracer_provider.get_tracer(name)
    return trace.get_tracer(name)


def get_metrics() -> ObservabilityMetrics | None:
    """Return the shared low-cardinality metrics bundle, if initialized."""
    return _metrics_bundle


def init_telemetry(
    settings: Settings,
    *,
    service_name_override: str | None = None,
    span_exporter_override: SpanExporter | None = None,
    metric_exporter_override: MetricExporter | None = None,
) -> ObservabilityState:
    """Initialize OpenTelemetry tracing and metrics safely without crashing the app."""
    global _tracer_provider, _meter_provider, _metrics_bundle

    if not settings.otel_enabled:
        logger.info(
            "OpenTelemetry is disabled via configuration.",
            extra={"event": "observability.otel.status", "status": "disabled"},
        )
        return ObservabilityState(
            status="disabled",
            tracing_enabled=False,
            metrics_enabled=False,
            otlp_configured=False,
            sample_rate=settings.otel_trace_sample_rate,
        )

    service_name = service_name_override or settings.otel_service_name
    resource = Resource.create(
        {
            "service.name": service_name,
            "service.version": settings.otel_service_version,
            "deployment.environment": settings.app_env,
        }
    )

    try:
        sampler = ParentBased(root=TraceIdRatioBased(settings.otel_trace_sample_rate))
        tp = TracerProvider(resource=resource, sampler=sampler)

        otlp_endpoint = (settings.otel_exporter_otlp_endpoint or "").strip()
        otlp_headers = _parse_otlp_headers(settings.otel_exporter_otlp_headers)
        timeout_sec = max(0.5, settings.otel_exporter_timeout_ms / 1000.0)
        otlp_configured = bool(otlp_endpoint or span_exporter_override is not None)

        if span_exporter_override is not None:
            tp.add_span_processor(
                BatchSpanProcessor(
                    RedactingSpanExporter(span_exporter_override),
                    max_queue_size=2048,
                    max_export_batch_size=512,
                    export_timeout_millis=settings.otel_exporter_timeout_ms,
                )
            )
        elif otlp_endpoint:
            trace_url = _normalize_otlp_signal_url(otlp_endpoint, "/v1/traces")
            exporter = OTLPSpanExporter(
                endpoint=trace_url,
                headers=otlp_headers or None,
                timeout=timeout_sec,
            )
            tp.add_span_processor(
                BatchSpanProcessor(
                    RedactingSpanExporter(exporter),
                    max_queue_size=2048,
                    max_export_batch_size=512,
                    export_timeout_millis=settings.otel_exporter_timeout_ms,
                )
            )

        _tracer_provider = tp
        # Only set global provider if not already set (OTel allows setting once per process)
        existing_tp = trace.get_tracer_provider()
        if existing_tp.__class__.__name__ == "ProxyTracerProvider":
            trace.set_tracer_provider(tp)

        metrics_active = False
        if settings.otel_metrics_enabled:
            readers: list[PeriodicExportingMetricReader] = []
            if metric_exporter_override is not None:
                readers.append(
                    PeriodicExportingMetricReader(
                        metric_exporter_override,
                        export_interval_millis=settings.otel_metrics_export_interval_ms,
                    )
                )
            elif otlp_endpoint:
                metrics_url = _normalize_otlp_signal_url(otlp_endpoint, "/v1/metrics")
                m_exporter = OTLPMetricExporter(
                    endpoint=metrics_url,
                    headers=otlp_headers or None,
                    timeout=timeout_sec,
                )
                readers.append(
                    PeriodicExportingMetricReader(
                        m_exporter,
                        export_interval_millis=settings.otel_metrics_export_interval_ms,
                    )
                )
            mp = MeterProvider(resource=resource, metric_readers=readers)
            _meter_provider = mp
            existing_mp = metrics.get_meter_provider()
            if existing_mp.__class__.__name__ == "_ProxyMeterProvider":
                metrics.set_meter_provider(mp)
            _metrics_bundle = ObservabilityMetrics(mp.get_meter(service_name))
            metrics_active = True

        status = "enabled" if otlp_configured else "local_only"
        logger.info(
            "OpenTelemetry initialized.",
            extra={
                "event": "observability.otel.status",
                "status": status,
                "service_name": service_name,
                "otlp_configured": otlp_configured,
                "metrics_enabled": metrics_active,
                "sample_rate": settings.otel_trace_sample_rate,
            },
        )
        return ObservabilityState(
            status=status,
            tracing_enabled=True,
            metrics_enabled=metrics_active,
            otlp_configured=otlp_configured,
            sample_rate=settings.otel_trace_sample_rate,
        )
    except Exception as exc:
        logger.warning(
            "OpenTelemetry initialization failed; continuing without telemetry.",
            extra={
                "event": "observability.otel.status",
                "status": "init_failed",
                "error_type": type(exc).__name__,
                "error_message": redact_string(str(exc), max_length=300),
            },
        )
        return ObservabilityState(
            status="init_failed",
            tracing_enabled=False,
            metrics_enabled=False,
            otlp_configured=False,
            sample_rate=settings.otel_trace_sample_rate,
            error_type=type(exc).__name__,
        )


def instrument_fastapi_app(application: FastAPI) -> None:
    """Instrument a FastAPI application instance with OpenTelemetry tracing."""
    try:
        FastAPIInstrumentor.instrument_app(
            application,
            tracer_provider=_tracer_provider,
            excluded_urls=EXCLUDED_URLS_REGEX,
        )
    except Exception as exc:
        logger.warning(
            "Failed to instrument FastAPI with OpenTelemetry.",
            extra={
                "event": "observability.fastapi.instrument_failed",
                "error_type": type(exc).__name__,
                "error_message": redact_string(str(exc), max_length=300),
            },
        )


def instrument_sqlalchemy_engine(engine: Engine, *, db_role: str = "runtime") -> None:
    """Instrument a SQLAlchemy engine without capturing bind parameters or raw literals."""
    engine_id = id(engine)
    if engine_id in _instrumented_engine_ids:
        return
    try:
        SQLAlchemyInstrumentor().instrument(  # type: ignore[no-untyped-call]
            engine=engine,
            tracer_provider=_tracer_provider,
            enable_commenter=False,
            skip_dep_check=True,
        )
        _register_pool_listeners(engine, db_role=db_role)
        _instrumented_engine_ids.add(engine_id)
    except Exception as exc:
        logger.warning(
            "Failed to instrument SQLAlchemy engine with OpenTelemetry.",
            extra={
                "event": "observability.sqlalchemy.instrument_failed",
                "db_role": db_role,
                "error_type": type(exc).__name__,
                "error_message": redact_string(str(exc), max_length=300),
            },
        )


def _register_pool_listeners(engine: Engine, *, db_role: str) -> None:
    @event.listens_for(engine, "checkout")
    def _on_checkout(_dbapi_conn: Any, _conn_record: Any, _conn_proxy: Any) -> None:
        m = _metrics_bundle
        if m is None:
            return
        pool = engine.pool
        try:
            checked_out = getattr(pool, "checkedout", lambda: None)()
            overflow = getattr(pool, "overflow", lambda: None)()
            if checked_out is not None:
                m.db_pool_checked_out.set(checked_out, {"db.role": db_role})
            if overflow is not None:
                m.db_pool_overflow.set(overflow, {"db.role": db_role})
        except Exception:
            pass

    @event.listens_for(engine, "handle_error")
    def _on_error(exception_context: Any) -> None:
        m = _metrics_bundle
        if m is not None and getattr(exception_context, "is_disconnect", False):
            m.db_checkout_failures_total.add(1, {"db.role": db_role})


def instrument_httpx() -> None:
    """Globally instrument outbound httpx clients for MCP and external HTTP tracing."""
    global _httpx_instrumented
    if _httpx_instrumented:
        return
    try:
        HTTPXClientInstrumentor().instrument(tracer_provider=_tracer_provider)  # type: ignore[no-untyped-call]
        _httpx_instrumented = True
    except Exception as exc:
        logger.warning(
            "Failed to instrument HTTPX with OpenTelemetry.",
            extra={
                "event": "observability.httpx.instrument_failed",
                "error_type": type(exc).__name__,
                "error_message": redact_string(str(exc), max_length=300),
            },
        )


def record_worker_queue_snapshot(
    *, pending_count: int, oldest_pending_age_seconds: float, queue_name: str = "execution"
) -> None:
    """Safely record low-cardinality worker queue depth and age metrics."""
    m = _metrics_bundle
    if m is None:
        return
    try:
        attrs = {"queue.name": queue_name}
        m.worker_queue_pending.set(max(0, pending_count), attrs)
        m.worker_oldest_pending_age_seconds.set(max(0.0, oldest_pending_age_seconds), attrs)
    except Exception:
        pass


def shutdown_telemetry(timeout_millis: int = 3000) -> None:
    """Gracefully flush and shut down OpenTelemetry providers without raising."""
    if _tracer_provider is not None:
        with contextlib.suppress(Exception):
            _tracer_provider.force_flush(timeout_millis=timeout_millis)
    if _meter_provider is not None:
        with contextlib.suppress(Exception):
            _meter_provider.force_flush(timeout_millis=timeout_millis)


def _resolve_route_template(request: Request) -> str:
    route = request.scope.get("route")
    path = getattr(route, "path", None)
    if isinstance(path, str) and path:
        return path
    return "unmatched"


class ObservabilityMiddleware(BaseHTTPMiddleware):
    """Correlates request IDs, records low-cardinality API metrics, and emits JSON access logs."""

    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> Response:
        incoming_id = request.headers.get("x-request-id", "").strip()
        request_id = incoming_id if _REQUEST_ID_RE.match(incoming_id) else str(uuid.uuid4())
        token = set_request_id(request_id)
        start = time.perf_counter()
        status_code = 500
        try:
            response = await call_next(request)
            status_code = response.status_code
            response.headers["X-Request-ID"] = request_id
            return response
        except Exception as exc:
            status_code = 500
            duration_ms = (time.perf_counter() - start) * 1000.0
            route_template = _resolve_route_template(request)
            self._record_metrics(request.method, route_template, status_code, duration_ms)
            logger.error(
                "HTTP request failed with unhandled exception.",
                exc_info=exc,
                extra={
                    "event": "http.request.failed",
                    "operation": f"{request.method} {route_template}",
                    "http_method": request.method,
                    "route": route_template,
                    "status_code": status_code,
                    "duration_ms": round(duration_ms, 2),
                },
            )
            raise
        else:
            duration_ms = (time.perf_counter() - start) * 1000.0
            route_template = _resolve_route_template(request)
            self._record_metrics(request.method, route_template, status_code, duration_ms)
            # Skip noisy successful health/readiness logs
            if route_template in {"/health", "/ready", "/metrics"} and status_code < 400:
                pass
            elif status_code >= 500:
                logger.error(
                    "HTTP request completed with server error.",
                    extra={
                        "event": "http.request.completed",
                        "operation": f"{request.method} {route_template}",
                        "http_method": request.method,
                        "route": route_template,
                        "status_code": status_code,
                        "duration_ms": round(duration_ms, 2),
                    },
                )
            elif status_code >= 400:
                logger.warning(
                    "HTTP request completed with client error.",
                    extra={
                        "event": "http.request.completed",
                        "operation": f"{request.method} {route_template}",
                        "http_method": request.method,
                        "route": route_template,
                        "status_code": status_code,
                        "duration_ms": round(duration_ms, 2),
                    },
                )
            else:
                logger.info(
                    "HTTP request completed.",
                    extra={
                        "event": "http.request.completed",
                        "operation": f"{request.method} {route_template}",
                        "http_method": request.method,
                        "route": route_template,
                        "status_code": status_code,
                        "duration_ms": round(duration_ms, 2),
                    },
                )
        finally:
            reset_request_id(token)

    @staticmethod
    def _record_metrics(
        method: str, route_template: str, status_code: int, duration_ms: float
    ) -> None:
        m = _metrics_bundle
        if m is None:
            return
        try:
            attrs: dict[str, str | int] = {
                "http.request.method": method,
                "http.route": route_template,
                "http.response.status_code": status_code,
            }
            m.http_requests_total.add(1, attrs)
            m.http_request_duration_ms.record(duration_ms, attrs)
            if status_code >= 500:
                m.http_errors_total.add(
                    1,
                    {
                        "http.request.method": method,
                        "http.route": route_template,
                    },
                )
        except Exception:
            pass
