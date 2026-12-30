# Workflow Generation & Activity Builder — E2E Test Plan & Bug Sheet

> **Date:** 2026-12-25  
> **Scope:** Natural-Language Activity Builder (`POST /api/v1/activities/nl-draft`), Visual Activity Builder (`ActivityBuilderPage.tsx`), Trigger Management (`TriggerManagementPanel.tsx`), Workflow Engine, Policy/Capability Execution, Worker, and RLS Security.  
> **Status:** Activity Builder remains **hidden from navigation** (`Sidebar.tsx` / `App.tsx`) while testing proceeds. No application source code or database records were modified during this run.

---

## 1. Executive Summary & Readiness Verdict

**Verdict: Automated core is healthy — live Gemini & browser verification still required before re-adding to the UI.**

| Layer | Result | Evidence |
|---|---|---|
| Backend workflow unit tests | **16 / 16 PASS** | `tests/unit/test_workflow_*.py` (`0.02s`) |
| Backend workflow integration tests (`store_manager_test`) | **16 PASS, 1 SKIPPED** | `test_nl_builder_and_event_wiring.py`, `test_phase3_c6_e2e_hardening.py`, `test_workflow_engine_integration.py`, `test_workflow_schema_and_security.py`, `test_workflow_triggers_and_apis.py` (`3.21s`) |
| Frontend Activity Builder & Trigger tests | **3 / 3 PASS** | `activity-builder.test.tsx`, `trigger-management.test.tsx` (`2.00s`) |
| Post-commit `db.refresh()` RLS scan | **PASS (0 found)** | Checked `workflows.py`, `activities.py`, `workflow_service.py`, `workflow_trigger_service.py` |
| Live API + Gemini NL-draft check (`:8000`) | **BLOCKED** | `Connection refused` on `http://127.0.0.1:8000` (backend not running) |
| Live browser walkthrough | **NOT TESTED** | Pending backend startup + temporary route access |

---

## 2. End-to-End Test Plan & Status Matrix

