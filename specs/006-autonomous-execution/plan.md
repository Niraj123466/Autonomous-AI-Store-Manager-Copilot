# Implementation Plan: Autonomous Execution (Feature 006)

**Branch**: `006-autonomous-execution` | **Date**: 2026-12-17 | **Spec**: [spec.md](file:///Users/nirajvaijinathmore/Desktop/autonomous-store-manager/specs/006-autonomous-execution/spec.md)  
**Input**: Feature specification from `/specs/006-autonomous-execution/spec.md`

---

## Summary

Feature 006 implements **Autonomous Execution** for the five selected supermarket operational activities—**`AUT-11` [A]** (backroom-to-shelf replenishment), **`AUT-12` [H]** (purchase requisition), **`AUT-13` [H]** (inter-warehouse transfer request), **`AUT-22` [A]** (customer complaint service ticket), and **`AUT-30` [A]** (overdue task reminder and SLA escalation)—while keeping excluded activities (`AUT-14`–`AUT-21`, `AUT-23`–`AUT-29`) strictly out of scope.

Per confirmed `ADR-031`, background execution uses a **PostgreSQL-backed persistent job queue (`autonomous_execution_jobs`)** with a dedicated Python worker (`SELECT ... FOR UPDATE SKIP LOCKED`, lease acquisition/renewal/expiration, stage-specific crash recovery, bounded transient retries, and explicit `reconciliation_required` for ambiguous outcomes), paired with an authenticated `/api/v1/executions/scheduled-runs` trigger for Kubernetes `CronJob` periodic scans (Redis is not required). All business calculations run deterministically in Python against `PolicyRecord` (`ADR-036`) and Feature 002 adapters (`POSAdapter`, `WMSAdapter`, `ERPAdapter`, `HRAdapter`, `TaskServiceDeskAdapter` extended for `SimulatedNotification` supporting both `employee` and `manager` recipients), consuming Feature 005 `MonitoringFinding` inputs without duplicating monitoring logic, and reusing Feature 004 `HApprovalService` + `HApprovalRequest` for `AUT-12`/`AUT-13` without fabricating `ActionProposal` records.

---

## Technical Context

**Language/Version**: Python 3.11+ (`mypy --strict`, `ruff` line-length 100)  
**Primary Dependencies**: FastAPI, SQLAlchemy 2.0, Alembic, Pydantic v2, `pydantic-settings`, `psycopg[binary]` (zero new broker/Redis/Celery dependencies)  
**Storage**: PostgreSQL 16 (`autonomous_execution_states`, `autonomous_execution_jobs`, `simulated_notifications`, plus reused `policy_records`, `h_approval_requests`, `monitoring_findings`, `audit_logs`, and Feature 002 tables)  
**Testing**: `pytest` unit + integration suites (`test_autonomous_rules.py`, `test_autonomous_execution_lifecycle.py`, `test_autonomous_worker_recovery_and_security.py`)  
**Target Platform**: Linux/macOS backend API + stateless worker CLI (`python -m app.cli run-execution-worker`), Docker + Kubernetes ready  
**Constraints**: Exact 5 activities (`AUT-11`, `AUT-12`, `AUT-13`, `AUT-22`, `AUT-30`) with original A/H classifications; `AUT-13`-before-`AUT-12` precedence; `AUT-11` two-phase `awaiting_task_completion` semantics; distinct `AutonomousExecutionState` pause/resume; zero blind retries on ambiguous outcomes; Feature 002 adapters as primary execution path  
**Scale/Scope**: Multi-org, multi-store extensible; demo scope 1 org, 1 store, 2 warehouses, 20 SKUs, 7 employees, 14 days of sales

---

## Constitution Check

*GATE: Passed pre-research and re-verified post-Phase 1 design.*

| Principle | Compliance Verification |
|---|---|
| **I. Requirements Traceability & SRS** | Implements only `AUT-11` [A], `AUT-12` [H], `AUT-13` [H], `AUT-22` [A], `AUT-30` [A]; rejects excluded `AUT-14`–`AUT-21` and `AUT-23`–`AUT-29` (`422`). |
| **II. Modular, Extensible Architecture** | Consumes Feature 002 adapter Protocols (`interfaces.py`) as the primary execution path, extending `TaskServiceDeskAdapter` cleanly for `SimulatedNotification` without bypassing system-of-record boundaries. |
| **III. Controlled Agent Reasoning** | Background execution is deterministic and data/event/schedule-driven; no LLM arithmetic or unvalidated LLM tool calls authorize mutations. |
| **IV. Deterministic Business Logic** | `AutonomousRuleEngine` computes all replenishment, transfer, purchase, complaint priority/SLA, and overdue task SLA rules from `PolicyRecord` (`ADR-036`) with strict validation (invalid policy blocks only the affected activity; never silently falls back). |
| **V. Dynamic MCP Server & Tool Registration** | No parallel MCP write path created for the 5 activities; existing Feature 003/004 governance remains intact. |
| **VI. Security, RBAC, & Isolation** | Enforces `AuthenticatedContext`, `Administrator`/`Manager` RBAC, composite `(organization_id, store_id)` / `(store_id, id)` FKs across all new tables and references, dual-token `X-Execution-Schedule-Token` (`hmac.compare_digest`), and untrusted-data isolation. |
| **VII. A/H & Human Approval** | `AUT-11`, `AUT-22`, `AUT-30` execute automatically within policy; `AUT-12` and `AUT-13` create `pending` domain records + `HApprovalRequest` via `HApprovalService` (`requested_by_user_id=None`, `source_channel="autonomous_execution"`, zero `ActionProposal` fabrication) and never commit before formal approval (`decided_by_user_id` recorded independently). |
| **VIII. Persistent Workflows, Audit, Failure Handling** | PostgreSQL-backed `AutonomousExecutionJob` with `SKIP LOCKED`, lease expiration, stage-specific recovery (`evaluating` retryable, `executing` -> `reconciliation_required`, `verifying` re-verifiable), `UNIQUE (organization_id, store_id, idempotency_key)`, and append-only `AuditLog`. |
| **IX. Source-System Execution Verification** | Every `completed` job (including manual `/reconcile` `confirm_completed`) records `verification_evidence_json` from read-back checks (`StockMovement` + `InventoryBalance`, `PurchaseOrder`, `ServiceTicket`, `OperationalTask` + `SimulatedNotification`). |
| **X. Automated Testing & Code Quality** | `pytest` unit + integration suites cover all 5 activities, `AUT-13`/`AUT-12` precedence & fallback, `AUT-11` `desk.task_completed`, `SimulatedNotification` employee/manager recipients & dedup, pause/resume, H-approval/rejection, lease recovery, and tenant isolation; `mypy --strict` + `ruff`. |
| **XI. API Contracts & DB Integrity** | Versioned `/api/v1/stores/{store_id}/executions/*` and `/api/v1/executions/scheduled-runs` Pydantic v2 contracts; Alembic `0006_autonomous_execution.py` with composite tenant FKs, supporting unique constraints, and check constraints. |
| **XII. Documentation & Interview-Readiness** | Produces `research.md`, `data-model.md`, `contracts/autonomous-execution-api.md`, `quickstart.md`, and updates `ADR-031` in `ARCHITECTURE_DECISION_REGISTER.md`. |

---

## Project Structure

### Documentation (this feature)

```text
specs/006-autonomous-execution/
├── spec.md
├── checklists/requirements.md
├── plan.md
├── research.md
├── data-model.md
├── quickstart.md
└── contracts/
    └── autonomous-execution-api.md
```

### Planned Source Code (`backend/`)

```text
backend/
├── alembic/versions/
│   └── 0006_autonomous_execution.py                  # Additive constraints + autonomous_execution_states, autonomous_execution_jobs, simulated_notifications
├── src/app/
│   ├── core/config.py                                # Add execution_schedule_token, execution_schedule_previous_token, allowlists, worker defaults
│   ├── adapters/
│   │   ├── interfaces.py                             # Extend TaskServiceDeskAdapter with send_notification, list_notifications
│   │   └── simulated/task_desk_adapter.py            # Implement SimulatedNotification persistence (employee & manager recipients) + idempotency
│   ├── models/
│   │   ├── __init__.py                               # Export AutonomousExecutionState, AutonomousExecutionJob, SimulatedNotification
│   │   ├── autonomous_execution.py                   # SQLAlchemy 2.0 ORM models with composite tenant FKs
│   │   └── task_desk.py                              # Add SimulatedNotification ORM model with single-recipient CHECK
│   ├── repositories/
│   │   └── autonomous_execution_repository.py        # Scoped CRUD, FOR UPDATE SKIP LOCKED claim, lease renewal/expiry recovery, shortage-scope guard
│   ├── schemas/
│   │   └── autonomous_execution.py                   # Pydantic v2 request/response, reconciliation, & validated policy schemas
│   ├── services/
│   │   ├── autonomous_policy_service.py              # PolicyRecord resolution (Store > Org > Default) + per-activity invalid-policy isolation
│   │   ├── autonomous_rule_engine.py                 # Pure deterministic rules for AUT-11, 12, 13, 22, 30 & AUT-13-before-12 precedence
│   │   ├── autonomous_execution_service.py           # Scan/enqueue, lifecycle orchestration, HApprovalService integration, verification, reconciliation
│   │   ├── autonomous_worker_service.py              # Lease-based worker loop, stage-specific recovery, bounded retries, pause/resume enforcement
│   │   ├── h_approval_service.py                     # Minimal hook: on approval of background HApprovalRequest, transition AutonomousExecutionJob awaiting_h_approval -> queued (unleased); sync rejection/expiry/outcome
│   │   └── event_replay_service.py                   # Hook desk.task_completed & desk.customer_complaint -> transactional job wakeup/enqueue
│   ├── cli.py                                        # Add `run-execution-worker` command
│   └── api/
│       ├── router.py                                 # Register executions_router
│       └── v1/executions.py                          # /api/v1/stores/{store_id}/executions/* & /api/v1/executions/scheduled-runs
└── tests/
    ├── unit/test_autonomous_rules.py
    └── integration/
        ├── test_autonomous_execution_lifecycle.py
        └── test_autonomous_worker_recovery_and_security.py
```

---

## Complexity Tracking

No Constitution violations or exceptions required.
