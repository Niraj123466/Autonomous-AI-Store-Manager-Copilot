# Implementation Plan: Simulated Supermarket Operational Systems

**Branch**: `002-simulated-systems` | **Date**: 2026-12-16 | **Spec**: [spec.md](file:///Users/nirajvaijinathmore/Desktop/autonomous-store-manager/specs/002-simulated-systems/spec.md)

**Input**: Feature specification from `/specs/002-simulated-systems/spec.md`

## Summary

Implement five persistent, PostgreSQL-backed simulated supermarket operational systems (**POS**, **ERP**, **WMS**, **HR**, **Task & Service Desk**) behind modular adapter interfaces (`INT-01`), along with a **per-store Simulated Clock** and **chronological, idempotent Timestamped Event Replay** (`PLAT-05`), deterministic operational demo seeding (`PLAT-04`), strict store/manager isolation (`SEC-04`), Admin/Manager RBAC (`SEC-03`), and append-only audit logging (`SEC-05`). All Feature 001 entities (`organizations`, `stores`, `warehouses`, `skus`, `employees`, `sales_records`, `policy_records`, `users`, `audit_logs`) are reused without duplication.

## Technical Context

**Language/Version**: Python 3.11+ (`pyproject.toml` `requires-python = ">=3.11"`)

**Primary Dependencies**: FastAPI (`>=0.115.0`), SQLAlchemy 2.0 (`>=2.0.30`), Alembic (`>=1.13.0`), Pydantic v2 (`>=2.7.0`), psycopg3 (`>=3.2.0`)

**Storage**: PostgreSQL 15+ (single source of truth; restricted `app_runtime` runtime role + separate migration role)

**Testing**: Pytest (`>=8.3.0`), `httpx`, `ruff`, `mypy --strict`

**Target Platform**: Linux / macOS container & local server runtime

**Project Type**: Backend web service (`backend/`)

**Performance Goals**: Deterministic local/CI execution; single-event replay and operational queries complete in `< 200ms` under demo scale

**Constraints**: No external POS/ERP/WMS/HR APIs; no hardcoded wall-clock time (`datetime.now`) in simulated business logic; all state changes atomic; `app_runtime` DB grants on all new tables; strict `mypy` and `ruff` compliance

**Scale/Scope**: Demo baseline of 1 store, 2 warehouses, 20 SKUs, 7 employees, 14 days of sales history, extended with multi-store test coverage

## Constitution Check

*GATE: Must pass before Phase 0 research. Re-check after Phase 1 design.*

| Principle | Compliance Status | How Verified / Addressed |
|---|---|---|
| **I. Requirements Traceability & SRS Compliance** | PASS | Maps `PLAT-04`, `PLAT-05`, `INT-01`, `SEC-03`, `SEC-04`, `SEC-05`; excludes `MON-*`, `AUT-*`, and excluded activities (`02–04, 06, 08`, `14–21, 23–29`). |
| **II. Modular, Extensible, Plug-and-Play** | PASS | Five `Protocol` adapter interfaces in `app/adapters/interfaces.py` with PostgreSQL-backed `Simulated*Adapter` implementations in `app/adapters/simulated/`. |
| **III. Controlled Agent Reasoning (LangGraph)** | N/A (deferred) | No LLM/LangGraph orchestration in Feature 002; simulated systems provide deterministic data/actions for future features. |
| **IV. Deterministic Business Logic** | PASS | Sales target comparisons, stock availability, shift coverage shortfalls, and event ordering are computed deterministically in Python/SQL. |
| **V. Dynamic MCP Server & Tool Registration** | N/A (deferred) | Deferred to `003-mcp-tool-registry`; adapter contracts are structured for future MCP wrapping. |
| **VI. Security, RBAC, and Data Isolation** | PASS | Server-side `AuthenticatedContext` (`get_current_context`, `require_admin`, `require_store_scope`); Managers restricted to own `store_id`; Clock advance/reset & Event Replay restricted to `Administrator`. |
| **VII. Original A/H Classifications & Approval** | N/A (deferred) | No autonomous execution workflows in Feature 002; ERP requisitions/transfers expose validated state transitions for future `006-autonomous-execution`. |
| **VIII. Persistent Workflows, Audit, Idempotency** | PASS | All simulated state, clock, and events persisted in PostgreSQL; event replay enforces `UNIQUE (store_id, event_key)` idempotency and per-event `SAVEPOINT` isolation; append-only `audit_logs` recorded. |
| **IX. Source-System Execution Verification** | PASS | Adapters return verified post-commit state and raise structured domain errors on validation/invariant failures. |
| **X. Automated Testing & Code Quality** | PASS | Unit tests for deterministic calculations/transitions + integration tests for all 5 systems, clock, replay, idempotency, out-of-order, isolation, and RBAC. |
| **XI. API Contracts & Database Integrity** | PASS | Strict Pydantic v2 schemas (`StrictRequestModel`), composite same-store FKs (`(store_id, sku_id)`, `(store_id, warehouse_id)`, `(store_id, employee_id)`), `CHECK` constraints, and Alembic migration `0002_simulated_systems`. |
| **XII. Documentation & Maintainability** | PASS | `data-model.md`, `contracts/api-contracts.md`, `quickstart.md`, and `research.md` maintained alongside code. |

## Project Structure

### Documentation (this feature)

```text
specs/002-simulated-systems/
├── spec.md
├── checklists/
│   └── requirements.md
├── research.md
├── plan.md
├── data-model.md
├── quickstart.md
└── contracts/
    └── api-contracts.md
```

### Source Code (repository root)

```text
backend/
├── alembic/versions/
│   ├── 0001_platform_foundation.py          # Existing (untouched)
│   └── 0002_simulated_systems.py            # New tables, composite FKs, constraints, app_runtime grants
├── src/app/
│   ├── adapters/
│   │   ├── __init__.py
│   │   ├── interfaces.py                    # POSAdapter, ERPAdapter, WMSAdapter, HRAdapter, TaskServiceDeskAdapter
│   │   └── simulated/
│   │       ├── __init__.py
│   │       ├── pos_adapter.py
│   │       ├── erp_adapter.py
│   │       ├── wms_adapter.py
│   │       ├── hr_adapter.py
│   │       └── task_desk_adapter.py
│   ├── api/
│   │   ├── router.py                        # Register simulated system routers under /api/v1/sim
│   │   └── v1/
│   │       └── simulated/
│   │           ├── __init__.py
│   │           ├── pos.py
│   │           ├── erp.py
│   │           ├── wms.py
│   │           ├── hr.py
│   │           ├── task_desk.py
│   │           └── simulation.py            # Clock & Event Replay endpoints
│   ├── models/
│   │   ├── __init__.py                      # Export new models alongside Feature 001 models
│   │   ├── pos.py                           # POSTransaction, POSTransactionItem, SalesTarget
│   │   ├── erp.py                           # Supplier, PurchaseRequisition, PurchaseOrder
│   │   ├── wms.py                           # InventoryBalance, StockMovement
│   │   ├── hr.py                            # EmployeeShift, EmployeeAvailability, ShiftCoverageRequirement
│   │   ├── task_desk.py                     # OperationalTask, CustomerComplaint, ServiceTicket
│   │   └── simulation.py                    # SimulatedClock, SimulatedEvent
│   ├── schemas/
│   │   └── simulated/
│   │       ├── __init__.py
│   │       ├── pos.py
│   │       ├── erp.py
│   │       ├── wms.py
│   │       ├── hr.py
│   │       ├── task_desk.py
│   │       └── simulation.py
│   └── services/
│       ├── seed_service.py                  # Extended idempotently for Feature 002 demo data
│       ├── simulated_clock_service.py       # Per-store clock read/advance/reset
│       └── event_replay_service.py          # Chronological, idempotent, savepoint-isolated replay
└── tests/
    ├── unit/
    │   └── test_simulated_rules.py          # Deterministic calculations, state transitions, invariants
    └── integration/
        ├── test_sim_pos.py
        ├── test_sim_erp_wms.py
        ├── test_sim_hr_task_desk.py
        ├── test_sim_clock_replay.py
        └── test_sim_isolation_rbac.py
```

**Structure Decision**: Extends the existing `backend/` FastAPI layout established in `001-platform-foundation`, adding `app/adapters/` for modular system boundaries (`INT-01`) and `app/api/v1/simulated/` for thin HTTP endpoints.

## Complexity Tracking

No Constitution violations. All design choices follow established Feature 001 patterns.
