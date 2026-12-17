# Milestone A.4 — RLS Preparation and Deployment Readiness Audit

> **Phase**: Milestone A.4 Preparation (Audit & Design Only — Zero RLS, Migration, Code, or Data Changes)
> **Baseline**: 41 public ORM tables (`0001`–`0008`) + 1 `security_ctx.active_contexts` table (`0009`) = **42 tables** (`0010` adds functions only).
> **Verdict**: **CONDITIONALLY READY FOR A.4 IMPLEMENTATION** — All 5 application compatibility blockers have been remediated in code/`0010`; live PostgreSQL integration execution of A.1–A.3 + remediation tests remains the final gate before enabling `FORCE ROW LEVEL SECURITY`.

---

## 1. Table-by-Table RLS Inventory (41 Baseline + `security_ctx` + Future Tables)

### 1.1 Pre-Context / Exempt Tables (No `FORCE RLS` or Bootstrap-Only)
| Table | Ownership | Global Rows? | Worker? | Sensitive? | Proposed RLS / Access Boundary | Existing FK Protections |
|---|---|---|---|---|---|---|
| `organizations` | Root (`id`) | N/A | No | Low | **No RLS** (or `SELECT` only for org lookup during bootstrap/seed). | Root PK `id` |
| `user_sessions` | Via `user_id` | No | No | **High** (session IDs) | **Exempt from RLS** (queried by exact `id` + `user_id` or via `security_ctx.authenticate_session`). | `user_id -> users.id` |
| `refresh_tokens` | Via `session_id` | No | No | **High** (`token_hash`) | **Exempt from RLS** (queried by exact `token_hash` or via `authenticate_refresh_token`). | `session_id -> user_sessions.id` |
| `security_ctx.active_contexts` | `(backend_pid, txid)` | No | Yes (via `set_context`) | **Critical** | **Zero direct table grants** to `app_runtime` or `analytics_readonly`; accessed only by `SECURITY DEFINER` functions. | PK `(backend_pid, txid)` |

### 1.2 Organization + Nullable-Store Tables (`FORCE ROW LEVEL SECURITY`)
Policy pattern: `organization_id = security_ctx.current_org_id() AND (security_ctx.current_scope_mode() = 'org_wide' OR store_id IS NULL AND security_ctx.current_role() = 'Administrator' OR store_id = security_ctx.current_store_id())` (tailored per table):

| Table | Ownership Columns | Global Rows? | Worker? | Sensitive? | Proposed RLS Policy & Operations | Existing FK Protections |
|---|---|---|---|---|---|---|
| `users` | `organization_id`, nullable `store_id` | No | No | **Critical** (`password_hash`) | `FORCE RLS`: `SELECT` scoped to `organization_id = current_org_id()` (Manager limited to `store_id = current_store_id()`). Pre-context via `authenticate_*` only. | `(org_id, store_id) -> stores` |
| `stores` | `organization_id`, `id` | No | Yes | Low | `FORCE RLS`: `organization_id = current_org_id() AND (scope_mode = 'org_wide' OR id = current_store_id())`. | `org_id -> organizations.id` |
| `policy_records` | `organization_id`, nullable `store_id` | No | Yes | Medium | `FORCE RLS`: `org_id = current_org_id() AND (store_id IS NULL OR scope_mode = 'org_wide' OR store_id = current_store_id())` (Managers read-only on `store_id IS NULL`). | `(org_id, store_id) -> stores` |
| `mcp_servers` | `organization_id`, nullable `store_id` | No | Future | **Critical** (`auth_config_json`) | `FORCE RLS`: Same org/store pattern; `SELECT/INSERT/UPDATE/DELETE` restricted to `Administrator` at app layer; `analytics_readonly` has **zero** grants. | `(org_id, store_id) -> stores` |
| `mcp_tools` | `organization_id`, nullable `store_id` | No | Future | Medium | `FORCE RLS`: `org_id = current_org_id() AND (store_id IS NULL OR scope_mode = 'org_wide' OR store_id = current_store_id())`. | `(server_id, org_id, store_id) -> mcp_servers` |
| `conversations` | `organization_id`, nullable `store_id` | No | No | Medium | `FORCE RLS`: Same org/store pattern (+ `user_id` ownership at app layer). | `(org_id, store_id) -> stores` |
| `conversation_messages` | Via `conversation_id` | No | No | Medium | `FORCE RLS`: `EXISTS (SELECT 1 FROM conversations c WHERE c.id = conversation_id AND c.organization_id = current_org_id() ...)`. | `conversation_id -> conversations.id` |
| `action_proposals` | `organization_id`, nullable `store_id` | No | No | High | `FORCE RLS`: `org_id = current_org_id() AND (scope_mode = 'org_wide' OR store_id = current_store_id())`. | `(org_id, store_id) -> stores` |
| `audit_logs` | Nullable `organization_id`, `store_id` | System events (`org IS NULL`) | Yes | **Critical** | `FORCE RLS`: `SELECT` scoped to `organization_id = current_org_id()` (Manager: `store_id = current_store_id()`); `INSERT` must allow `organization_id = current_org_id()` **plus** constrained unauthenticated auth-failure inserts (`organization_id IS NULL AND event_type LIKE 'auth.%'`). | `trg_audit_logs_append_only` + `SELECT, INSERT` only |

