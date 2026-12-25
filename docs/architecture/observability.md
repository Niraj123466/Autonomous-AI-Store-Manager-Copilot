# Observability Architecture (OpenTelemetry + Langfuse + Structured Logging)

This document describes the application-wide observability architecture for the Autonomous AI Store Manager backend.

## 1. Architecture Overview

| Responsibility | Technology | Purpose |
|---|---|---|
| Distributed tracing | OpenTelemetry (`1.46.x`) | End-to-end vendor-neutral request, DB, HTTP/MCP, and worker tracing |
| AI / LangGraph observability | Langfuse (`4.18.0`, optional) | Nested observations for Copilot graph, intent classification, LLM calls, and tools |
| Application logging | Structured Python JSON logging | Diagnosable single-line JSON logs with `trace_id`, `span_id`, and `request_id` |
| Operational metrics | OpenTelemetry Metrics | Low-cardinality API, AI, worker, and DB pool metrics |
| Business & security audit | PostgreSQL `audit_logs` | Authoritative append-only audit trail (never replaced by telemetry) |

```mermaid
flowchart LR
    Client["Frontend / Client"] -->|"HTTP + traceparent"| FastAPI["FastAPI + ObservabilityMiddleware"]
    FastAPI --> Graph["CopilotGraph (LangGraph)"]
    Graph --> LLM["LLMProvider (Gemini / Mock)"]
    Graph --> Tools["Tool Catalog / Executor"]
    Tools --> MCP["Streamable HTTP MCP Transport"]
    FastAPI --> DB["PostgreSQL (SQLAlchemy)"]
    FastAPI --> Audit["PostgreSQL audit_logs"]
    FastAPI -->|"enqueue payload_json._trace_context"| Queue["autonomous_execution_jobs"]
    Queue -->|"SKIP LOCKED claim + extract trace context"| Worker["Background Worker"]
    FastAPI -.->|"Optional OTLP/HTTP"| OTel["OTLP Collector"]
    Worker -.->|"Optional OTLP/HTTP"| OTel
    Graph -.->|"Optional, masked"| Langfuse["Langfuse Cloud / Self-Hosted"]
```

## 2. Example Request Trace

```text
GET/POST /api/v1/copilot/conversations/{id}/messages   [FastAPIInstrumentor]
  ├─ SELECT conversations ...                          [SQLAlchemyInstrumentor, no bind params]
  ├─ copilot.request                                   [Langfuse agent / OTel span]
  │   ├─ copilot.intent_classification                 [guardrail]
  │   │   └─ llm.gemini.generate_structured            [generation, model + token usage]
  │   ├─ llm.gemini.generate_with_tools                [generation, model + token usage]
  │   ├─ copilot.tool_execution                        [tool]
  │   │   └─ mcp.connector_call                        [destination host, status, attempt]
  │   └─ llm.gemini.generate_with_tools                [generation]
  └─ INSERT audit_logs (details_json.trace_id)         [authoritative business audit]
```

Background jobs enqueued via `AutonomousExecutionService` store W3C `traceparent` / `tracestate` in `payload_json._trace_context` (no schema migration required). `AutonomousWorkerService` extracts it on claim so `worker.job.execute` shares the originating `trace_id`.

## 3. Configuration Reference

Configure in `backend/.env` (see `backend/.env.example`):

- `LOG_LEVEL=INFO` / `LOG_FORMAT=json`
- `OTEL_ENABLED=true`
- `OTEL_SERVICE_NAME=autonomous-store-manager-backend`
- `OTEL_EXPORTER_OTLP_ENDPOINT=` (empty = local-only tracing, no external network calls)
- `OTEL_EXPORTER_OTLP_HEADERS=` (optional `k1=v1,k2=v2`)
- `OTEL_TRACE_SAMPLE_RATE=1.0` (100% for dev/demo; lower for high-volume production)
- `OTEL_METRICS_ENABLED=true`
- `LANGFUSE_ENABLED=false`
- `LANGFUSE_PUBLIC_KEY=` / `LANGFUSE_SECRET_KEY=` / `LANGFUSE_HOST=https://cloud.langfuse.com`
- `OBSERVABILITY_CAPTURE_AI_CONTENT=false` (exports structural summaries by default)

## 4. Security & Privacy Protections

- **Redaction before export**: `app/observability/redaction.py` redacts passwords, JWTs, bearer tokens, API keys, Langfuse keys, DSNs, cookies, auth headers, and emails before logs or spans leave the process.
- **No SQL bind parameters**: SQLAlchemy instrumentation runs with `enable_commenter=False` and does not record bind values.
- **AI content minimization**: With `OBSERVABILITY_CAPTURE_AI_CONTENT=false` (default), prompts/responses/tool payloads are exported as structural summaries (`type`, `char_count`/`keys`, `sha256_prefix`).
- **Low-cardinality metrics**: No request IDs, user IDs, conversation IDs, or job IDs are used as metric labels.
- **Graceful degradation**: Missing credentials, disabled exporters, or collector outages never fail FastAPI startup, Copilot execution, or worker polling.

## 5. Operational Playbooks

- **Trace an API request**: Copy `X-Request-ID` from the response header and search JSON logs for `request_id` to retrieve `trace_id`, then inspect that trace in your OTLP backend.
- **Inspect a LangGraph execution**: Filter Langfuse or OTel traces by name `copilot.request`; inspect child spans `copilot.intent_classification`, `copilot.tool_execution`, and `llm.*`.
- **Follow a background job**: Search logs for `job_id` or follow the originating `trace_id` into `worker.job.execute` (includes `queue_wait_ms`, `attempt_count`, and `outcome`).
- **Debug a failed MCP call**: Inspect `mcp.connector_call` span attributes (`destination_host`, `mcp_method`, `http_status`, `attempt`, `outcome`) without leaking auth headers.
- **Disable external telemetry**: Set `OTEL_ENABLED=false` and `LANGFUSE_ENABLED=false`.
- **Troubleshoot exporter failures**: Check startup JSON logs with `event="observability.otel.status"` and `event="observability.langfuse.status"` (`disabled`, `local_only`, `missing_credentials`, `enabled`, `init_failed`).
- **Verify live Langfuse export**: Requires valid `LANGFUSE_PUBLIC_KEY` and `LANGFUSE_SECRET_KEY` configured against a reachable Langfuse host. Automated unit tests use an in-memory exporter.

## 6. Implemented vs Future Improvements

- **Implemented**: Structured JSON logging, redaction/masking, OTel FastAPI/SQLAlchemy/HTTPX instrumentation, low-cardinality metrics, Langfuse v4 shared-`TracerProvider` integration for Copilot/Gemini/Mock/MCP, PostgreSQL queue W3C trace propagation (no migration), audit `trace_id` correlation.
- **Future**: Dedicated OTel Collector / Tempo / Prometheus deployment manifests, automatic trace context propagation for `WorkflowExecution` DAG steps created inside all trigger endpoints, and live Langfuse prompt/eval dataset wiring.
