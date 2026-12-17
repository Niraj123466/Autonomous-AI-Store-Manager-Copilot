# Phase 1: Tenant Isolation, PostgreSQL RLS & Dynamic SQL Design

> **Phase**: Phase 1 — Design & Planning Only (Zero Code or DB Modifications)
> **Status**: Corrected Design for Review (incorporates Phase 1 Design Review Corrections)

---

## 1. Current Isolation Baseline vs. Target Architecture

### 1.1 Verified Current Implementation
- **Composite Foreign Keys**: `stores(organization_id, id)` is referenced by composite FKs across `users`, `policy_records`, `mcp_servers`, `conversations`, `h_approval_requests`, `action_proposals`, `monitoring_*`, `autonomous_execution_*`, `simulated_notifications`, and `store_memories`. Operational tables (`skus`, `warehouses`, `inventory_balances`, etc.) enforce `(store_id, ...)` composite FKs.
- **Application-Layer RBAC (`backend/src/app/core/deps.py`)**: `get_current_context` loads `User` + `UserSession` from PostgreSQL; `require_store_access` and `require_store_scope` enforce Manager `store_id` isolation and Administrator `organization_id` isolation.
- **DB Roles (`backend/src/app/core/config.py`, `0001`, `0002`, `0008`)**:
  - `migration_database_url` (`postgres` / owner): runs Alembic migrations.
  - `database_url` (`app_runtime`): used by both FastAPI and `AutonomousWorkerService`, with `SELECT, INSERT, UPDATE, DELETE` on operational tables and `SELECT, INSERT` only on `audit_logs` and `stock_movements`.
- **Verified Gaps**:
  - **Zero PostgreSQL RLS**: No `ENABLE ROW LEVEL SECURITY` or `CREATE POLICY` exists in any migration.
  - **No `analytics_readonly` role**: No isolated read-only role or curated analytics schema exists for NL-to-SQL.
  - **MCP Store Context**: `mcp_servers` has no `tenant_context_mode` contract; org-wide MCP tools rely on LLM-supplied arguments.

### 1.2 Target Multi-Layer Isolation Architecture

```mermaid
flowchart TB
    Req["API Request / Copilot / Worker"] --> Auth["1. Trusted Identity & Scope\n(AuthenticatedContext / Claimed Job)"]
    Auth --> App["2. Application RBAC & Policy\n(require_store_scope / PolicyEngine)"]
    App --> MCP["3. MCP Hybrid Context Contract\n(Fail-Closed if 'unconfigured')"]
    App --> SQLVal["4. Dynamic SQL AST Validator\n(sqlglot: Single SELECT, Allowlist, LIMIT)"]
    App --> CtxSet["5. Trusted DB Context Setter\n(app_runtime calls security_ctx.set_context)"]
    CtxSet --> RoleSwitch["6. NL-to-SQL Role Drop\n(SET LOCAL ROLE analytics_readonly)"]
    SQLVal --> RoleSwitch
    RoleSwitch --> RLS["7. PostgreSQL FORCE RLS\n(Reads security_ctx.active_contexts)"]
```

---

## 2. Critical RLS Trusted-Context Redesign

### 2.1 Why Raw `SET LOCAL` / `set_config()` Is Insufficient
In PostgreSQL, **any database role** can execute `SELECT set_config('app.current_store_id', '<other-uuid>', true)` or `SET LOCAL app.current_store_id = '...'` inside its session—there is no `REVOKE` mechanism on custom GUC variables. Relying solely on `current_setting('app.current_store_id')` means:
- Any SQL injection or AST-validator bypass could forge `app.current_store_id` or `app.current_role = 'Administrator'`.
- `sqlglot` blocking `set_config()` is a useful **application-layer** filter, but it is **not** a database-layer security boundary.

### 2.2 Database-Verified, Transaction-Bound Trusted Context (`security_ctx`)

To make context forgery impossible at the PostgreSQL layer—even if an attacker could run arbitrary `SELECT` SQL under `analytics_readonly`—RLS **never** trusts custom GUCs (`app.*`). Instead, context is stored in a **private, transaction-bound table** managed exclusively by `SECURITY DEFINER` functions owned by `postgres` (the migrator/owner role):

1. **Private Context Table (`security_ctx.active_contexts`)**:
   - Schema `security_ctx` is owned by `postgres` (migrator).
   - Columns: `(backend_pid INTEGER, txid XID8, organization_id UUID, store_id UUID, actor_role TEXT, scope_mode TEXT, established_at TIMESTAMPTZ)`, `PRIMARY KEY (backend_pid, txid)`.
   - **Zero** `SELECT`, `INSERT`, `UPDATE`, or `DELETE` privileges are granted to `app_runtime` or `analytics_readonly`.
