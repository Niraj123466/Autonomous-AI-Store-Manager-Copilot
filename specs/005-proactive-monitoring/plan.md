# Implementation Plan: Proactive Monitoring

**Branch**: `005-proactive-monitoring` | **Date**: 2026-12-17 | **Spec**: [spec.md](file:///Users/nirajvaijinathmore/Desktop/autonomous-store-manager/specs/005-proactive-monitoring/spec.md)  
**Input**: Feature specification from `/specs/005-proactive-monitoring/spec.md`

---

## Summary

Feature 005 implements **Proactive Monitoring** for the Autonomous AI Store Manager across the five selected monitoring activities only: **`MON-01`** (daily sales vs. target, supporting configurable `full_day` and `prorated_intraday` modes), **`MON-05`** (out-of-stock and below-reorder-level products), **`MON-07`** (overdue deliveries and incoming supply risks), **`MON-09`** (insufficient upcoming shift coverage), and **`MON-10`** (deterministic urgency & impact ranking of unresolved findings and overdue tasks). All evaluations run deterministically in Python against Feature 002 adapters (`POSAdapter`, `WMSAdapter`, `ERPAdapter`, `HRAdapter`, `TaskServiceDeskAdapter`), `SimulatedClock`, and configurable `PolicyRecord` thresholds (`ADR-036`). Monitoring runs, pause/resume states, and deduplicated findings persist in PostgreSQL (`0005_proactive_monitoring.py`) with automatic resolution when a subsequent successful evaluation confirms a cleared condition (never auto-resolving on failed/incomplete runs). Feature 005 exposes on-demand APIs, `SimulatedEvent` replay hooks, an authenticated internal scheduled-trigger endpoint for external CronJob/K8s CronJob invocation (without introducing Celery/Redis Beat), and read-only tools in Feature 004's `CopilotToolCatalog`—with zero Feature 006 autonomous execution mutations.

---

## Technical Context

**Language/Version**: Python 3.11+ (`mypy --strict`, `ruff` line-length 100)  
**Primary Dependencies**: FastAPI, SQLAlchemy 2.0, Alembic, Pydantic v2, `pydantic-settings`, `psycopg[binary]` (reusing existing backend stack; no new external worker/scheduler dependencies)  
**Storage**: PostgreSQL 16 (`monitoring_states`, `monitoring_runs`, `monitoring_findings`, plus existing `policy_records`, `audit_logs`, and Feature 001–004 tables)  
**Testing**: `pytest` offline unit and integration suites (`test_monitoring_evaluators.py`, `test_monitoring_prioritization.py`, `test_monitoring_lifecycle.py`, `test_monitoring_copilot_and_security.py`)  
**Target Platform**: Linux/macOS backend service (Docker + Kubernetes ready)  
**Project Type**: Backend web service (`backend/`)  
**Performance Goals**: Deterministic single-store evaluation completing in-process without LLM network calls; bounded read-only MCP enrichment if configured  
**Constraints**: Strictly read-only against operational systems (POS, ERP, WMS, HR, Task Desk); zero Feature 006 autonomous writes; zero excluded monitoring activities (`02, 03, 04, 06, 08`); no permanent background scheduler/Celery/Redis worker in Feature 005  
**Scale/Scope**: Multi-org, multi-store extensible; demo scope 1 org, 1 store, 2 warehouses, 20 SKUs, 7 employees, 14 days of sales

---

## Constitution Check

*GATE: Passed pre-research and re-verified post-Phase 1 design.*

| Principle | Compliance Verification |
|---|---|
| **I. Requirements Traceability & SRS** | Preserves exact 5 selected monitoring activities (`MON-01`, `MON-05`, `MON-07`, `MON-09`, `MON-10` ↔ SRS `MON-01`–`MON-05`) and excludes `02, 03, 04, 06, 08` and all Feature 006 execution activities (`AUT-11`–`AUT-30`). |
| **II. Modular, Extensible Architecture** | Evaluators consume Feature 002 `POSAdapter`, `WMSAdapter`, `ERPAdapter`, `HRAdapter`, `TaskServiceDeskAdapter` interfaces and optional read-only Feature 003 MCP tools via `MCPToolService` without coupling to raw tables; `MON-01` uses `Store.timezone` (`zoneinfo.ZoneInfo`) for all date/operating-hour/DST math. |
| **III. Controlled Agent Reasoning** | Feature 004 `CopilotGraph` accesses monitoring findings and `MON-10` rankings strictly through read-only `CopilotToolCatalog` tools; any follow-up action remains gated by `ActionProposal` + `HApprovalRequest`. |
| **IV. Deterministic Business Logic** | All sales shortfall, stock deficit, overdue/supply risk, shift coverage, severity, and `MON-10` ranking calculations are 100% deterministic Python backed by `PolicyRecord` (`ADR-036`). Missing/stale data marks runs `blocked`/`failed` without inventing values. |
| **V. Dynamic MCP Server & Tool Registration** | Any optional enrichment uses only `approved`, `is_active=True`, `validation_status='valid'`, `healthy` read-only MCP tools from Feature 003. |
| **VI. Security, RBAC, & Isolation** | Enforces Feature 001 `AuthenticatedContext`, `Administrator`/`Manager` RBAC, composite org/store ownership validation, dual-token `X-Monitoring-Schedule-Token` rotation (`hmac.compare_digest`) distinct from Admin JWTs, optional org/store allowlists, and `<untrusted_data>` wrapping in Copilot (`SEC-02`). |
| **VII. A/H & Human Approval** | Feature 005 performs zero operational writes; findings only surface recommended next steps, preserving A/H execution boundaries for Feature 004/006. |
| **VIII. Persistent Workflows, Audit, Failure Handling** | `monitoring_states`, `monitoring_runs`, and `monitoring_findings` persist in PostgreSQL; single-transaction `monitoring_states` `FOR UPDATE` serialization (without premature repository commits or holding locks over remote network I/O) + partial unique index + `idempotency_key` + `(evaluated_at_sim_time, started_at)` freshness guard prevent duplicates, concurrent races, and stale-replay overwrites/auto-resolutions; invalid policies block only the affected activity. |
| **IX. Source-System Execution Verification** | Not applicable to writes (Feature 005 is read-only), while auto-resolution requires verified successful re-evaluation of the source adapter state before transitioning to `resolved`. |
| **X. Automated Testing & Code Quality** | `pytest` unit + integration tests cover all 5 activities, deduplication, auto-resolution, pause/resume, scheduled auth, copilot integration, and tenant isolation; `mypy --strict` and `ruff`. |
| **XI. API Contracts & DB Integrity** | Versioned `/api/v1/stores/{store_id}/monitoring/*` and `/api/v1/monitoring/scheduled-runs` Pydantic v2 contracts; Alembic `0005_proactive_monitoring.py` with composite tenant FKs and check constraints. |
| **XII. Documentation & Interview-Readiness** | Produces `research.md`, `data-model.md`, `contracts/monitoring-api.md`, and `quickstart.md` with clear module boundaries. |

---

## Project Structure

### Documentation (this feature)

```text
specs/005-proactive-monitoring/
├── spec.md
├── checklists/requirements.md
├── plan.md
├── research.md
├── data-model.md
├── quickstart.md
└── contracts/
    └── monitoring-api.md
```

### Source Code (`backend/`)

```text
backend/
├── alembic/versions/
│   └── 0005_proactive_monitoring.py                  # Additive migration: monitoring_states, monitoring_runs,
│                                                     # monitoring_findings + partial unique active dedup index
├── src/app/
│   ├── core/
│   │   └── config.py                                 # Add monitoring_schedule_token, monitoring_schedule_previous_token,
│   │                                                 # monitoring_schedule_allowed_org_ids, monitoring_schedule_allowed_store_ids
│   ├── models/
│   │   ├── __init__.py                               # Export MonitoringState, MonitoringRun, MonitoringFinding
│   │   └── monitoring.py                             # SQLAlchemy 2.0 ORM models for monitoring tables
│   ├── repositories/
│   │   └── monitoring_repository.py                  # Scoped CRUD, idempotent run lookup, active dedup upsert
│   ├── schemas/
│   │   └── monitoring.py                             # Pydantic v2 request/response, policy, and MON-10 schemas
│   ├── services/
│   │   ├── monitoring_policy_service.py              # PolicyRecord resolution + documented demo defaults
│   │   ├── monitoring_evaluators.py                  # Pure deterministic evaluators for MON-01, MON-05, MON-07, MON-09
│   │   ├── monitoring_prioritization.py              # MON-10 deterministic urgency/impact ranking engine
│   │   ├── monitoring_service.py                     # Orchestrates runs, pause/resume, auto-resolution, lifecycle, audit
│   │   ├── event_replay_service.py                   # Hook SimulatedEvent replay -> monitoring evaluation (respects pause)
│   │   └── copilot_tool_catalog.py                   # Register 3 read-only monitoring tools with <untrusted_data> wrapping
│   └── api/
│       ├── router.py                                 # Register monitoring_router
│       └── v1/
│           └── monitoring.py                         # /api/v1/stores/{store_id}/monitoring/* & /api/v1/monitoring/scheduled-runs
└── tests/
    ├── unit/
    │   ├── test_monitoring_evaluators.py
    │   └── test_monitoring_prioritization.py
    └── integration/
        ├── test_monitoring_lifecycle.py
        └── test_monitoring_copilot_and_security.py
```

---

## Complexity Tracking

No Constitution violations or exceptions required.
