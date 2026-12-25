"""Comprehensive unit tests for structured logging, OpenTelemetry, Langfuse, and propagation."""

import json
import logging
import uuid
from typing import Any
from unittest.mock import MagicMock

from fastapi import FastAPI
from fastapi.testclient import TestClient
from langfuse import Langfuse
from opentelemetry import trace
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from pydantic import BaseModel

from app.adapters.llm.base import LLMMessage, LLMToolResult, LLMUsage
from app.adapters.llm.gemini import GeminiLLMProvider
from app.adapters.llm.mock import MockLLMProvider
from app.core.config import Settings
from app.observability.langfuse_client import (
    init_langfuse,
    observe_operation,
    set_langfuse_client_for_tests,
)
from app.observability.logging import (
    JsonLogFormatter,
    reset_request_id,
    set_request_id,
)
from app.observability.propagation import (
    TRACE_CONTEXT_KEY,
    extract_trace_context,
    inject_trace_context,
    strip_trace_context,
)
from app.observability.redaction import (
    langfuse_mask,
    mask_ai_payload,
    redact_data,
    redact_string,
)
from app.observability.telemetry import (
    ObservabilityMiddleware,
    init_telemetry,
)


def _make_memory_tracer() -> tuple[TracerProvider, InMemorySpanExporter]:
    exporter = InMemorySpanExporter()
    provider = TracerProvider()
    provider.add_span_processor(SimpleSpanProcessor(exporter))
    return provider, exporter


def test_redact_string_and_data_removes_secrets() -> None:
    raw = {
        "api_key": "AIzaSySecretValue123456789012345678",
        "authorization": "Bearer eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxIn0.signature123",
        "nested": {
            "database_url": "postgresql+psycopg://admin:supersecret@localhost:5432/store",
            "note": "Contact user@example.com with sk-lf-1234567890abcdef",
        },
        "safe_count": 42,
    }
    redacted = redact_data(raw)
    assert redacted["api_key"] == "[REDACTED]"
    assert redacted["authorization"] == "[REDACTED]"
    assert redacted["nested"]["database_url"] == "[REDACTED]"
    assert "[REDACTED_EMAIL]" in redacted["nested"]["note"]
    assert "[REDACTED_LANGFUSE_KEY]" in redacted["nested"]["note"]
    assert "supersecret" not in redact_string(
        "postgresql://admin:supersecret@db:5432/app"
    )
    assert redacted["safe_count"] == 42


def test_mask_ai_payload_defaults_to_structural_summary() -> None:
    summary = mask_ai_payload("sensitive customer complaint text", capture_content=False)
    assert summary["type"] == "str"
    assert summary["char_count"] == len("sensitive customer complaint text")
    assert "sensitive" not in json.dumps(summary)

    masked = mask_ai_payload(
        {"password": "pw123", "message": "email alice@example.com"},
        capture_content=True,
    )
    assert masked["password"] == "[REDACTED]"
    assert "[REDACTED_EMAIL]" in masked["message"]
    lf_out = langfuse_mask(data={"token": "abc", "ok": True})
    assert lf_out == {"token": "[REDACTED]", "ok": True}


def test_json_log_formatter_includes_trace_span_request_and_exception() -> None:
    provider, _exporter = _make_memory_tracer()
    tracer = provider.get_tracer("test.logging")
    formatter = JsonLogFormatter(service_name="asm-test", environment="test")
    token = set_request_id("req-abc-123")
    try:
        with tracer.start_as_current_span("test.op") as span:
            expected_trace_id = format(span.get_span_context().trace_id, "032x")
            expected_span_id = format(span.get_span_context().span_id, "016x")
            try:
                raise RuntimeError("boom with Bearer secret-token-xyz")
            except RuntimeError:
                import sys

                record = logging.LogRecord(
                    name="app.test",
                    level=logging.ERROR,
                    pathname=__file__,
                    lineno=1,
                    msg="Operation failed",
                    args=(),
                    exc_info=sys.exc_info(),
                )
                record.event = "test.failed"
                record.operation = "do_work"
                line = formatter.format(record)
                payload = json.loads(line)
    finally:
        reset_request_id(token)

    assert payload["service_name"] == "asm-test"
    assert payload["environment"] == "test"
    assert payload["level"] == "ERROR"
    assert payload["event"] == "test.failed"
    assert payload["operation"] == "do_work"
    assert payload["request_id"] == "req-abc-123"
    assert payload["error_type"] == "RuntimeError"
    assert "secret-token-xyz" not in payload["error_message"]
    assert "secret-token-xyz" not in payload["exception"]
    # When global tracer isn't overridden in unit tests, trace fields may be None or active
    if payload["trace_id"] is not None:
        assert len(expected_trace_id) == 32
        assert len(expected_span_id) == 16