2. **Trusted Context Setter (`security_ctx.set_context(...)`) — Validated & Immutable**:
   - Signature: `security_ctx.set_context(p_organization_id uuid, p_store_id uuid, p_actor_role text, p_scope_mode text, p_actor_user_id uuid DEFAULT NULL, p_job_id uuid DEFAULT NULL)`.
   - Defined as `SECURITY DEFINER` (owned by `postgres`) with `SET search_path = security_ctx, public, pg_catalog`.
   - `REVOKE ALL ON FUNCTION security_ctx.set_context(...) FROM PUBLIC;`
   - `GRANT EXECUTE ON FUNCTION security_ctx.set_context(...) TO app_runtime;`
   - **Explicitly NOT granted to `analytics_readonly`**.
   - **Database-level relational validation** (fails closed with an exception if any check fails):
     - `p_organization_id` must exist in `organizations`.
     - If `p_store_id IS NOT NULL`: `EXISTS (SELECT 1 FROM stores WHERE id = p_store_id AND organization_id = p_organization_id)` (store belongs to supplied org).
     - If `p_actor_role = 'Manager'`: requires `p_scope_mode = 'store'`, `p_store_id IS NOT NULL`, `p_actor_user_id IS NOT NULL`, and `EXISTS (SELECT 1 FROM users WHERE id = p_actor_user_id AND organization_id = p_organization_id AND store_id = p_store_id AND role = 'Manager' AND is_active = true)`.
     - If `p_actor_role = 'Administrator'`: requires `p_actor_user_id IS NOT NULL` and `EXISTS (SELECT 1 FROM users WHERE id = p_actor_user_id AND organization_id = p_organization_id AND role = 'Administrator' AND is_active = true)`. If `p_scope_mode = 'org_wide'`, requires `p_store_id IS NULL`; if `p_scope_mode = 'store'`, requires `p_store_id IS NOT NULL`.
     - If `p_actor_role = 'system_worker'`: requires `p_scope_mode = 'store'`, `p_store_id IS NOT NULL`, `p_job_id IS NOT NULL`, and verifies `p_job_id` exists in `autonomous_execution_jobs` (status IN `'evaluating','executing','verifying'`) or `workflow_executions` (status IN `'running','verifying'`) with matching `(organization_id, store_id)`.
   - **Immutability within a transaction**: If a row already exists for `(pg_backend_pid(), pg_current_xact_id())`:
     - Identical parameters -> idempotent no-op.
     - Any differing parameter -> **raises exception** (`security_ctx context is immutable within a transaction`). Context cannot be changed mid-transaction.
   - **Explicit Trust Boundary**: `app_runtime` is a trusted application credential. The architecture prevents `analytics_readonly` from forging context and enforces relational invariants inside `security_ctx.set_context(...)`, but does **not** claim to protect against a fully compromised `app_runtime` credential. Authentication and authorization of the caller's JWT/session remain the responsibility of the trusted application authentication layer (`deps.py`).
3. **Trusted Context Readers (`security_ctx.current_org_id()`, `current_store_id()`, `current_role()`, `current_scope_mode()`)**:
   - `STABLE SECURITY DEFINER` functions that query `security_ctx.active_contexts WHERE backend_pid = pg_backend_pid() AND txid = pg_current_xact_id()`.
   - If no row exists for the current `(pg_backend_pid(), pg_current_xact_id())`, they return `NULL`, causing all RLS policies to **fail closed** (0 rows).
   - Note: `pg_current_xact_id()` assigns a real transaction ID (`xid8`) and is strictly scoped to the active transaction.