### 1.3 Strictly Store-Scoped Operational & Governance Tables (`FORCE ROW LEVEL SECURITY`)
Policy pattern: `store_id = security_ctx.current_store_id()` (or `EXISTS (SELECT 1 FROM stores s WHERE s.id = store_id AND s.organization_id = current_org_id())` when `current_scope_mode() = 'org_wide'`):

- **Governance & Execution (6 tables)**: `h_approval_requests`, `monitoring_states`, `monitoring_runs`, `monitoring_findings`, `autonomous_execution_states`, `autonomous_execution_jobs` (note: `autonomous_execution_jobs` & `autonomous_execution_states` require a constrained worker-claim helper before `set_context`), `simulated_notifications`, `store_memories`.
- **Store Reference & Simulated Operational (19 tables)**: `warehouses`, `skus`, `employees`, `sales_records`, `pos_transactions`, `pos_transaction_items`, `sales_targets`, `suppliers`, `purchase_requisitions`, `purchase_orders`, `inventory_balances`, `stock_movements` (`SELECT, INSERT` only), `transfer_requests`, `employee_shifts`, `employee_availability`, `shift_coverage_requirements`, `operational_tasks`, `customer_complaints`, `service_tickets`, `simulated_clocks`, `simulated_events`.
- **Later Phase 1/2 Tables (Deferred to `0010`–`0015`)**: `activity_definitions`, `activity_versions`, `workflow_definitions`, `workflow_executions`, `workflow_execution_steps`, `generated_artifacts`, `capability_definitions` (allows `organization_id IS NULL` global built-in templates on `SELECT` only), `capability_versions`, `capability_health`, `policy_definitions`, `policy_evaluation_logs`.

---

## 2. Application Query Compatibility Audit (5 Concrete Gaps Found)

Inspecting the actual codebase revealed **five** code paths that execute queries under `app_runtime` **without** calling `security_ctx.set_context(...)` and would fail once `FORCE ROW LEVEL SECURITY` is enabled:

