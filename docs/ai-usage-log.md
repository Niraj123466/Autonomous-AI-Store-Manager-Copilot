# AI Usage & Engineering Review Log

## Feature `001-platform-foundation` — Platform Foundation and Multi-Manager Access

- **Date**: 2026-12-16
- **Spec Kit Workflow Executed**:
  1. `/speckit-constitution` — Ratified `.specify/memory/constitution.md` v1.0.0 from `MASTER_SRS.md` and `ARCHITECTURE_DECISION_REGISTER.md`.
  2. `/speckit-specify` — Authored `specs/001-platform-foundation/spec.md` and quality checklist.
  3. `/speckit-clarify` — Resolved 5 design questions (`ADR-035` auth/session lifecycle, env-driven Admin bootstrap, shared-store vs. manager-private isolation, immediate global deactivation revocation, append-only audit visibility).
  4. `/speckit-plan` & Remediation — Authored `plan.md`, `research.md`, `data-model.md`, `contracts/api-contracts.md`, `quickstart.md`, and applied `H1`, `M1`, `M2`, `M3`, `L1`, `L2` fixes.
  5. `/speckit-tasks` & `/speckit-analyze` — Generated 44 dependency-ordered tasks (`T001`–`T044`) with 0 open analysis issues.
  6. `/speckit-implement` — Implemented Phases 1–7 (`T001`–`T044`).

- **Key Review & Verification Findings**:
  - Added `backend/src/app/py.typed` (PEP 561) so `mypy --strict` type-checks the editable `app` package.
  - Updated FastAPI `Depends`/`Query` parameters in `deps.py`, `admin_users.py`, and `audit_logs.py` to `Annotated[...]` to satisfy `ruff` `B008`.
  - Validated `ruff check src tests`, `mypy src/app`, `alembic downgrade base` + `alembic upgrade head` against live PostgreSQL, and full `pytest -v` suite (`21 passed` in `1.58s`, covering all unit and live PostgreSQL integration tests).
  - Updated `backend/tests/conftest.py` to use SQLAlchemy 2.0 `join_transaction_mode="create_savepoint"` so service-level `db.commit()` calls stay isolated inside per-test savepoints.
  - Measured local PostgreSQL session-validation latency (`UserSession` + `User` indexed join, 100 samples): `p95 = 0.61ms` (target `< 20ms` p95).

## Feature `004-conversational-copilot` — Conversational Copilot

- **Date**: 2026-12-17
- **Spec Kit Workflow Executed**:
  1. `/speckit-specify` & Pre-Clarify Refinement — Authored `specs/004-conversational-copilot/spec.md`, aligned `COP-01`–`COP-04` and `SEC-01`–`SEC-02`, and preserved 5+5 activity scope.
  2. `/speckit-clarify` — Resolved 5 design questions (`ADR-042`–`ADR-044`: owner-only proposal confirmation with Admin view/reject, `15m` proposal TTL, ephemeral single-turn LangGraph state vs. PostgreSQL domain persistence, `30d` conversation retention independent of `AuditLog`, and `store_policy_permitted` vs. `admin_only` audit visibility).
  3. `/speckit-plan` & Architecture Validation — Authored `plan.md`, `research.md`, `data-model.md`, `contracts/copilot-api.md`, `quickstart.md`, and resolved `NOT_READY_FOR_TASKS` findings by adding reusable `HApprovalRequest` (`HApprovalService`) and WMS `TransferRequest` (`ADR-045`).
  4. `/speckit-tasks` & `/speckit-analyze` — Generated and refined 35 dependency-ordered tasks (`T001`–`T035`) with 0 critical/high analysis issues.
  5. `/speckit-implement` (Phases 1–8, `T001`–`T035`) — Implemented additive migration `0004_conversational_copilot.py`, repositories, `LLMProvider` (`GeminiLLMProvider` + `MockLLMProvider`), `WMSAdapter` transfer-request ops, `MCPTransport.call_tool`, `CopilotGraph` (`StateGraph`), `CopilotToolExecutor`, `HApprovalService`, `/api/v1/copilot/*` routes, security hardening, and documentation.