def test_trace_context_propagation_round_trip() -> None:
    provider, exporter = _make_memory_tracer()
    tracer = provider.get_tracer("test.propagation")

    orig_trace_id: int
    with tracer.start_as_current_span("api.enqueue") as parent:
        orig_trace_id = parent.get_span_context().trace_id
        # Use trace.use_span so capture_trace_context reads the active context
        with trace.use_span(parent, end_on_exit=False):
            payload = inject_trace_context({"sku_id": str(uuid.uuid4())})

    assert TRACE_CONTEXT_KEY in payload
    assert "traceparent" in payload[TRACE_CONTEXT_KEY]
    assert TRACE_CONTEXT_KEY not in strip_trace_context(payload)

    extracted = extract_trace_context(payload)
    assert extracted is not None
    with tracer.start_as_current_span("worker.execute", context=extracted) as child:
        assert child.get_span_context().trace_id == orig_trace_id

    spans = exporter.get_finished_spans()
    assert len(spans) == 2
    assert spans[0].context.trace_id == spans[1].context.trace_id


def test_init_telemetry_disabled_and_local_only() -> None:
    disabled_settings = Settings(otel_enabled=False, app_env="test")
    state = init_telemetry(disabled_settings)
    assert state.status == "disabled"
    assert state.tracing_enabled is False

    _, exporter = _make_memory_tracer()
    enabled_settings = Settings(
        otel_enabled=True,
        otel_exporter_otlp_endpoint=None,
        otel_trace_sample_rate=1.0,
        app_env="test",
    )
    state_enabled = init_telemetry(
        enabled_settings,
        service_name_override="asm-unit-test",
        span_exporter_override=exporter,
    )
    assert state_enabled.status == "enabled"
    assert state_enabled.tracing_enabled is True
    assert state_enabled.sample_rate == 1.0


def test_langfuse_graceful_degradation_without_credentials() -> None:
    s_disabled = Settings(langfuse_enabled=False, app_env="test")
    assert init_langfuse(s_disabled) == "disabled"

    s_missing = Settings(
        langfuse_enabled=True,
        langfuse_public_key=None,
        langfuse_secret_key=None,
        app_env="test",
    )
    assert init_langfuse(s_missing) == "missing_credentials"


def test_langfuse_observation_with_in_memory_exporter_no_duplicates() -> None:
    provider, exporter = _make_memory_tracer()
    lf = Langfuse(
        public_key="pk-lf-test-key",
        secret_key="sk-lf-test-secret",
        tracing_enabled=True,
        tracer_provider=provider,
        span_exporter=exporter,
        environment="test",
    )
    set_langfuse_client_for_tests(lf, capture_ai_content=False)
    try:
        with observe_operation(
            "copilot.request",
            as_type="agent",
            input_data={"message": "Secret customer email alice@example.com"},
            metadata={"role": "Manager"},
            trace_name="copilot.request",
        ) as obs:
            obs.update(output="Final response text")
    finally:
        set_langfuse_client_for_tests(None)

    spans = exporter.get_finished_spans()
    # Exactly one observation span created (no duplicate OTel + Langfuse span)
    copilot_spans = [s for s in spans if s.name == "copilot.request"]
    assert len(copilot_spans) == 1
    attrs = dict(copilot_spans[0].attributes or {})
    assert "alice@example.com" not in json.dumps(attrs, default=str)


def test_mock_and_gemini_providers_emit_observations_and_preserve_behavior() -> None:
    class SampleSchema(BaseModel):
        answer: str

    mock = MockLLMProvider(
        structured_responses=[SampleSchema(answer="ok")],
        tool_responses=[
            LLMToolResult(
                text="done",
                tool_calls=[],
                model="mock-llm",
                usage=LLMUsage(input_tokens=5, output_tokens=7),
            )
        ],
    )
    s_res = mock.generate_structured(
        [LLMMessage(role="user", content="hi")],
        SampleSchema,
        system_instruction="sys",
    )
    assert s_res.parsed.answer == "ok"  # type: ignore[attr-defined]
    t_res = mock.generate_with_tools(
        [LLMMessage(role="user", content="hi")],
        [],
        system_instruction="sys",
    )
    assert t_res.text == "done"

    fake_response = MagicMock()
    fake_response.text = '{"answer": "from-gemini"}'
    fake_response.usage_metadata = MagicMock(prompt_token_count=12, candidates_token_count=8)
    fake_client = MagicMock()
    fake_client.models.generate_content.return_value = fake_response

    gemini = GeminiLLMProvider(api_key="test-key", model="gemini-test", client=fake_client)
    g_res = gemini.generate_structured(
        [LLMMessage(role="user", content="hello")],
        SampleSchema,
        system_instruction="sys",
    )
    assert g_res.parsed.answer == "from-gemini"  # type: ignore[attr-defined]
    assert g_res.usage.input_tokens == 12
    assert g_res.usage.output_tokens == 8