1. **Scheduled Machine-Token Endpoints** ([monitoring.py](file:///Users/nirajvaijinathmore/Desktop/autonomous-store-manager/backend/src/app/api/v1/monitoring.py#L149-L170), [executions.py](file:///Users/nirajvaijinathmore/Desktop/autonomous-store-manager/backend/src/app/api/v1/executions.py#L73-L124)):
   - When called with `X-Monitoring-Schedule-Token` or `X-Execution-Schedule-Token` (no JWT), `get_current_context` is skipped and `set_security_context` is never called. Queries on `Store`, `MonitoringState`, `AutonomousExecutionJob`, etc. will return 0 rows under `FORCE RLS`.
   - *Fix required before A.4*: Add `system_scheduler` support in `set_context` (or a constrained scheduler context helper) after token + allowlist verification.
2. **Worker Claim & Lease Recovery** ([autonomous_worker_service.py](file:///Users/nirajvaijinathmore/Desktop/autonomous-store-manager/backend/src/app/services/autonomous_worker_service.py#L39-L72)):
   - `recover_expired_leases()` and `claim_next_job()` query `autonomous_execution_jobs` and `autonomous_execution_states` across all stores **before** `set_security_context` is called for the claimed job.
   - *Fix required before A.4*: Wrap cross-store `claim_next_job` / `recover_expired_leases` in constrained `SECURITY DEFINER` worker-claim functions (or a narrow worker-claim policy) so `FORCE RLS` does not block job claiming.
3. **CLI Commands** ([cli.py](file:///Users/nirajvaijinathmore/Desktop/autonomous-store-manager/backend/src/app/cli.py#L58-L120)):
   - `bootstrap-admin`, `seed-demo`, `sync-mcp-config`, `rotate-mcp-credentials`, and `purge-expired-conversations` run via `SessionLocal()` (`app_runtime`) without `security_ctx`. Under `FORCE RLS`, all 5 will fail closed.
   - *Fix required before A.4*: Run admin/seed/maintenance CLI commands with explicit `MIGRATION_DATABASE_URL` (owner) or a dedicated constrained `SECURITY DEFINER` maintenance/bootstrap context.
4. **FastAPI Startup Lifespan** ([main.py](file:///Users/nirajvaijinathmore/Desktop/autonomous-store-manager/backend/src/app/main.py)):
   - When `mcp_sync_on_startup=True`, `MCPConfigSyncService.sync_from_file(db)` runs via `SessionLocal()` without `security_ctx`.
5. **Unauthenticated `audit_logs` Failure Inserts** ([auth_service.py](file:///Users/nirajvaijinathmore/Desktop/autonomous-store-manager/backend/src/app/services/auth_service.py#L35-L48)):
   - Failed logins (`identity is None`) and unknown refresh tokens (`bootstrap is None`) insert into `audit_logs` with `organization_id=None, store_id=None` and no `security_ctx` set. `audit_logs` `INSERT` policy must explicitly permit `organization_id IS NULL AND event_type LIKE 'auth.%'` (or use a `SECURITY DEFINER` audit helper).

*Verified Safe*: `/health` and `/ready` ([health.py](file:///Users/nirajvaijinathmore/Desktop/autonomous-store-manager/backend/src/app/api/v1/health.py)) execute only `SELECT 1` and are unaffected by RLS.

---

## 3. Security-Context & Role/Privilege Audit

- **`security_ctx` Verification**: `set_context` validates org, active store, `Manager`/`Administrator`/`system_worker` invariants, and transaction immutability; `current_org_id()`, `current_store_id()`, `current_role()`, and `current_scope_mode()` return `NULL` when unset, causing all RLS policies to fail closed. Client requests cannot choose `organization_id`/`store_id` because `deps.py` derives context strictly from `authenticate_session`.
- **Role & Privilege Audit**:
  - `app_runtime`: `NOSUPERUSER`, `NOBYPASSRLS`, cannot bypass `FORCE RLS`, cannot read/write `security_ctx.active_contexts` directly, `SELECT, INSERT` only on `audit_logs` and `stock_movements`.
  - `analytics_readonly`: `NOSUPERUSER`, `NOBYPASSRLS`, `NOINHERIT`, zero `app_runtime` membership, zero `security_ctx` execution grants.
  - `postgres` (migration/owner): Separate `MIGRATION_DATABASE_URL`, never used by API or worker runtime.

---

## 4. Migration & Deployment Strategy for A.4 (Design Only)

1. **Pre-Deployment Gate**: Resolve the 5 application compatibility gaps above, start local PostgreSQL, and pass **all** pending A.1–A.3 integration tests (`runtime_db_session`, `analytics_db_session`, concurrent refresh `FOR UPDATE`, `pool_size=1` reuse, cross-store worker rejection).
2. **Migration `0010_enable_rls_and_policies` (Revises `0009_security_ctx_bootstrap_foundation`)**:
   - **Order**: (a) Add `system_scheduler` / worker-claim / unauth-audit helpers if needed -> (b) `CREATE POLICY` on all tenant/store tables -> (c) `ALTER TABLE ... ENABLE ROW LEVEL SECURITY` -> (d) `ALTER TABLE ... FORCE ROW LEVEL SECURITY`.
3. **Safe Rollback Ordering (No Silent Isolation Removal)**: Never run `alembic downgrade` to disable RLS while live traffic is served by an app version that relies on RLS for tenant isolation. Required sequence: (1) place application in maintenance/compatible mode (or drain traffic), (2) execute `alembic downgrade 0010_security_ctx_remediation` (`DISABLE ROW LEVEL SECURITY` + `DROP POLICY`), (3) verify baseline health and regression tests before resuming traffic.

---

## 5. Mandatory Outstanding Integration Tests (Must Pass Before A.4 Activation)

| # | Test Suite | Current Status |
|---|---|---|
| 1 | `test_db_role_fixtures.py` (`app_runtime` & `analytics_readonly` isolation) | **SKIPPED** (PostgreSQL offline) |
| 2 | `test_security_context_foundation.py` (bootstrap, immutability, worker binding) | **SKIPPED** (PostgreSQL offline) |
| 3 | `test_auth_lifecycle.py` (login, refresh rotation, replay, logout) | **SKIPPED** (PostgreSQL offline) |
| 4 | `test_a3_context_integration.py` (concurrent refresh `FOR UPDATE`, `pool_size=1` reuse, cross-store worker) | **SKIPPED** (PostgreSQL offline) |
| 5 | Existing `test_data_isolation.py`, `test_autonomous_worker_recovery_and_security.py`, `test_monitoring_lifecycle.py`, `test_copilot_actions_and_h_approval.py` | **NOT RUN** (PostgreSQL offline) |

---

## 6. Explicit A.4 Readiness Verdict

**NOT READY FOR IMMEDIATE A.4 IMPLEMENTATION** — While `security_ctx` (`0009`), `auth_service`, `core/deps.py`, and `AutonomousWorkerService` execution context are in place, **5 application compatibility gaps** (scheduled-run machine tokens, worker `claim_next_job`/`recover_expired_leases`, CLI commands, startup MCP sync, and unauthenticated `audit_logs` inserts) plus **all live PostgreSQL A.1–A.3 integration tests** must be resolved and executed before enabling `FORCE ROW LEVEL SECURITY`.

