# Phase 1: Incremental Alembic Migration & Rollback Plan

> **Phase**: Phase 1 — Design & Planning Only (Zero Migrations Created or Executed)
> **Status**: Proposed Plan for Review
> **Current Head**: `0008_runtime_grants` (linear chain `0001` -> `0008`)

---

## 1. Migration Strategy Principles

1. **Additive First**: All Phase 1/2 migrations (`0009`–`0013`) are strictly additive—no existing tables, columns, constraints, or demo/production rows are modified or deleted.
2. **Zero-Downtime Coexistence**: Old application code (`v1`) can safely run against the database after `0009`, `0010`, and `0011` are applied, because existing tables retain all columns and constraints (MCP servers default to `'unconfigured'` and fail closed until configured).
3. **Privilege Separation for Role Provisioning**: `0011_analytics_role_and_grants` runs exclusively via `migration_database_url` (elevated DBA/owner role with `CREATEROLE` or pre-provisioned role verification). Normal `app_runtime` credentials have `NOCREATEROLE` and cannot create or alter database roles or grants.
4. **Deferred Constraint Relaxation**: Dropping `ck_monitoring_findings_activity_id` and `ck_auto_exec_jobs_activity` is deferred to `0014` (after parity testing in a later phase).

---

## 2. Proposed Migration Sequence

```mermaid
flowchart LR
    M08["0008_runtime_grants\n(Current Head)"] --> M09["0009_dynamic_activity_workflow_schema\n(6 New Tables + Trigger + Grants)"]
    M09 --> M10["0010_extend_governance_tables\n(Nullable FKs & MCP Context Mode)"]
    M10 --> M11["0011_analytics_role_and_grants\n(Elevated Role & Schema Grants)"]
    M11 --> M12["0012_analytics_views_and_rls\n(security_ctx + Views + FORCE RLS)"]
    M12 --> M13["0013_seed_legacy_activity_definitions\n(Idempotent 10 MON/AUT Seed)"]
    M13 -.->|"Deferred until Parity Verified"| M14["0014_relax_legacy_check_constraints\n(Drop MON/AUT CHECKs)"]
```

### Migration `0009_dynamic_activity_workflow_schema`
- **Revises**: `0008_runtime_grants`
- **Exact Schema Changes**:
  - Create `activity_definitions`, `activity_versions`, `workflow_definitions`, `workflow_executions`, `workflow_execution_steps`, `generated_artifacts` with all composite `(organization_id, store_id)` FKs, `CHECK` constraints, and indexes.
  - Create `prevent_published_version_mutation()` trigger on `activity_versions` (`BEFORE UPDATE OR DELETE`, blocking any update or delete when `OLD.version_status = 'published'`).
  - `GRANT SELECT, INSERT, UPDATE, DELETE` on `activity_definitions`, `workflow_definitions`, `workflow_executions`, `workflow_execution_steps`, `generated_artifacts` to `app_runtime`, and **`GRANT SELECT, INSERT, UPDATE` (no `DELETE`)** on `activity_versions` to `app_runtime`.
- **Backward Compatible?**: **Yes** (purely additive; existing tables untouched).
- **Data Backfill**: None.
- **Locking / Downtime Risk**: **None** (creating new tables acquires no locks on existing tables).
- **Rollback Procedure**: `alembic downgrade 0008_runtime_grants` — revokes grants, drops trigger/function, drops the 6 new tables in reverse dependency order.
- **Verification**: Inspect `\dt` for 47 tables total, verify `app_runtime` grants, test `activity_versions` immutability trigger.

### Migration `0010_extend_governance_tables`
- **Revises**: `0009_dynamic_activity_workflow_schema`
- **Exact Schema Changes**:
  - `h_approval_requests`: Add nullable `workflow_execution_step_id UUID NULL` with FK `workflow_execution_steps.id ON DELETE RESTRICT` + partial index where `NOT NULL`.
  - `mcp_servers`: Add `tenant_context_mode VARCHAR(32) NOT NULL SERVER DEFAULT 'unconfigured'` with `CHECK (tenant_context_mode IN ('unconfigured', 'header_injection', 'validated_argument', 'store_bound_server'))`.