4. **How `analytics_readonly` Executes Queries Without Context-Setting or Role-Escalation Privileges**:
   - `analytics_readonly` connects via its **own dedicated connection pool** (`session_user = analytics_readonly`, `NOBYPASSRLS`, **not** a member of `app_runtime`). Because `session_user` is `analytics_readonly`, any attempt to execute `RESET ROLE` or `SET ROLE app_runtime` is **denied by PostgreSQL**.
   - Step A (Ticket Issuance by `app_runtime`): Backend validates identity/scope, calls `SELECT security_ctx.issue_analytics_ticket(org_id, store_id, actor_role, scope_mode, actor_user_id)` (`SECURITY DEFINER`, granted **only** to `app_runtime`), which validates all org/store/user invariants and inserts a single-use, 30-second-TTL CSPRNG `ticket_id` into `security_ctx.analytics_tickets`.
   - Step B (Ticket Claim by `analytics_readonly`): On the `analytics_readonly` connection, backend opens a transaction, sets `SET LOCAL statement_timeout = '5000ms'`, and calls `SELECT security_ctx.claim_analytics_ticket(:ticket_id)` (`SECURITY DEFINER`, granted to `analytics_readonly`), which atomically consumes the single-use ticket (`DELETE ... RETURNING`) and binds `(pg_backend_pid(), pg_current_xact_id())` in `security_ctx.active_contexts`.
   - Step C (Execution): The AST-validated `SELECT` SQL executes as `analytics_readonly`. `analytics_readonly` has **zero** privilege to call `security_ctx.set_context(...)` or `issue_analytics_ticket(...)`, **zero** access to `security_ctx.active_contexts` or `analytics_tickets`, **zero** ability to `SET ROLE app_runtime`, and **zero** ability to alter RLS via `set_config('app.*', ...)`.

### 2.3 Connection Pooling, Background Workers & Context Table Cleanup
- **Connection Pooling & PID Reuse**: Because every context row in `security_ctx.active_contexts` is keyed by `(backend_pid INTEGER, txid XID8)` using PostgreSQL's 64-bit non-wrapping `pg_current_xact_id()`, a subsequent transaction on the same pooled connection—or even a reused OS `backend_pid` after a crash/disconnect—receives a strictly newer `txid` and **cannot** inherit or collide with any prior transaction's context. SQLAlchemy `reset_on_return="rollback"` guarantees no open transaction leaks across requests.
- **Safe, Bounded Context Table Cleanup**:
  - **Active-transaction protection**: Stale rows are identified **strictly** via `WHERE txid < pg_snapshot_xmin(pg_current_snapshot())`. Because `pg_snapshot_xmin()` returns the oldest transaction ID still active or potentially active in the cluster, **no context record belonging to any active transaction can ever be deleted**.
  - **Bounded execution**: `security_ctx.cleanup_stale_contexts(p_batch_limit INTEGER DEFAULT 1000)` deletes in bounded batches (`DELETE FROM security_ctx.active_contexts WHERE ctid IN (SELECT ctid FROM security_ctx.active_contexts WHERE txid < pg_snapshot_xmin(pg_current_snapshot()) LIMIT p_batch_limit)`).
  - **Schedule & monitoring**: Invoked opportunistically (e.g., on worker tick or every Nth connection) or via a lightweight scheduled maintenance job; table size is monitored (`SELECT count(*) FROM security_ctx.active_contexts`) to alert if stale rows accumulate.
- **Background Workers (`AutonomousWorkerService`)**:
  - Claims the next eligible job in a narrow claim transaction (using a scoped worker claim policy on `autonomous_execution_jobs` / `workflow_executions` that permits reading/claiming `queued` jobs), commits the claim, and then opens a **dedicated execution transaction** calling `security_ctx.set_context(job.organization_id, job.store_id, 'system_worker', 'store', NULL, job.id)`.

---

## 3. Administrator Organization-Wide vs. Manager Store-Scoped Analytics

| Actor & Request | Backend-Authorized Context | RLS Behavior |
|---|---|---|
| **Manager** (any query) | `actor_role = 'Manager'`, `scope_mode = 'store'`, `store_id = ctx.store_id` | Restricted strictly to `organization_id = ctx.organization_id AND store_id = ctx.store_id`. |
| **Administrator** (store selected) | `actor_role = 'Administrator'`, `scope_mode = 'store'`, `store_id = selected_store_id` (verified in `ctx.organization_id`) | Restricted to `organization_id = ctx.organization_id AND store_id = selected_store_id`. |
| **Administrator** (explicit org-wide analytics) | `actor_role = 'Administrator'`, `scope_mode = 'org_wide'`, `store_id = NULL` | Allowed across all stores where `organization_id = ctx.organization_id`. |
| **Omitted `store_id` without explicit `org_wide` auth** | **Fail Closed** (`400`/`403` in API; `security_ctx.set_context` rejects `scope_mode = 'store'` with `NULL` `store_id`) | Omitting `store_id` **never** automatically grants org-wide access. |

