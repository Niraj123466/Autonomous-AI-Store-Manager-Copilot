# Final System Audit — Autonomous AI Store Manager

**Audit Date**: 2026-12-18  
**Phase**: Phase 1 — Repository & Implementation Audit (Pre-Testing Baseline)  
**Branch**: `main` (`35324fc`)

---

## 1. Git Working-Tree Status

- **Current branch**: `main`
- **HEAD commit**: `35324fc` (`feat(007): implement supervisor dashboard, additive GET /api/v1/stores, and revised scope docs`)
- **Recent commits**:
  - `35324fc` — `feat(007): implement supervisor dashboard, additive GET /api/v1/stores, and revised scope docs`
  - `9528dde` — `feat(006): implement Autonomous Execution engine (AUT-11, AUT-12, AUT-13, AUT-22, AUT-30)`
  - `e8531be` — `feat(monitoring): implement proactive monitoring`
  - `419f4bf` — `chore: establish project baseline through feature 004`
- **Uncommitted changes (Feature 009 working tree)**:
  - **Modified (8 files)**:
    - `backend/src/app/adapters/exceptions.py`
    - `backend/src/app/api/router.py`
    - `backend/src/app/models/__init__.py`
    - `backend/src/app/repositories/__init__.py`
    - `backend/src/app/schemas/__init__.py`
    - `backend/src/app/services/copilot_graph.py`
    - `backend/src/app/services/copilot_service.py`
    - `docs/requirements/REQUIREMENTS_TRACEABILITY.md`
  - **Untracked (10 paths)**:
    - `backend/alembic/versions/0007_manager_store_memory.py`
    - `backend/src/app/api/v1/memory.py`
    - `backend/src/app/models/store_memory.py`
    - `backend/src/app/repositories/store_memory_repository.py`
    - `backend/src/app/schemas/memory.py`
    - `backend/src/app/services/memory_service.py`
    - `backend/tests/integration/test_copilot_memory_integration.py`
    - `backend/tests/integration/test_memory_api_and_rbac.py`
    - `backend/tests/unit/test_memory_service.py`
    - `specs/009-memory/`

---

## 2. Implemented Components (Features 001–009)

| Feature | Status | Key Backend / Frontend Artifacts Observed |
|---|---|---|
| **001 — Platform Foundation & Multi-Manager Access** | Implemented | `auth.py`, `users.py`, `admin_users.py`, `stores.py`, `audit_logs.py`, `health.py`, `security.py`, `deps.py`, `seed_service.py`, `cli.py`, migration `0001_platform_foundation.py` |
| **002 — Simulated Operational Systems** | Implemented | `api/v1/simulated/{pos,erp,wms,hr,task_desk,simulation}.py`, `adapters/simulated/*`, `simulated_clock_service.py`, `event_replay_service.py`, migration `0002_simulated_systems.py` |
| **003 — Dynamic MCP Tool Registry** | Implemented | `api/v1/mcp.py`, `adapters/mcp/{base,streamable_http}.py`, `mcp_{server,tool,config_sync}_service.py`, `mcp_{credentials,schema_validator,url_validator}.py`, migration `0003_mcp_tool_registry.py` |
| **004 — Conversational Copilot** | Implemented | `api/v1/copilot.py`, `adapters/llm/{base,mock,gemini}.py`, `copilot_{graph,service,guardrails,kpis,tool_catalog,tool_executor}.py`, `h_approval_service.py`, migration `0004_conversational_copilot.py` |
| **005 — Proactive Monitoring** | Implemented | `api/v1/monitoring.py`, `monitoring_{service,evaluators,prioritization,policy_service}.py` (MON-01, MON-05, MON-07, MON-09, MON-10), migration `0005_proactive_monitoring.py` |
| **006 — Autonomous Execution** | Implemented | `api/v1/executions.py`, `autonomous_{execution,rule_engine,policy,worker}_service.py` (AUT-11, AUT-12, AUT-13, AUT-22, AUT-30), `cli.py` worker command, migration `0006_autonomous_execution.py` |
| **007 — Supervisor Dashboard** | Implemented | `frontend/src/` React 19 + TypeScript + Vite 6 + Tailwind v4 SPA (`OverviewPage`, `CopilotPage`, `ApprovalsPage`, `TasksExecutionPage`, `MonitoringPage`, `AuditLogsPage`, `McpGovernancePage`, `UserManagementPage`, `DocumentsPage`, `LoginPage`) + `GET /api/v1/stores` |
| **008 — RAG & Document Knowledge** | Deferred | Intentionally unimplemented; `DocumentsPage.tsx` serves as placeholder |
| **009 — Manager & Store Memory** | Backend Implemented (Uncommitted) | `models/store_memory.py`, `repositories/store_memory_repository.py`, `schemas/memory.py`, `services/memory_service.py`, `api/v1/memory.py`, `copilot_graph.py` & `copilot_service.py` integration, migration `0007_manager_store_memory.py` |
| **010 — Voice Interaction** | Deferred | Intentionally unimplemented |
| **011 — Production Deployment / Local Demo Setup** | Reduced Scope | No Kubernetes; local setup docs currently only in `backend/README.md` |