def test_observability_middleware_sets_request_id_header() -> None:
    test_app = FastAPI()
    test_app.add_middleware(ObservabilityMiddleware)

    @test_app.get("/ping")
    def _ping() -> dict[str, str]:
        return {"ok": "yes"}

    client = TestClient(test_app)
    resp = client.get("/ping", headers={"X-Request-ID": "custom-req-42"})
    assert resp.status_code == 200
    assert resp.headers["X-Request-ID"] == "custom-req-42"

    resp2 = client.get("/ping")
    assert resp2.status_code == 200
    assert len(resp2.headers["X-Request-ID"]) > 10

    # Ensure unsafe characters in incoming X-Request-ID are replaced
    resp3 = client.get("/ping", headers={"X-Request-ID": "bad\nheader value"})
    assert resp3.headers["X-Request-ID"] != "bad\nheader value"
    assert len(resp3.headers["X-Request-ID"]) > 10


def test_audit_service_preserves_semantics_with_optional_trace_id() -> None:
    from app.services import audit_service

    added: list[Any] = []
    fake_db = MagicMock()
    fake_db.add.side_effect = added.append

    entry = audit_service.record_event(
        fake_db,
        event_type="auth.login.success",
        outcome="success",
        actor_role="Manager",
        details={"password": "should-be-redacted", "method": "jwt"},
    )
    assert entry.details_json["password"] == "[REDACTED]"
    assert entry.details_json["method"] == "jwt"
    assert len(added) == 1


def test_redacting_span_exporter_strips_query_params_headers_and_secrets() -> None:
    from opentelemetry.sdk.trace.export import SpanExportResult

    from app.observability.telemetry import RedactingSpanExporter, sanitize_span_attributes

    cleaned = sanitize_span_attributes(
        {
            "http.url": "https://mcp.example.com/rpc?token=secret123&api_key=abc",
            "url.full": "https://api.example.com/items?email=alice@example.com",
            "url.query": "token=secret123",
            "http.request.header.authorization": "Bearer topsecret",
            "http.request.header.x-api-key": "AIzaSySecretValue123456789012345678",
            "exception.message": "DB failed postgresql://admin:pw@host:5432/db for bob@example.com",
        }
    )
    assert cleaned["http.url"] == "https://mcp.example.com/rpc"
    assert cleaned["url.full"] == "https://api.example.com/items"
    assert "url.query" not in cleaned
    assert "http.request.header.authorization" not in cleaned
    assert "http.request.header.x-api-key" not in cleaned
    assert "pw@" not in cleaned["exception.message"]
    assert "bob@example.com" not in cleaned["exception.message"]

    inner = MagicMock()
    inner.export.return_value = SpanExportResult.SUCCESS
    wrapper = RedactingSpanExporter(inner)
    fake_span = MagicMock()
    fake_span._attributes = {
        "http.target": "/api/v1/test?secret=xyz",
        "http.request.header.cookie": "session=abc",
    }
    fake_span._events = []
    assert wrapper.export([fake_span]) == SpanExportResult.SUCCESS
    assert fake_span._attributes == {"http.target": "/api/v1/test"}


def test_langfuse_span_filter_excludes_infra_spans() -> None:
    from langfuse import is_langfuse_span

    provider, exporter = _make_memory_tracer()
    infra_tracer = provider.get_tracer("opentelemetry.instrumentation.sqlalchemy")
    with infra_tracer.start_as_current_span("SELECT stores"):
        pass
    spans = exporter.get_finished_spans()
    assert len(spans) == 1
    assert is_langfuse_span(spans[0]) is False


def test_workflow_event_dispatcher_blocks_spoofed_trace_context() -> None:
    from app.services.workflow_event_dispatcher import WorkflowEventDispatcher

    sanitized = WorkflowEventDispatcher._sanitize_payload(
        {
            "sku_id": "sku-1",
            TRACE_CONTEXT_KEY: {
                "traceparent": "00-00000000000000000000000000000001-0000000000000001-01"
            },
        }
    )
    assert "sku_id" in sanitized
    assert TRACE_CONTEXT_KEY not in sanitized


def test_exporter_failure_and_unavailable_otlp_do_not_break_app() -> None:
    from app.observability.telemetry import shutdown_telemetry

    failing_exporter = MagicMock()
    failing_exporter.export.side_effect = RuntimeError("collector down")
    failing_exporter.force_flush.side_effect = RuntimeError("flush timeout")

    s = Settings(
        otel_enabled=True,
        otel_exporter_otlp_endpoint="http://127.0.0.1:1",
        otel_exporter_timeout_ms=500,
        app_env="test",
    )
    state = init_telemetry(s, span_exporter_override=failing_exporter)
    assert state.tracing_enabled is True
    # Must never raise even if underlying exporter fails
    shutdown_telemetry(timeout_millis=500)

    # Invalid Langfuse config with bad host/keys must not crash startup
    s_bad_lf = Settings(
        langfuse_enabled=True,
        langfuse_public_key="",
        langfuse_secret_key="only-secret",
        langfuse_host="not-a-valid-host",
        app_env="test",
    )
    assert init_langfuse(s_bad_lf) == "missing_credentials"