- **Key Review & Verification Findings**:
  - Caught and fixed `MON-02`–`MON-04` false-positive regex block in `copilot_guardrails.py` during Phase 3 security review.
  - Moved `CopilotGraph.run_turn(...)` before `user_msg` persistence in `CopilotService.submit_message` and added `IntegrityError` recovery on `uq_conv_messages_conv_idem` so LLM timeouts leave 0 orphaned user messages.
  - Verified `0004_conversational_copilot` upgrade, downgrade to `0003_mcp_tool_registry`, and re-upgrade on disposable PostgreSQL DBs without altering `store_manager` baseline data.
  - Fixed `SKU.unit_price` reference in `CopilotToolExecutor` for `AUT-12` post-approval PO creation.
  - Wrapped prior `user` history turns in `<untrusted_data source="history_user">` and scanned retrieved tool outputs for injection telemetry (`T032`).
  - Verified with `pytest` (Feature 004 + MCP transport tests and Feature 001–003 clean-DB regression suite), `ruff`, and `mypy --strict`. Note: `GeminiLLMProvider` was verified using mocked `google.genai` clients (`_FakeClient` / `MockLLMProvider`), not live Gemini API calls.


---

## Feature 006 — Autonomous Execution (2026-12-17)

- **Spec Kit Workflow Executed**:
  1. `/speckit-specify` — Authored and refined `specs/006-autonomous-execution/spec.md` covering `AUT-11` [A], `AUT-12` [H], `AUT-13` [H], `AUT-22` [A], and `AUT-30` [A].
  2. `/speckit-plan` — Authored and refined `plan.md`, `research.md`, `data-model.md`, `contracts/autonomous-execution-api.md`, `quickstart.md`, and confirmed `ADR-031` in `ARCHITECTURE_DECISION_REGISTER.md` (PostgreSQL-backed queue + dedicated Python worker + CronJob scheduled trigger).
  3. `/speckit-tasks` — Generated 33 dependency-ordered tasks (`T001`–`T033`) with composite tenant FK checks, `reconciliation_required` shortage mutual exclusion, race-safe pause fence, `HApprovalService` queued-handoff lifecycle, and verification safeguards.
  4. `/speckit-implement` (`T001`–`T033`) — Implemented `0006_autonomous_execution.py`, `AutonomousExecutionState`/`AutonomousExecutionJob`/`SimulatedNotification` models, `AutonomousExecutionRepository`, `AutonomousPolicyService`, `AutonomousRuleEngine`, `AutonomousExecutionService`, `AutonomousWorkerService`, `HApprovalService` job sync, `event_replay_service` `desk.task_completed`/`desk.customer_complaint` hooks, `/api/v1/stores/{store_id}/executions/*` & `/api/v1/executions/scheduled-runs`, and unit/integration tests.
- **Verification**:
  - Verified `0006_autonomous_execution` upgrade, downgrade to `0005_proactive_monitoring`, and re-upgrade on disposable PostgreSQL DBs.
  - Verified `ruff check src tests`, `mypy src`, and full `pytest` regression suite (Features 001–006).

- **2026-12-17 — Feature 007 (`007-supervisor-dashboard`)**:
  - Completed `/speckit-specify`, `/speckit-clarify`, `/speckit-plan`, `/speckit-tasks`, and `/speckit-implement`.
  - Added additive `GET /api/v1/stores` endpoint (`backend/src/app/api/v1/stores.py`, `store_service.py`, `store_repository.py`, `schemas/store.py`) with server-side organization and Manager store isolation (`backend/tests/integration/test_stores_list.py` passed).
  - Built React 19 + TypeScript + Vite supervisor dashboard in `frontend/` covering all 10 views (`OverviewPage`, `CopilotPage`, `ApprovalsPage`, `TasksExecutionPage`, `MonitoringPage`, `AuditLogsPage`, `McpGovernancePage`, `UserManagementPage`, `DocumentsPage` Coming Soon placeholder, and `LoginPage`).
  - Verified `npm --prefix frontend test` (6/6 test files, 11/11 tests passed), `npm --prefix frontend run build` (`tsc -b && vite build` succeeded), and zero `dangerouslySetInnerHTML` usage.