---

## 3. Missing or Incomplete Components

1. **Feature 009 Frontend Integration**: `backend/src/app/api/v1/memory.py` exposes `/api/v1/memory/preferences` and `/api/v1/memory/stores`, and Copilot backend retrieves memory automatically, but `frontend/src/api/` has no `memory.ts` client and there is no dedicated memory management UI in `frontend/src/pages/`. (Copilot UI still benefits from backend memory retrieval.)
2. **Root `README.md`**: There is no root `README.md` in the repository; only `backend/README.md` exists, and it covers backend setup/tests without frontend startup instructions.
3. **Environment Configuration Drift (`backend/.env` vs `backend/.env.example`)**:
   - `backend/.env` currently defines only the 11 Feature 001 variables (`APP_ENV`, `MIGRATION_DATABASE_URL`, `DATABASE_URL`, `JWT_SECRET_KEY`, `ACCESS_TOKEN_TTL_MINUTES`, `REFRESH_TOKEN_TTL_DAYS`, `BOOTSTRAP_ORG_CODE`, `BOOTSTRAP_ORG_NAME`, `BOOTSTRAP_ADMIN_EMAIL`, `BOOTSTRAP_ADMIN_PASSWORD`, `DEMO_MANAGER_PASSWORD`).
   - Missing from `backend/.env` (defined in `backend/.env.example`):
     - Feature 003: `MCP_CREDENTIALS_ENCRYPTION_KEY`, `MCP_CREDENTIALS_PREVIOUS_KEYS`, `MCP_SERVERS_CONFIG_PATH`, `MCP_SYNC_ON_STARTUP`, `MCP_ALLOWED_HOSTS`, `MCP_ALLOWED_CIDRS`, `MCP_ALLOW_PRIVATE_NETWORKS`
     - Feature 004: `GEMINI_API_KEY`, `GEMINI_MODEL`, `LLM_TIMEOUT_SECONDS`, `CONVERSATION_RETENTION_DAYS`, `ACTION_PROPOSAL_TTL_MINUTES`, `H_APPROVAL_TTL_MINUTES`
     - Feature 005: `MONITORING_SCHEDULE_TOKEN`, `MONITORING_SCHEDULE_PREVIOUS_TOKEN`, `MONITORING_SCHEDULE_ALLOWED_ORG_IDS`, `MONITORING_SCHEDULE_ALLOWED_STORE_IDS`
     - Feature 006: `EXECUTION_SCHEDULE_TOKEN`, `EXECUTION_SCHEDULE_PREVIOUS_TOKEN`, `EXECUTION_SCHEDULE_ALLOWED_ORG_IDS`, `EXECUTION_SCHEDULE_ALLOWED_STORE_IDS`, `EXECUTION_WORKER_LEASE_SECONDS`, `EXECUTION_WORKER_MAX_RETRIES`, `EXECUTION_WORKER_BACKOFF_BASE_SECONDS`

---

## 4. Architecture Inconsistencies & Observations