- **Backward Compatible?**: **Yes** (new column on `h_approval_requests` is nullable; `mcp_servers.tenant_context_mode` defaults to `'unconfigured'`, which fails closed on new MCP execution paths until explicitly configured by an Administrator).
- **Data Backfill**: None automatic. Existing `mcp_servers` rows remain `'unconfigured'` until explicitly reviewed and set to `'header_injection'`, `'validated_argument'`, or `'store_bound_server'`.
- **Locking / Downtime Risk**: **Minimal** (PostgreSQL 11+ `ADD COLUMN ... DEFAULT` is metadata-only without table rewrite; brief `ACCESS EXCLUSIVE` lock).
- **Rollback Procedure**: `alembic downgrade 0009_dynamic_activity_workflow_schema` — drops `tenant_context_mode` and `workflow_execution_step_id`.
- **Verification**: Verify existing `HApprovalService` and `MCPServerService` integration tests pass, and verify `'unconfigured'` MCP servers fail closed on execution.

### Migration `0011_analytics_role_and_grants`
- **Revises**: `0010_extend_governance_tables`
- **Required Privileges**: Must execute using `migration_database_url` (elevated DBA/owner role). `app_runtime` credentials lack `CREATEROLE` and schema/privilege-grant authority and cannot run this migration.
- **Exact Schema Changes**:
  - Verify pre-provisioned `analytics_readonly` (`NOLOGIN` or restricted `LOGIN`, `NOBYPASSRLS`) role exists (or create if `CREATEROLE` is held by migrator; fail fast if missing and cannot create, matching `0001` `app_runtime` pattern).
  - Create `analytics` schema and `security_ctx` schema (owned by `postgres`/migrator).
  - Grant `USAGE ON SCHEMA analytics TO analytics_readonly` and `REVOKE ALL ON SCHEMA public FROM analytics_readonly` (only column-level `SELECT` on specific non-sensitive base tables is granted in `0012` for `security_invoker = true` views).
  - Grant `analytics_readonly` membership (`NOINHERIT`) to `app_runtime` for transaction-scoped role switching, while revoking `EXECUTE` on `security_ctx` setter functions from `analytics_readonly`.
- **Backward Compatible?**: **Yes** (purely additive roles and empty schemas).
- **Locking / Downtime Risk**: **None**.
- **Rollback Procedure**: `alembic downgrade 0010_extend_governance_tables` — revokes grants and drops empty `analytics` and `security_ctx` schemas.
- **Verification**: Verify `analytics_readonly` has `NOBYPASSRLS` and zero write/DDL privileges.

### Migration `0012_analytics_views_and_rls`
- **Revises**: `0011_analytics_role_and_grants`
- **Exact Schema Changes**:
  - Create `security_ctx.active_contexts` private table (48th table; zero grants to `app_runtime` or `analytics_readonly`), `SECURITY DEFINER` bootstrap functions (`authenticate_session`, `authenticate_login`, `authenticate_refresh_token`), context setter/reader functions (`security_ctx.set_context(...)` granted **only** to `app_runtime`, `REVOKE ALL` from `PUBLIC` and `analytics_readonly`), and `cleanup_stale_contexts`.
  - Create 7 curated `analytics.v_*` views (`WITH (security_invoker = true)`, counted separately from the 48 tables) over non-sensitive operational tables (`v_daily_sales`, `v_inventory_health`, `v_sku_catalog`, `v_purchase_orders`, `v_shift_coverage`, `v_operational_tasks`, `v_monitoring_findings`).
  - Grant column-level `SELECT (safe_cols)` on those specific base tables + `SELECT` on `analytics.v_*` to `analytics_readonly` (never on `users`, `user_sessions`, `refresh_tokens`, `mcp_servers`, `audit_logs`).
  - Enable + `FORCE ROW LEVEL SECURITY` and create `CREATE POLICY` rules on `users`, `stores`, and all tenant/store tables reading exclusively from `security_ctx` verified context.
- **Backward Compatible?**: **Conditional** — application code **must** use `security_ctx.authenticate_*` and `security_ctx.set_context(...)` before querying RLS-protected tables, otherwise RLS fails closed (0 rows). Follow the 6-step deployment sequence in Section 3.
- **Data Backfill**: None.
- **Locking / Downtime Risk**: **Low-Medium** (`ALTER TABLE ... ENABLE ROW LEVEL SECURITY` takes a brief `ACCESS EXCLUSIVE` lock per table). Run during low-traffic window.
- **Rollback Procedure**: Follow Section 3.2 rollback ordering (disable dynamic analytics -> safe app state -> `alembic downgrade 0011_analytics_role_and_grants` — drops `CREATE POLICY` rules, executes `DISABLE ROW LEVEL SECURITY`, drops `analytics.v_*` views, revokes column-level grants, drops `security_ctx` functions/table).
- **Verification**: Verify 48 tables + 7 `analytics.v_*` views; run adversarial RLS and context-forgery tests as `app_runtime` and `analytics_readonly`.

