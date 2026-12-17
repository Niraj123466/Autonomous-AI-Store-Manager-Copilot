# Phase 1 Design Decisions Log

> **Phase**: Phase 1 — Design & Planning Only (Zero Code or DB Modifications)
> **Status**: Adopted Design Decisions

---

## Decision 1: Immutable Activity Version Rollback & Separated Activation History
- **Decision**: Published `activity_versions` rows are permanently immutable (`version_status` is `'draft' | 'published' | 'archived'` only). Rolling back updates `activity_definitions.active_version_id` to a previously published version, preserves all original version rows intact, records the rollback in append-only `audit_logs`, and creates a new version (`v3`) on any subsequent edit.
- **Rationale**: Separates version lifecycle from activation history, guarantees auditability of every published rule, and prevents silent mutation of historical versions.
- **Security Implications**: Database `BEFORE UPDATE` trigger blocks any spec/tier mutation on `'published'` rows; rollback history cannot be erased due to `audit_logs` append-only enforcement.
- **Impact on Existing Architecture**: Additive to Phase 1 schema (`activity_definitions`, `activity_versions`, `audit_logs`).

## Decision 2: Split Analytics Role Provisioning & RLS/Views Migrations
- **Decision**: Separate `0011_analytics_role_and_grants` (elevated DBA/owner role & schema provisioning) from `0012_analytics_views_and_rls` (`security_ctx`, `analytics.v_*` views, and `FORCE ROW LEVEL SECURITY`), followed by `0013_seed_legacy_activity_definitions` and deferred `0014_relax_legacy_activity_check_constraints`.
- **Rationale**: Role creation and privilege grants require elevated database privileges (`migration_database_url`); normal `app_runtime` credentials must never hold `CREATEROLE` or privilege-grant authority.
- **Security Implications**: Enforces strict separation of duties between infrastructure/DBA migrations and runtime DML.
- **Impact on Existing Architecture**: Aligns with `0001_platform_foundation` (`app_runtime` check) and `0008_runtime_grants`.

## Decision 3: Explicit Administrator Organization-Wide Analytics Scope
- **Decision**: Authenticated `Administrator` users may run org-wide analytics (`scope_mode = 'org_wide'`, `store_id = NULL`) **only** when the backend explicitly authorizes org-wide scope. Managers remain strictly bound to `scope_mode = 'store'` and `ctx.store_id`. An omitted `store_id` never automatically grants org-wide access.
- **Rationale**: Supports multi-store executive reporting for Administrators while preventing accidental or LLM-induced scope expansion.
- **Security Implications**: Fail-closed if `scope_mode` is unset or `'store'` with `NULL` `store_id`; LLM cannot choose or override `scope_mode`, `organization_id`, or `store_id`.
- **Impact on Existing Architecture**: Extends `deps.py` scope resolution for analytics endpoints without relaxing `require_store_scope`.

## Decision 4: Hard-Blocking High-Confidence Prompt Injection in All Environments
- **Decision**: Block high-confidence prompt-injection attempts in **all** environments (including `demo`) using multi-signal structural detection, paired with `<untrusted_data>` opening/closing tag escaping, tool argument validation, server-side authorization outside the LLM, output secret/PII filtering, and `copilot.injection_blocked` audit events.
- **Rationale**: Telemetry-only mode in `demo` leaves live environments vulnerable to indirect injection; multi-signal patterns avoid false positives on benign retail prompts.
- **Security Implications**: Eliminates demo-mode injection bypass while preserving usability.
- **Impact on Existing Architecture**: Upgrades `copilot_guardrails.py` and `CopilotGraph` pre-checks.

## Decision 5: Mandatory Non-Superuser Role Fixtures for RLS Tests
- **Decision**: Add `runtime_db_session` (`app_runtime`, `NOBYPASSRLS`) and `analytics_db_session` (`SET LOCAL ROLE analytics_readonly`) fixtures in `backend/tests/conftest.py` during Phase 2.
- **Rationale**: PostgreSQL superusers (`postgres`) bypass RLS and `REVOKE`s; testing only as superuser creates false confidence.
- **Security Implications**: Verifies real RLS, column-level `SELECT`, and context-forgery rejection against actual restricted roles.
- **Impact on Existing Architecture**: Additive test fixtures in `backend/tests/conftest.py`.

## Decision 6: Database-Verified, Transaction-Bound Trusted Context (`security_ctx`) & `security_invoker` Views
- **Decision**: Replace raw `SET LOCAL app.current_*` GUCs with a private `security_ctx.active_contexts` table keyed by `(pg_backend_pid(), pg_current_xact_id())` and managed via `SECURITY DEFINER` `security_ctx.set_context(...)` (granted **only** to `app_runtime`, never `analytics_readonly`). NL-to-SQL executes via `SET LOCAL ROLE analytics_readonly` inside the `app_runtime` transaction against `WITH (security_invoker = true)` `analytics.v_*` views backed by column-level `SELECT` grants on non-sensitive base tables only.
- **Rationale**: Any PostgreSQL role can call `set_config('app.current_store_id', ...)`; raw GUCs cannot prevent context forgery at the DB layer. `security_ctx` + `SET LOCAL ROLE analytics_readonly` makes context forgery impossible even if arbitrary `SELECT` SQL were executed.
- **Security Implications**: Completely blocks GUC forgery, base-table PII/credential access (`users`, `mcp_servers`, `audit_logs`), and cross-transaction pool leakage.
- **Impact on Existing Architecture**: Requires `app_runtime` to call `security_ctx.set_context(...)` at transaction start before `0012` is applied.

## Decision 7: Seed Only the 10 Verified Legacy Activities
- **Decision**: `0013_seed_legacy_activity_definitions` seeds **only** `MON-01`, `MON-05`, `MON-07`, `MON-09`, `MON-10`, `AUT-11`, `AUT-12`, `AUT-13`, `AUT-22`, and `AUT-30`, with zero placeholder rows for unimplemented IDs, preserving `AUT-13`-before-`AUT-12` precedence and `HApprovalService` semantics.
- **Rationale**: Prevents dead/misleading catalog entries and preserves strict parity with verified v1 behavior.
- **Security Implications**: Avoids exposing unimplemented or unguarded activity stubs.
- **Impact on Existing Architecture**: Strictly additive metadata in `activity_definitions` and `activity_versions`.

## Decision 8: Fail-Closed MCP Tenant Context Configuration
- **Decision**: `mcp_servers.tenant_context_mode` defaults to `'unconfigured'` (not `'validated_argument'`). Execution fails closed until an Administrator explicitly configures `'header_injection'`, `'validated_argument'`, or `'store_bound_server'`. Conflicting LLM-supplied `store_id`s are rejected and audited (`mcp.context_conflict`).
- **Rationale**: Silently assuming `'validated_argument'` for existing servers could break or mis-scope external connectors whose contract hasn't been verified.
- **Security Implications**: Guarantees zero unverified cross-store MCP tool calls.
- **Impact on Existing Architecture**: Additive column on `mcp_servers` (`0010`) + enforcement in `CopilotToolExecutor` / Phase 2 workflow executor.

---

## Remaining Unresolved Questions
1. **Default Retention TTL for `generated_artifacts`**: Should `generated_artifacts.expires_at` default to 30 days (matching `conversation_retention_days`) or be configurable per organization in `policy_records`?