1. **Traceability Doc Banner vs Table (`docs/requirements/REQUIREMENTS_TRACEABILITY.md`)**: Line 5 states `Feature 009-memory is Basic Scope (not yet implemented)`, while lines 49–52 mark `MEM-01` through `MEM-04` as `Verified`.
2. **AUT-30 `OperationalTask` Status & Escalation Check**:
   - `OperationalTask` (`backend/src/app/models/task_desk.py`) enforces `status IN ('open', 'in_progress', 'completed', 'cancelled')`.
   - `SimulatedTaskServiceDeskAdapter.update_task(..., escalate=True)` (`backend/src/app/adapters/simulated/task_desk_adapter.py`) increments `escalation_level` and sets `escalated_at` without mutating `status` to an invalid `'escalated'` value. Full end-to-end verification in Phase 2 will confirm whether any other AUT-30 path or verification check has issues.
3. **Exception Mapping for Memory (`MemoryError`)**: `MemoryError` and its subclasses in `backend/src/app/adapters/exceptions.py` inherit from `SimulatedSystemError`, which is handled globally in `backend/src/app/main.py`.

---

## 5. Existing Test Coverage (Collected, Not Yet Executed)

- **Backend (`pytest`)**: **135 tests collected**
  - Unit tests (`backend/tests/unit/`): 18 test modules covering security, isolation rules, simulated rules, MCP credentials/schema/transport/URL validation, Copilot guardrails/KPIs/models/config/LLM provider, monitoring evaluators/prioritization, autonomous foundation/rules, and memory service.
  - Integration tests (`backend/tests/integration/`): 29 test modules covering auth lifecycle, deactivation, admin provisioning, data isolation, audit logs, demo seed, health/ready, stores list, simulated POS/ERP/WMS/HR/task-desk/clock-replay, MCP lifecycle/discovery/governance/resilience/config-sync/RBAC, Copilot intents/actions/H-approval/DB-constraints/MCP-boundary/security/memory, monitoring lifecycle/copilot/security, autonomous foundation/lifecycle/worker-recovery, and memory API/RBAC.
  - Note: Integration tests require `TEST_DATABASE_URL` (otherwise `conftest.py` skips them).
- **Frontend (`vitest`)**: **11 tests across 6 test files**
  - `admin-governance.test.tsx`, `auth-and-routing.test.tsx`, `copilot-and-approvals.test.tsx`, `documents-placeholder.test.tsx`, `overview-and-pause.test.tsx`, `tasks-and-monitoring.test.tsx`.

---

## 6. Local Environment & Prerequisites

- **Python**: `3.12.12` in `backend/.venv` (with `pytest`, `ruff`, `mypy`, `uvicorn`, `alembic` installed; system Python `3.14.7`, `uv 0.12.10`).
- **Node.js / npm**: `v23.6.1` / `npm 10.9.2` (`frontend/node_modules` and `frontend/dist` present).
- **PostgreSQL**: `postgresql@16` running on `localhost:5432`. Databases `store_manager` and `store_manager_test` both exist and are currently at Alembic revision `0007_manager_store_memory`.
- **Redis**: `redis` running (not required by current backend config).

---

## 7. Known Risks & Prerequisites for Testing Phases

1. **Live Gemini Credentials Missing**: `GEMINI_API_KEY` is not set in `backend/.env`. Live Gemini provider tests cannot run unless a key is provided; `MockLLMProvider` will be used for deterministic testing and live-provider status will be reported transparently.
2. **MCP Encryption Key Missing**: `MCP_CREDENTIALS_ENCRYPTION_KEY` is not set in `backend/.env` (needed if testing encrypted MCP credentials against the live local backend).
3. **Uncommitted Feature 009 Changes**: Feature 009 changes are uncommitted in the working tree; care must be taken not to overwrite them.
4. **Disposable DB for Clean Migration Test**: Clean-install migration testing in Phase 6 must use a separate disposable database rather than `store_manager`.

---

## 8. Phase 2 — Backend Testing Results (2026-12-18)

### 8.1 Commands Executed & Results