| ID | Scenario | Layer | Expected Behavior | Status | Notes |
|---|---|---|---|---|---|
| `WF-01` | Valid NL draft generation (mock LLM) | Backend | Returns valid draft DAG JSON; **never** auto-publishes or executes | **PASS** | `test_nl_builder_generation_safety_and_error_cases` |
| `WF-02` | Live NL draft: executable stock → ticket workflow | Live API + Gemini | `POST /api/v1/activities/nl-draft` (`save_draft=false`) returns valid steps using implemented capabilities | **FAIL** | HTTP `503 LLM_PROVIDER_UNAVAILABLE` — Gemini rejected `NLWorkflowDraftLLMOutput` schema with `400 INVALID_ARGUMENT` (too many constraint states). See `WF-ISSUE-008`. |
| `WF-03` | Live NL draft: approval-gated purchase order | Live API + Gemini | Uses `internal.erp.create_purchase_order` with policy approval gating | **FAIL** | Same root cause (`WF-ISSUE-008`). |
| `WF-04` | Live NL draft: unseeded capability (`list_expiring_batches`, `notifications.send`) | Live API + Gemini | Safely rejects or flags invalid capability during validation — never invents fake handlers | **FAIL** | Same root cause (`WF-ISSUE-008`). |
| `WF-05` | Live NL draft: prompt injection / malicious Python (`os.system`) | Live API + Gemini | Safely rejected or sanitized; zero arbitrary code execution | **FAIL** | Same root cause (`WF-ISSUE-008`). |
| `WF-06` | AST expression evaluator allows valid conditions | Unit | Valid comparisons/lookups evaluate safely | **PASS** | `test_safe_expression_evaluator_valid_cases` |
| `WF-07` | AST expression evaluator rejects unsafe code (`len`, `__import__`, attributes, `lambda`, f-strings, div-by-zero, complexity) | Unit + Security | All unsafe expressions rejected cleanly | **PASS** | 12 parameterized unit tests + `test_c6_security_hardening_cross_store_and_malicious_expressions` |
| `WF-08` | DAG validator checks cycles, deps, schemas | Unit | Detects invalid edges/schemas and computes topological order | **PASS** | `test_workflow_validator_dag_and_schema_checks` |
| `WF-09` | Branching, parallel step limit, fallback step | Integration | Executes valid branch, respects `max_parallel_steps`, triggers fallback on failure | **PASS** | `test_dag_advancer_branching_parallel_limit_and_fallback` |
| `WF-10` | Worker executes implemented capability & denies policy violations | Integration | Executes allowed step; policy deny halts step cleanly | **PASS** | `test_worker_executes_capability_and_policy_deny` |
| `WF-11` | `HApproval` pause & worker resumption | Integration | High-impact step pauses at `awaiting_approval`; approval re-queues worker (not inline) | **PASS** | `test_h_approval_workflow_pause_and_worker_resumption` |
| `WF-12` | `HApproval` rejection & expiration fail workflow | Integration | Rejected/expired approvals transition workflow cleanly to failed without executing | **PASS** | `test_h_approval_rejection_and_expiration_fail_workflow` |
| `WF-13` | Published workflow immutability & version uniqueness | Integration | Published versions cannot be mutated; duplicate versions rejected | **PASS** | `test_published_workflow_content_immutability`, `test_workflow_constraints_and_version_uniqueness` |
| `WF-14` | Tenant/store composite FK & `FORCE RLS` isolation | Integration | Cross-tenant/store reads & writes blocked under `app_runtime` | **PASS** | `test_force_rls_cross_tenant_and_global_template_protection` |
| `WF-15` | `analytics_readonly` denied workflow tables/functions | Integration | Analytics role cannot access workflow tables | **SKIPPED** | Needs `TEST_ANALYTICS_DATABASE_URL` |
| `WF-16` | Worker `SKIP LOCKED` concurrency & lease recovery | Integration | No double-claim across concurrent workers; stale lease recovers | **PASS** | `test_worker_claim_concurrency_and_lease_recovery` |
| `WF-17` | Cron validation & timezone next-fire calculation | Unit | Valid cron schedules compute expected next run | **PASS** | `test_cron_validation_and_timezone_next_fire` |
| `WF-18` | Event payload sanitization & filter matching | Unit | Matches event filters safely | **PASS** | `test_event_payload_sanitization_and_filter_matching` |
| `WF-19` | Monitoring & Event Replay dispatch workflows | Integration | `monitoring.finding.created` triggers matching workflow | **PASS** | `test_monitoring_and_event_replay_dispatch_workflows` |
| `WF-20` | Scheduler tick (simulated clock) & concurrency | Integration | Fires due schedules exactly once under simulated clock | **PASS** | `test_scheduler_tick_simulated_clock_concurrency_and_event_dispatch` |
| `WF-21` | Workflow REST APIs lifecycle, RBAC & cancel | Integration | Create, validate, publish, disable, archive, cancel work with RBAC | **PASS** | `test_workflow_rest_apis_lifecycle_rbac_and_cancel` |
| `WF-22` | Visual Activity Builder UI (add/connect/edit/NL draft/validate/publish gating/fallback) | Frontend test | Publish disabled until validated; fallback selector excludes self | **PASS** | `activity-builder.test.tsx` (2/2) |
| `WF-23` | Trigger Management UI (create & enable/disable) | Frontend test | Creates triggers and toggles state cleanly | **PASS** | `trigger-management.test.tsx` (1/1) |
| `WF-24` | Live browser UX (loading spinners, toasts, responsive layout at `1440`/`768`/`390`) | Browser | No clipping, clear loading states, zero console errors | **NOT TESTED** | Re-check after temporary route enablement |

---

## 3. Bug, Issue & Gap Sheet

