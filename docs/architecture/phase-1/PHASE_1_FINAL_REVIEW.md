# Phase 1 Final Security & Database Design Review

> **Phase**: Phase 1 — Design & Planning Only (Zero Code, SQL, Migration, or Git Changes)
> **Status**: **Ready for Implementation Review**

---

## 1. Remaining Issues Addressed

All 7 final review items have been resolved and integrated into the Phase 1 design suite:
1. **Authentication Bootstrap & RLS**: Resolved the `FORCE ROW LEVEL SECURITY` on `users` vs. `get_current_context` dependency using constrained `SECURITY DEFINER` bootstrap functions (`security_ctx.authenticate_session`, `authenticate_login`, `authenticate_refresh_token`) with zero broad RLS bypass.
2. **Strengthened Context Setter Validation & Trust Boundary**: `security_ctx.set_context(...)` now validates org/store/user/worker relational invariants in PostgreSQL, enforces immutability within a transaction, and explicitly documents the `app_runtime` trust boundary.
3. **Activity Version Immutability**: Corrected `activity_versions.version_status` to `'draft' | 'published'` only, protected by `BEFORE UPDATE OR DELETE` trigger + `REVOKE DELETE FROM app_runtime`.
4. **Context Table Cleanup & Transaction Safety**: Defined `security_ctx.cleanup_stale_contexts` using `txid < pg_snapshot_xmin(pg_current_snapshot())` with `XID8` + `backend_pid` PID-reuse safety and bounded batching.
5. **Migration Deployment & Rollback Safety**: Added explicit 6-step RLS deployment sequence, safe rollback ordering (disable analytics first), and mid-flight failure recovery.
6. **Database Inventory Count**: Standardized across all documents: **41 baseline** -> **47** after 6 new platform tables (`0009`) -> **48** after `security_ctx.active_contexts` (`0012`), plus **7 curated `analytics.v_*` views** counted separately.
7. **Additional Security Tests**: Added 11 adversarial and lifecycle test cases (Tests 16–26) in [TESTING_AND_ACCEPTANCE_CRITERIA.md](file:///Users/nirajvaijinathmore/Desktop/autonomous-store-manager/docs/architecture/phase-1/TESTING_AND_ACCEPTANCE_CRITERIA.md), plus a dedicated `analytics_readonly` connection pool preventing `RESET ROLE` / `SET ROLE app_runtime`.

---

## 2. Final Trusted-Context Architecture

- **Pre-Context Auth Bootstrap**: `app_runtime` calls `security_ctx.authenticate_session(session_id, user_id)` (or `authenticate_login` / `authenticate_refresh_token`), which verifies live `user_sessions` and `users.is_active` inside `SECURITY DEFINER` and returns minimum identity fields `(user_id, organization_id, store_id, role, session_expires_at)`. Direct `SELECT` on `users` before context establishment returns 0 rows.
- **Post-Context Establishment (`app_runtime`)**: `app_runtime` calls `security_ctx.set_context(org_id, store_id, actor_role, scope_mode, actor_user_id, job_id)` inside the request/worker transaction. The function validates store-org ownership, Manager/Admin authorization, and `system_worker` claimed-job binding, then inserts into `security_ctx.active_contexts` keyed by `(pg_backend_pid(), pg_current_xact_id())`. Subsequent conflicting calls in the same transaction raise an exception.
- **Trust Boundary**: `app_runtime` is a trusted application credential. The design prevents `analytics_readonly` from forging context or escalating privileges, but does not claim to protect against a fully compromised `app_runtime` credential.
- **Dedicated `analytics_readonly` Pool**: `app_runtime` issues a single-use 30s CSPRNG ticket via `security_ctx.issue_analytics_ticket(...)`. The NL-to-SQL engine connects **directly as `analytics_readonly`** (`NOBYPASSRLS`, zero `app_runtime` membership), claims the ticket via `security_ctx.claim_analytics_ticket(ticket_id)`, and queries `WITH (security_invoker = true)` `analytics.v_*` views backed by column-level `SELECT` on safe base columns only. `RESET ROLE` / `SET ROLE app_runtime` is denied by PostgreSQL.

---

## 3. Final Activity-Version Lifecycle

- `activity_versions.version_status` is strictly `'draft'` or `'published'`.
- Published versions are **never** updated or deleted (`BEFORE UPDATE OR DELETE` trigger + `REVOKE DELETE FROM app_runtime`). Drafts are not physically deleted by `app_runtime`.
- Rollback updates `activity_definitions.active_version_id` to a previously published version (`v1`), preserves `v1` and `v2` untouched, logs `activity.version.rolled_back` in append-only `audit_logs`, and creates `v3` (`'draft'`) on any future edit.

---

## 4. Cleanup Strategy

- `security_ctx.cleanup_stale_contexts(p_batch_limit INTEGER DEFAULT 1000)` deletes **only** `WHERE txid < pg_snapshot_xmin(pg_current_snapshot())` in bounded batches, guaranteeing no active transaction's context is ever deleted.
- `XID8` (64-bit non-wrapping) + `backend_pid` ensures OS PID reuse never collides with stale rows. Monitored via `security_ctx.active_contexts` row count.

---

## 5. Migration, Deployment & Rollback Sequence

- **Migrations**: `0009` (6 platform tables, 47 total) -> `0010` (governance extensions, MCP `'unconfigured'` fail-closed) -> `0011` (`analytics_readonly` role & schema grants via `migration_database_url`) -> `0012` (`security_ctx.active_contexts` [48th table], `analytics.v_*` [7 views], `FORCE RLS`) -> `0013` (seed 10 verified `MON`/`AUT` activities) -> `0014` (deferred `CHECK` relaxation).
- **6-Step RLS Deployment (`0012`)**: (1) Deploy context-aware app code -> (2) Verify auth bootstrap -> (3) Run existing regression tests -> (4) Apply `0012` -> (5) Run non-superuser RLS tests -> (6) Enable dynamic analytics.
- **Rollback Ordering**: Disable dynamic analytics -> place app in safe compatible state -> `alembic downgrade 0011_analytics_role_and_grants` -> verify baseline health.

---

## 6. Security Test Coverage

26 concrete test suites in [TESTING_AND_ACCEPTANCE_CRITERIA.md](file:///Users/nirajvaijinathmore/Desktop/autonomous-store-manager/docs/architecture/phase-1/TESTING_AND_ACCEPTANCE_CRITERIA.md) executing under non-superuser `runtime_db_session` (`app_runtime`) and `analytics_db_session` (`analytics_readonly`) fixtures, covering auth bootstrap, unauthorized Manager/Admin/worker context rejection, immutable transaction context, `DELETE` prevention on published versions, active-tx cleanup safety, PID reuse, `SET ROLE app_runtime` denial, and rollback safety.

---

## 7. Remaining Unresolved Questions

1. **Default Retention TTL for `generated_artifacts`**: Should `generated_artifacts.expires_at` default to 30 days (matching `conversation_retention_days`) or be configurable per organization in `policy_records`? (Non-blocking for Phase 2 schema/RLS implementation; can default to nullable `expires_at` with 30-day policy fallback.)

---

## 8. Implementation Readiness Statement

**Yes — the Phase 1 Database & Security Foundation design is complete, internally consistent, and ready for implementation review and Phase 2 approval.**