| Check | Command | Result |
|---|---|---|
| Ruff Lint | `cd backend && .venv/bin/ruff check src tests` | **2 errors** (`E501` line > 100 chars in `src/app/api/v1/stores.py:32` and `src/app/services/store_service.py:18` docstrings) |
| Ruff Format Check | `cd backend && .venv/bin/ruff format --check src tests` | **145 files would be reformatted**, 44 already formatted (formatting is not enforced by `backend/README.md` quality gate) |
| Strict Mypy | `cd backend && .venv/bin/mypy src/app` | **PASS** (`Success: no issues found in 133 source files`) |
| Full Pytest Suite | `cd backend && TEST_DATABASE_URL=postgresql+psycopg://postgres:postgres@localhost:5432/store_manager_test .venv/bin/pytest -v` | **135 passed**, 0 failed, 0 skipped, 0 errors (15.48s, 6 deprecation warnings) |
| Live Gemini Provider | N/A | **NOT EXECUTED** (`GEMINI_API_KEY` not configured; `MockLLMProvider` used) |

### 8.2 Feature-Wise Verification Summary

- **Feature 001 (Auth & RBAC)**: Verified via `test_auth_lifecycle.py`, `test_account_deactivation.py`, `test_admin_provisioning.py`, `test_data_isolation.py`, `test_audit_logs.py`, `test_stores_list.py`, `test_health_ready.py`, `test_demo_seed.py`, `test_security.py`, `test_isolation_rules.py`.
- **Feature 002 (Simulated Systems)**: Verified via `test_sim_pos.py`, `test_sim_erp_wms.py`, `test_sim_hr_task_desk.py`, `test_sim_clock_replay.py`, `test_sim_isolation_rbac.py`, `test_simulated_rules.py`.
- **Feature 003 (MCP Registry)**: Verified via `test_mcp_server_lifecycle.py`, `test_mcp_tool_discovery.py`, `test_mcp_tool_governance.py`, `test_mcp_resilience_lifecycle.py`, `test_mcp_config_sync.py`, `test_mcp_rbac_isolation.py`, and unit tests (`test_mcp_*`).
- **Feature 004 (Conversational Copilot — MockLLMProvider)**: Verified via `test_copilot_intents.py`, `test_copilot_actions_and_h_approval.py`, `test_copilot_db_constraints.py`, `test_copilot_mcp_boundary.py`, `test_copilot_phase3_review.py`, `test_copilot_repositories_and_wms.py`, `test_copilot_security_and_recovery.py`, and unit tests (`test_copilot_*`, `test_llm_provider.py`).
- **Feature 005 (Proactive Monitoring)**: Verified MON-01, MON-05, MON-07, MON-09, MON-10 via `test_monitoring_evaluators.py`, `test_monitoring_prioritization.py`, `test_monitoring_lifecycle.py`, `test_monitoring_copilot_and_security.py`.
- **Feature 006 (Autonomous Execution)**: Verified AUT-11, AUT-12, AUT-13, AUT-22, AUT-30, pause/resume fence, lease recovery, and cross-tenant RBAC via `test_autonomous_foundation.py`, `test_autonomous_rules.py`, `test_autonomous_execution_lifecycle.py`, `test_autonomous_worker_recovery_and_security.py`. Specifically confirmed AUT-30 escalation updates `OperationalTask.escalation_level` (`1`) and `escalated_at` while keeping `status == "open"`.
- **Feature 009 (Manager & Store Memory)**: Verified via `test_memory_service.py`, `test_memory_api_and_rbac.py`, `test_copilot_memory_integration.py` (owner-only preferences, Manager/Admin store memory CRUD & RBAC, cross-store/cross-org denial, Copilot injection & prompt-injection isolation, audit persistence after delete).

### 8.3 Bugs Discovered & Fixes Made

- **Low-severity lint issues**: 2 `E501` docstring line-length violations in `backend/src/app/api/v1/stores.py:32` and `backend/src/app/services/store_service.py:18`.
- **Fixes made in Phase 2**: None (no functional defects discovered; existing Feature 001–009 code left untouched).

### 8.4 Remaining Risks