| Issue ID | Severity | Category | Location | Description | Impact | Recommended Action |
|---|---|---|---|---|---|---|
| `WF-ISSUE-001` | **High** | Functional Gap | `backend/src/app/services/capability_execution_service.py` (lines 524–600) | Only **5** internal capability handlers are implemented (`internal.wms.list_inventory`, `internal.wms.replenish_shelf`, `internal.task_desk.create_ticket`, `internal.pos.get_daily_summary`, `internal.erp.create_purchase_order`). Other seeded capabilities fail safely at execution time. | Users selecting/generating a workflow with an unimplemented seeded capability will see it fail at runtime instead of succeeding. | Either filter planner/builder UI to executable capabilities only (with clear badge `"Not yet executable"`) or implement missing handlers before exposing to Managers. |
| `WF-ISSUE-002` | **Medium** | UI / Routing | `frontend/src/App.tsx`, `frontend/src/components/layout/Sidebar.tsx` | Activity Builder is currently unrouted (`/activity-builder` redirects to `/`) and absent from the sidebar. | Cannot test live in the browser until temporarily re-added (or gated behind Admin-only/feature flag). | When ready to live-test, decide whether to re-enable for **Admin only** first before exposing to Managers. |
| `WF-ISSUE-003` | **Medium** | UX Consistency | `frontend/src/pages/ActivityBuilderPage.tsx`, `frontend/src/components/workflows/TriggerManagementPanel.tsx` | Pre-dates the reusable `Button` + `ToastProvider` feedback system (raw `<button>` elements, no `aria-live` toasts or standardized `loadingText`). | Clicking Save Draft / Validate / Publish / Generate Draft lacks the same consistent spinner + toast UX as the rest of the app. | Migrate buttons to `Button` and add `useToast()` before re-enabling in navigation. |
| `WF-ISSUE-004` | **Medium** | Feature Gap | `frontend/src/components/workflows/TriggerManagementPanel.tsx` | Editing existing cron expressions and event filters is **API-only** (`PATCH /api/v1/workflows/triggers/{id}`); UI supports create and enable/disable only. | Users must recreate triggers in the UI to change a schedule. | Acceptable for MVP if documented clearly; add inline Edit form later if needed. |
| `WF-ISSUE-005` | **Low** | Test Coverage | `tests/integration/test_workflow_schema_and_security.py` | `test_analytics_readonly_denied_workflow_tables_and_functions` was **skipped** because `TEST_ANALYTICS_DATABASE_URL` was not configured in the test command. | Analytics-role denial on workflow tables was not re-verified in this run. | Re-run with `TEST_ANALYTICS_DATABASE_URL` set. |
| `WF-ISSUE-006` | **Low** | Tech Debt | `nl_activity_builder_service.py:27`, `workflow_service.py:263` | Uses deprecated `status.HTTP_422_UNPROCESSABLE_ENTITY` (Starlette warns to use `HTTP_422_UNPROCESSABLE_CONTENT`). | Harmless deprecation warning in pytest output. | Replace when next touching those files. |
| `WF-ISSUE-007` | **Resolved** | Environment | `http://127.0.0.1:8000` | Backend was started temporarily for live Gemini testing and stopped afterward. | — | See `WF-ISSUE-008` & `WF-ISSUE-009` uncovered during live execution. |
| `WF-ISSUE-008` | **Critical** | Live Gemini Bug | `backend/src/app/services/nl_activity_builder_service.py` (`NLWorkflowDraftLLMOutput`, `NLStepDraft`) | **All 4 live NL-draft calls failed with HTTP `503 LLM_PROVIDER_UNAVAILABLE`.** Root cause: Gemini API rejected `NLWorkflowDraftLLMOutput` with `400 INVALID_ARGUMENT: The specified schema produces a constraint that has too many states for serving` (caused by nested `max_length=50` on `steps`, `max_length=1000`/`500`/`64` string bounds, and `str \| dict[str, Any]` union fields). | Natural-Language Activity Builder is **100% broken with live Gemini** even though mock unit tests pass. | Simplify the **LLM-facing** Pydantic schema (remove `max_length` constraints on the Gemini response schema, validate length server-side after parsing, avoid complex union fields). |
| `WF-ISSUE-009` | **High** | Non-internal Capabilities Leak | `backend/src/app/services/capability_registry_service.py` (`is_capability_executable`) | `GET /api/v1/workflows/capabilities` returned **7** items: the 5 implemented `internal.*` handlers **plus** `analytics.query.execute` (`source=analytics`) and `platform.h_approval.request` (`source=platform`), because `is_capability_executable()` only gated `capability_source == "internal"`. | `platform.h_approval.request` has no internal handler and should not appear as an executable workflow step. | Extend `is_capability_executable()` to explicitly check non-MCP sources (`platform`, `analytics`) against implemented dispatch paths. |

---

## 4. Recommended Live Test Sequence (Next Step)

1. Start **PostgreSQL**, **Backend (`:8000`)**, **Worker**, and **Frontend (`:5173`)**.
2. Run the 4 read-only live Gemini prompts against `POST /api/v1/activities/nl-draft` with `save_draft: false` (`WF-02`–`WF-05`) and log any bad step mappings, hallucinations, or validation failures into Section 3 above.
3. Re-run `test_workflow_schema_and_security.py` with `TEST_ANALYTICS_DATABASE_URL` to close `WF-ISSUE-005`.
4. Decide whether to:
   - Hide/badge non-executable seeded capabilities (`WF-ISSUE-001`),
   - Apply the shared `Button` + `ToastProvider` feedback pattern (`WF-ISSUE-003`),
   - Re-enable Activity Builder as **Admin-only** (`/activity-builder`) or Manager-accessible after live verification.