### Migration `0013_seed_legacy_activity_definitions`
- **Revises**: `0012_analytics_views_and_rls`
- **Exact Schema Changes**: Data-only idempotent `INSERT ... ON CONFLICT DO NOTHING` seeding **only** the 10 verified implemented activities (`MON-01`, `MON-05`, `MON-07`, `MON-09`, `MON-10`, `AUT-11`, `AUT-12`, `AUT-13`, `AUT-22`, `AUT-30`) into `activity_definitions` and `activity_versions` for existing organizations. No placeholder definitions are created.
- **Backward Compatible?**: **Yes**.
- **Rollback Procedure**: Delete seeded rows where `creation_source = 'system_seed'` (if no `workflow_executions` reference them).

### Migration `0014_relax_legacy_check_constraints` *(Deferred — Phase 3/4)*
- **Revises**: `0013_seed_legacy_activity_definitions`
- **Exact Schema Changes**: Drop `ck_monitoring_findings_activity_id` and `ck_auto_exec_jobs_activity` (or replace with non-empty string checks) **only after** legacy parity tests pass.
- **Rollback Procedure**: Re-add `CHECK` constraints (only valid if no non-legacy codes were written).

---

## 3. RLS Deployment, Rollback & Mid-Flight Failure Safety

### 3.1 Explicit Deployment Sequence for `0012_analytics_views_and_rls`
1. **Deploy context-aware application code**: Release API and worker builds that support `security_ctx.authenticate_*` and `security_ctx.set_context(...)` (guarded by `rls_context_enabled` / graceful pre-`0012` detection, with dynamic analytics **disabled**).
2. **Verify authentication bootstrap**: Confirm login, JWT validation (`get_current_context`), and token refresh succeed against the live DB.
3. **Run existing application regression tests**: Confirm 100% pass on `MON-*`, `AUT-*`, MCP, and Copilot suites before enabling RLS.
4. **Apply RLS migration (`0012_analytics_views_and_rls`)**: Execute `alembic upgrade 0012_analytics_views_and_rls` using `migration_database_url`.
5. **Execute non-superuser RLS tests**: Run `runtime_db_session` (`app_runtime`) and `analytics_db_session` (`analytics_readonly`) verification tests against the migrated schema.
6. **Enable dynamic analytics**: Turn on the NL-to-SQL / dynamic analytics feature flag **only** after all checks in Steps 1–5 pass.

### 3.2 Safe Rollback Ordering
Before disabling RLS or reverting `security_ctx` infrastructure:
1. **Disable dynamic analytics**: Immediately turn off the dynamic analytics feature flag so no NL-to-SQL queries are issued.
2. **Place application in a safe compatible state**: Ensure application instances do not require `analytics.v_*` or `security_ctx` functions (e.g., toggle `rls_context_enabled = false` or deploy v1-compatible app code).
3. **Downgrade migration**: Run `alembic downgrade 0011_analytics_role_and_grants` to disable RLS, drop `analytics.v_*` views, and drop `security_ctx.active_contexts` and functions.
4. **Verify baseline health**: Re-run health checks and `MON-*`/`AUT-*` regression tests.

### 3.3 Mid-Flight Failure Handling
- **Migration fails mid-way (`0012`)**: Alembic executes PostgreSQL DDL inside a transaction—any failure rolls back the entire `0012` migration atomically, leaving the database cleanly at `0011` with zero partial RLS policies.
- **Application deployment fails after `0012` is applied**: Old app instances without `security_ctx.set_context(...)` will fail closed (returning 0 rows on RLS-protected tables) rather than leaking cross-tenant data. Recover immediately by rolling back `0012` (Step 3.2) or completing the context-aware app rollout.

---

## 4. Assumptions, Open Questions, Risks & Decisions Requiring Review

- **Assumptions**: `migration_database_url` has elevated owner/role-provisioning privileges; `app_runtime` does not.
- **Open Questions**: None remaining on migration ordering (`0011` and `0012` are now cleanly separated).
- **Risks**: Enabling RLS in `0012` before application code calls `security_ctx.set_context(...)` will cause runtime queries to return 0 rows. Mitigated by strict deployment ordering (app context setter deployed before `0012`).
- **Decisions Requiring Review**: Approve migration sequence `0009`–`0014` and fail-closed `'unconfigured'` default for `mcp_servers.tenant_context_mode`.