1. Live Gemini integration (`GeminiLLMProvider`) remains **NOT EXECUTED** due to missing `GEMINI_API_KEY`.
2. Deleted `StoreMemory` no longer being retrieved by Copilot should be explicitly tested end-to-end in Phase 4 (currently `test_memory_api_and_rbac.py` tests deletion + audit, and `test_memory_service.py` tests `is_active=False` exclusion).
3. Frontend integration, live browser flows, and end-to-end demo scenarios are not yet tested (scheduled for Phases 3–5).

---

## 9. Phase 3 — Frontend & API Integration Results (2026-12-18)

### 9.1 Preliminary Backend Cleanup & Quality Checks

- **Ruff E501 fixes**: Wrapped long docstrings in `backend/src/app/api/v1/stores.py:32` and `backend/src/app/services/store_service.py:18`.
- **Re-verification**: `ruff check src tests` (`All checks passed!`), `mypy src/app` (`Success: no issues found in 133 source files`), `pytest` (`135 passed, 0 failed`).

### 9.2 Frontend Quality Checks

| Check | Command | Result |
|---|---|---|
| Vitest Suite | `cd frontend && npm test` | **PASS** (6 test files, 11/11 tests passed) |
| Production Build | `cd frontend && npm run build` | **PASS** (`tsc -b && vite build`, 1675 modules, 0 errors) |
| TypeScript Check | `cd frontend && npx tsc --noEmit` | **PASS** (0 errors) |

### 9.3 Screen-by-Screen & Live API Integration Verification (`http://127.0.0.1:5173/`)

| # | Screen | Route | Result | Notes |
|---|---|---|---|---|
| 1 | Sign-in | `/login` | **PASS** | Invalid password returns `401` and displays `"Invalid email or password."`; valid Manager/Admin login succeeds (`200`). |
| 2 | Store Overview | `/` | **PASS** (after fix) | Initially failed with `422` (`pos/daily-summary`, `hr/coverage`) and `500` (`monitoring/*`, `executions/*`, `copilot/approvals`). After fixes, all 11 API calls returned `200`, KPIs rendered real values (`$0.00` / `$500.00`, `20` low-stock SKUs, `1/2` shift coverage), and zero console errors occurred. |
| 3 | AI Copilot | `/copilot` | **PASS** (after live Gemini fixes) | `GET /copilot/conversations` (`200`), `POST /copilot/conversations` (`201`), `POST /messages` (`200`), and `POST /proposals/{id}/confirm` (`200`) all succeeded with live `GEMINI_API_KEY` (`gemini-3.5-flash-lite`), returning grounded POS sales + `MON-01`/`MON-09` findings and rendering an Action Proposal card with zero console errors. |
| 4 | Approvals | `/approvals` | **PASS** (after fix) | `GET /api/v1/copilot/approvals` returned `200`; filter controls and empty state rendered cleanly. |
| 5 | Tasks & Autonomous Execution | `/tasks` | **PASS** (after fix) | `executions/state`, `executions/jobs`, and `desk/tasks` returned `200`; `Pause` / `Trigger Scan` controls and 4 tabs rendered cleanly. |
| 6 | Monitoring | `/monitoring` | **PASS** (after fix) | `monitoring/findings` (`200`) and `POST /monitoring/runs` (`200`) succeeded; live scan surfaced real `MON-01` (`critical`) and `MON-09` (`high`) findings. |
| 7 | Audit Logs | `/audit-logs` | **PASS** | `200` for both Manager (`store_policy_permitted`) and Admin (`admin_only` + org-wide). |
| 8 | MCP Governance | `/mcp` | **PASS** (after fix) | Admin-only; `GET /api/v1/mcp/servers` and `GET /api/v1/mcp/tools` returned `200`; Manager access blocked via route guard (redirect to `/`) and backend RBAC. |
| 9 | User Management | `/users` | **PASS** | Admin-only; `200`; Manager access blocked via route guard and backend RBAC. |
| 10 | Documents | `/documents` | **PASS** | Deferred placeholder (`Coming Soon — Feature 008`) rendered cleanly. |

### 9.4 Bugs Discovered & Fixed in Phase 3