**Preventing the LLM from Choosing/Expanding Scope**:
- The LLM never receives a tool parameter to set `organization_id`, `scope_mode`, or an arbitrary `store_id` outside the caller's authorized scope.
- `scope_mode` and `store_id` are resolved deterministically from `AuthenticatedContext` + explicit endpoint/intent authorization **before** the LLM is invoked.
- Even if a prompt tricks the LLM into emitting `WHERE store_id = '<other_store>'` or `OR 1=1`, PostgreSQL RLS filters out all rows outside `security_ctx.current_org_id()` / `security_ctx.current_store_id()`.

---

## 4. Curated Analytics Views & `security_invoker` Permission Strategy

### 4.1 The `security_invoker` Permission Trade-Off
In PostgreSQL 15+:
- With `WITH (security_invoker = false)` (default), views run with the **view owner's** (`postgres`) privileges, which would bypass RLS on underlying `public.*` tables unless `FORCE ROW LEVEL SECURITY` is set *and* the view owner is `NOBYPASSRLS`.
- With `WITH (security_invoker = true)`, PostgreSQL checks permissions and evaluates RLS on underlying `public.*` tables using the **invoking role** (`analytics_readonly`).

### 4.2 Least-Privilege Column-Level Grants + `security_invoker = true`
To expose curated `analytics.*` views **without** granting unrestricted access to base tables:
1. Create all views in `analytics` schema with `WITH (security_invoker = true)`.
2. `REVOKE ALL ON ALL TABLES IN SCHEMA public FROM analytics_readonly;`
3. Grant `analytics_readonly` **column-level `SELECT (col1, col2, ...)`** on **only** the specific non-sensitive tables and columns referenced by `analytics.v_*` views (e.g., `stores(id, organization_id, code, name, timezone)`, `skus(id, store_id, sku_code, name, category, unit_price, reorder_level)`, `sales_records`, `pos_transactions`, `pos_transaction_items`, `inventory_balances`, `purchase_orders`, `operational_tasks`, `monitoring_findings`).
4. **Zero grants** (not even `SELECT` on a single column) are ever given to `analytics_readonly` on `users`, `user_sessions`, `refresh_tokens`, `mcp_servers`, `mcp_tools`, `audit_logs`, `h_approval_requests`, `action_proposals`, or `store_memories`.
5. Underlying base tables have `ENABLE` + `FORCE ROW LEVEL SECURITY`, so `analytics_readonly` can **only** see rows matching `security_ctx` for the authorized org/store.

---

## 5. PostgreSQL Roles, `FORCE ROW LEVEL SECURITY` & Table Coverage

| Role | Purpose | `BYPASSRLS`? | Privileges |
|---|---|---|---|
| `postgres` (migrator) | Alembic migrations (`0001`–`0014`) | Yes (or owner) | Full DDL/DML; **never** used by API or worker runtime. |
| `app_runtime` | FastAPI & `AutonomousWorkerService` | **No** (`NOBYPASSRLS`) | DML on `public.*` (`SELECT, INSERT` only on `audit_logs`, `stock_movements`; no `DELETE` on `activity_versions`); `EXECUTE` on `security_ctx.authenticate_*`, `set_context`, `issue_analytics_ticket`. |
| `analytics_readonly` | Dedicated NL-to-SQL pool (`LOGIN`, `NOBYPASSRLS`) | **No** (`NOBYPASSRLS`) | `USAGE` on `analytics`; `SELECT` on `analytics.v_*`; column-level `SELECT` on safe base columns only; `EXECUTE` on `claim_analytics_ticket` only. Zero `app_runtime` membership; cannot `SET ROLE app_runtime`. |