1. **Critical — Missing `app_runtime` PostgreSQL Grants (Migrations `0003`–`0007`)**:
   - **Root cause**: Migrations `0001` and `0002` granted privileges to `app_runtime`, but `0003`–`0007` did not grant access on their 14 new tables (`mcp_servers`, `mcp_tools`, `conversations`, `conversation_messages`, `h_approval_requests`, `action_proposals`, `transfer_requests`, `monitoring_states`, `monitoring_runs`, `monitoring_findings`, `autonomous_execution_states`, `autonomous_execution_jobs`, `simulated_notifications`, `store_memories`). Runtime requests using `DATABASE_URL` (`app_runtime`) failed with `500 INTERNAL_SERVER_ERROR`.
   - **Fix**: Added `backend/alembic/versions/0008_runtime_grants.py` granting `SELECT, INSERT, UPDATE, DELETE` on all 14 tables to `app_runtime`, and applied `alembic upgrade head` to `store_manager` and `store_manager_test`.
2. **High — POS & HR API Contract Mismatch (`frontend/src/api/stores.ts`, `types/api.ts`, `OverviewPage.tsx`)**:
   - **Root cause**: `getDailySummary` omitted required `start_date`/`end_date` query params and read `actual_amount` instead of `net_sales_amount`; `getShiftCoverage` omitted required `shift_date` and expected a single object instead of `ShiftCoverageOut[]`. Both caused `422 VALIDATION_ERROR` on Store Overview.
   - **Fix**: Updated `stores.ts`, `types/api.ts`, `OverviewPage.tsx`, and `frontend/tests/overview-and-pause.test.tsx` to pass `simDate` / 14-day range, read `net_sales_amount`, and aggregate `ShiftCoverageOut[]`.
3. **High — Deprecated Default Gemini Model (`gemini-2.5-flash` → `404 NOT_FOUND`)**:
   - **Root cause**: `backend/src/app/core/config.py`, `backend/src/app/adapters/llm/gemini.py`, and `backend/.env.example` defaulted to `gemini-2.5-flash`, which returned `404 NOT_FOUND` (`models/gemini-2.5-flash is no longer available to new users`) from the live Gemini API.
   - **Fix**: Updated the default `gemini_model` to `gemini-3.5-flash-lite` in `config.py`, `gemini.py`, `.env.example`, and `tests/unit/test_copilot_setup_config.py`.
4. **High — `GeminiLLMProvider.generate_structured` Failed on `dict[str, Any]` Fields (`ActionProposalDraft`)**:
   - **Root cause**: Passing `response_schema=ActionProposalDraft` directly to `google-genai` caused `google.genai._transformers.t_schema` to raise `ValueError: additionalProperties is not supported in the Gemini API.` on `ActionProposalDraft.arguments: dict[str, Any]`, breaking all live Copilot action proposals with `502`.
   - **Fix**: Switched `GeminiLLMProvider.generate_structured` in `backend/src/app/adapters/llm/gemini.py` to `response_json_schema=response_schema.model_json_schema()` and added regression test `test_gemini_structured_output_uses_response_json_schema_for_dict_fields` in `backend/tests/unit/test_llm_provider.py`.

### 9.5 Remaining Limitations

1. `CopilotPage` (initial conversation list), `TasksExecutionPage` (initial jobs list), and `McpGovernancePage` (initial servers/tools list) do not render an `ErrorBanner` if their initial `GET` queries fail (only mutation errors are surfaced).
2. Feature 009 has no dedicated frontend memory CRUD UI (intended for reduced scope; Copilot backend retrieval handles memory automatically).

---

## 10. Phase 4 — Feature 009 Manager & Store Memory Verification (2026-12-18)

### 10.1 Regression Test Suite Results

- **Command**: `cd backend && TEST_DATABASE_URL=postgresql+psycopg://postgres:postgres@localhost:5432/store_manager_test .venv/bin/pytest -v tests/unit/test_memory_service.py tests/integration/test_memory_api_and_rbac.py tests/integration/test_copilot_memory_integration.py tests/integration/test_copilot_intents.py tests/integration/test_copilot_actions_and_h_approval.py tests/integration/test_copilot_security_and_recovery.py tests/integration/test_copilot_phase3_review.py tests/integration/test_data_isolation.py tests/integration/test_auth_lifecycle.py tests/integration/test_account_deactivation.py`
- **Result**: **27 passed**, 0 failed, 0 skipped (5.69s).
- **New Regression Test Added**: `test_deleted_store_memory_is_excluded_from_subsequent_copilot_conversations` in `backend/tests/integration/test_copilot_memory_integration.py` (verifies `POST /api/v1/memory/stores` → Copilot retrieval → `DELETE /api/v1/memory/stores/{id}` → new Copilot conversation excludes deleted memory).

### 10.2 Feature 009 Verification Summary

| Area | Verification Result | Evidence |
|---|---|---|
| **Manager Personal Preferences (Owner-Only)** | **PASS** | `test_memory_preferences_owner_only_and_feature001_preserved` + `test_copilot_retrieves_own_prefs_and_store_memory_across_conversations`: Manager A's preferences persist in `User.preferences_json`, are injected into Manager A's new Copilot conversations, and are isolated from Manager B and Administrator via `/api/v1/memory/preferences` while preserving Feature 001 `/api/v1/users/.../preferences`. |
| **Store Memory CRUD & RBAC** | **PASS** | `test_store_memory_crud_rbac_isolation_and_audit_persistence`: Manager can CRUD assigned store memories; Admin can manage org store memories; cross-store (`403`) and cross-org (`403`/`404`) requests are denied and audited. |
| **Live Gemini Copilot Retrieval & Deletion** | **PASS** | Tested against live `uvicorn` + `gemini-3.5-flash-lite`: created store memory (`Bakery receiving dock bay 3`), queried Copilot (`"05:30 AM"` cited), **restarted backend** (`uvicorn`), queried in a new conversation (`"05:30 AM"` still cited), deleted memory (`204`), queried in a third conversation (Copilot reported no information on dock bay 3). |
| **Context Construction & Inactive Exclusion** | **PASS** | Inspected `MemoryService.retrieve_copilot_memory_context` and `StoreMemoryRepository.list_memories`: enforces `organization_id`, `store_id`, and `is_active=True`; `delete()` hard-deletes `StoreMemory` rows. |
| **Persistence, Retention & Audit Separation** | **PASS** | Store memory survived backend restart; `Conversation` / `ConversationMessage` remain separate from `StoreMemory`; `store_memory.created` and `store_memory.deleted` (`store_scoped`) persisted in `audit_logs` after deletion. |
| **Prompt Injection & Isolation** | **PASS** | `test_memory_prompt_injection_isolated_and_action_proposal_preserved`: injection payloads in preferences/store memories trigger `copilot.injection_suspected` audit logs, are wrapped as `<untrusted_data source="memory_context">`, and cannot bypass domain guardrails or `ActionProposal` / `HApprovalRequest` controls. |

### 10.3 Bugs Fixed & Known Limitations

- **Bugs discovered**: None in Feature 009 implementation.
- **Known limitations**: No dedicated frontend UI page for store memory CRUD (reduced scope; backend API + Copilot retrieval verified).

---

## 11. Phase 5 — End-to-End Demo Scenarios (2026-12-18)

All 7 end-to-end scenarios (`A`–`G`) were executed sequentially against the live local stack (`store_manager` PostgreSQL DB, `uvicorn` `:8000`, Vite `:5173`, `gemini-3.5-flash-lite`, and `AutonomousWorkerService` CLI) and verified in the live React UI. Detailed evidence is recorded in `docs/testing/DEMO_SCENARIO_RESULTS.md`.