- **`FORCE ROW LEVEL SECURITY` (Post-Context Tables)**: Applied to `users` (direct queries), `stores`, and all tenant/store tables (`policy_records`, `mcp_servers`, `mcp_tools`, `conversations`, `h_approval_requests`, `action_proposals`, `monitoring_*`, `autonomous_execution_*`, `simulated_notifications`, `store_memories`, `audit_logs`, all 16 simulated operational tables, and all 6 new Phase 1 tables).
- **Authentication Bootstrap & Pre-Context Access**:
  - Because `users` has `FORCE ROW LEVEL SECURITY`, `get_current_context` (and login/refresh) **cannot** query `users` directly before `security_ctx.set_context(...)` is called.
  - Instead, authentication uses **constrained `SECURITY DEFINER` bootstrap functions** owned by `postgres` (`REVOKE ALL FROM PUBLIC`, `GRANT EXECUTE TO app_runtime`, **never** granted to `analytics_readonly`):
    - `security_ctx.authenticate_session(p_session_id uuid, p_user_id uuid)`: Verifies `user_sessions.id = p_session_id AND user_sessions.user_id = p_user_id AND revoked_at IS NULL AND expires_at > now() AND users.is_active = true`. Returns **only** `(user_id, organization_id, store_id, role, session_expires_at)`—never `password_hash`, `preferences_json`, or other users.
    - `security_ctx.authenticate_login(p_email text)` / `security_ctx.authenticate_refresh_token(p_token_hash text)`: Exact-match lookup returning only minimum auth verification fields (`user_id`, `organization_id`, `store_id`, `role`, `password_hash` for login, `is_active`).
  - **Anti-enumeration & no broad bypass**: `app_runtime` still receives **0 rows** on any direct `SELECT` from `users` before `security_ctx.set_context(...)` is called; bootstrap functions require an exact signed-JWT `(session_id, user_id)`, exact `email`, or exact SHA-256 `token_hash` and never return multi-row or cross-tenant listings.
  - **Pre-context vs. Post-context Table Summary**:
    - **Pre-context (exempt or bootstrap-only)**: `organizations` (org code lookup), `user_sessions` & `refresh_tokens` (exempt from RLS, queried by exact ID/hash), and `users` (**only** via `security_ctx.authenticate_*` `SECURITY DEFINER` functions, never direct `SELECT`).
    - **Post-context (`FORCE ROW LEVEL SECURITY`)**: `users` (direct queries), `stores`, and all 40+ tenant/store operational, governance, and Phase 1 tables.

---

## 6. MCP Store-Context Hybrid Contract (Fail-Closed)

Existing and new `mcp_servers` rows **must not** silently default to `'validated_argument'`:
- `mcp_servers.tenant_context_mode` defaults to `'unconfigured'` (`CHECK IN ('unconfigured', 'header_injection', 'validated_argument', 'store_bound_server')`).
- **Fail-Closed Rule**: Any tool invocation targeting an MCP server with `tenant_context_mode = 'unconfigured'` is **rejected** (`403` / `CopilotForbiddenError` + `audit_logs` event `mcp.tenant_context_unconfigured`) until an Administrator explicitly configures one of the three active modes:
  1. `header_injection`: Platform overwrites `X-Organization-Id` and `X-Store-Id` HTTP headers from trusted `AuthenticatedContext` / claimed job.
  2. `validated_argument`: Platform inspects tool arguments; if the LLM or caller supplies a conflicting `store_id` or `organization_id`, the call is **rejected** (not silently overwritten) and logged as `authz.denied` / `mcp.context_conflict`. If omitted, platform injects the trusted `store_id`/`organization_id` when required by schema.
  3. `store_bound_server`: `mcp_servers.store_id` must be non-NULL and strictly equal to the caller's `store_id`.

---

## 7. Dynamic SQL (NL-to-SQL) Guardrails

Every NL-to-SQL query passes **both** application-layer `sqlglot` AST validation (`read="postgres"`) and database-layer `analytics_readonly` + `security_ctx` + `FORCE ROW LEVEL SECURITY`:
- Single `SELECT` / `UNION` of `SELECT`s only; rejects DML, DDL, `SET`, `INTO`, `FOR UPDATE`, `;` multi-statements.
- Table allowlist: `analytics.v_*` views only; rejects `pg_catalog`, `information_schema`, `security_ctx`, and `public.*`.
- Function blocklist: `set_config`, `pg_sleep`, `pg_read_file`, `dblink*`, `lo_*`, `query_to_xml`, `current_setting`.
- Execution bounds: `SET LOCAL statement_timeout = '5000ms'`, `SET LOCAL lock_timeout = '1000ms'`, AST-enforced `LIMIT <= 200`.

---

## 8. Assumptions, Open Questions, Risks & Decisions Requiring Review

- **Assumptions**: PostgreSQL 15+ is used (`security_invoker = true`, `xid8` / `pg_current_xact_id()`).
- **Open Questions**: None remaining on trusted-context establishment or admin org-wide analytics.
- **Risks**: Granting column-level `SELECT` on base tables to `analytics_readonly` requires careful maintenance when adding columns to `analytics.v_*` views; mitigated by explicit migration checklists in `0012`.
- **Decisions Requiring Review**: Approve `security_ctx.active_contexts` + `SET LOCAL ROLE analytics_readonly` + `security_invoker = true` column-level grant model.