| Scenario | Scope | Result |
|---|---|---|
| **A — Sales Monitoring** | `MON-01`, `MON-10`, POS summary, live Gemini Copilot | **PASS** |
| **B — Inventory Monitoring & AUT-11** | Low-shelf-stock, `AUT-11` two-phase task completion, `replenishment` stock movement | **PASS** |
| **C — Customer Complaint & AUT-22** | `CustomerComplaint` → `ServiceTicket` + idempotent replay | **PASS** |
| **D — Overdue Task & AUT-30** | Reminder (`employee`) → SLA escalation (`manager`, `escalation_level=1`, `status='open'`) | **PASS** |
| **E — Human Approval (AUT-12 & AUT-13)** | `MON-05` + `AUT-13` transfer precedence + `AUT-12` purchase + rejection + worker | **PASS** |
| **F — Manager & Store Memory** | Store memory create → Gemini retrieval → delete → excluded from new conversation | **PASS** |
| **G — Pause & Resume** | Pause fence blocks scan & worker → resume executes eligible `AUT-22` job | **PASS** |

- **Browser UI Verification**: Zero console errors and zero broken navigation across Store Overview, Monitoring, Approvals, Tasks & Autonomous Execution (all 4 tabs), AI Copilot, and Audit Logs.

---

## 12. Phase 6 — Database & Data Integrity Validation (2026-12-18)

Detailed results are recorded in `docs/testing/DATABASE_INTEGRITY_RESULTS.md`.

- **Clean Migration & Downgrade (`store_manager_clean_verify`, dropped after test)**: `alembic upgrade head` from `<base>` through `0008_runtime_grants`, downgrade `0008 -> 0007`, and re-upgrade `0007 -> 0008` all succeeded cleanly.
- **Seed Idempotency (`store_manager_clean_verify`)**: Running `bootstrap-admin` (2x) and `seed-demo` (2x) produced exact deterministic counts with zero duplicate records.
- **Data Consistency (`store_manager`, read-only)**: `0` negative inventory balances, `0` rejected H-approvals with completed execution, `0` orphaned execution jobs or findings, `0` active store memories with `4` retained `store_memory.*` audit logs, and verified `app_runtime` least-privilege grants (`INSERT, SELECT` on `audit_logs` & `stock_movements`; CRUD on `0003`–`0007` tables).
- **Full Backend Regression (`store_manager_test`)**: `ruff check` (`All checks passed!`), `mypy src/app` (`133` files, 0 errors), `pytest` (**137 passed**, 0 failed, 0 skipped in 15.25s).

---

## 13. Phase 7 — Local Demo Readiness (2026-12-18)

Detailed results are recorded in `docs/testing/LOCAL_DEMO_READINESS.md`.

- **Root Documentation**: Created `README.md` covering local prerequisites, `.env` setup (no secrets), `alembic upgrade head`, `bootstrap-admin`, `seed-demo`, backend/worker/frontend startup, `/health` & `/ready`, demo account emails/roles, and shutdown.
- **Frontend Checks**: `npm test` (11/11 passed), `npx tsc --noEmit` (0 errors), `npm run build` (0 errors).
- **Startup, Health & Restart**: Verified `/health` (`200`) and `/ready` (`200`) on both `:8000` and Vite proxy `:5173`, clean worker startup/exit, and backend restart with zero data loss and automatic refresh-token rotation in the live browser.
- **Live Gemini & UI**: Confirmed persisted data across Overview, Monitoring, Approvals, Tasks, Audit Logs, live Gemini Copilot response, and `"Coming Soon — Feature 008"` Documents placeholder with 0 JS console errors.

---

## 14. Phase 8 — Security & Reliability Checks (2026-12-18)

Detailed results are recorded in `docs/testing/SECURITY_RELIABILITY_RESULTS.md`.

- **Security Controls**: Verified authentication/token rotation/deactivation, Admin/Manager RBAC and cross-org/cross-store isolation, Feature 009 owner-only preferences & memory isolation, H-approval enforcement & pause fence, MCP SSRF/credential/schema governance, prompt-injection isolation, and secret hygiene (`git grep` & `frontend/dist/` bundle scan clean).
- **Full Regression Suite**: `ruff check` (`All checks passed!`), `mypy src/app` (`133` files, 0 errors), `pytest` (**137 passed**, 0 failed, 0 skipped in 15.23s), `npm test` (11/11 passed), `npx tsc --noEmit` (0 errors), `npm run build` (0 errors).
- **New Defects Found**: None (Critical/High/Medium = 0).








