# Phase 1 Design Summary: Database & Security Foundation

> **Phase**: Phase 1 — Design & Planning Only (Zero Code, SQL, Migration, or Git Changes)
> **Status**: Finalized & Ready for Implementation Review

---

## 1. Executive Summary

Phase 1 defines the **database, versioning, tenant isolation, security, legacy compatibility, and testing foundation** required to evolve the Autonomous AI Store Manager into a plug-and-play supermarket operations platform across all 12+ departments—while preserving every working v1 safeguard (`HApprovalRequest`, append-only `AuditLog`, SSRF-hardened MCP registry, and `MON-*`/`AUT-*` rules).

### Key Design Outcomes
1. **Minimal Dynamic Schema (41 Baseline -> 47 Platform -> 48 Total Tables + 7 Views)**:
   - **6 New Platform Tables (`0009`)**: `activity_definitions`, `activity_versions`, `workflow_definitions`, `workflow_executions`, `workflow_execution_steps`, `generated_artifacts`.
   - **1 Security Context Table (`0012`)**: `security_ctx.active_contexts` (48th table; private to `SECURITY DEFINER` functions).
   - **7 Curated Analytics Views (`0012`)**: `analytics.v_*` (counted separately from tables).
   - **Reused/Extended**: `h_approval_requests` (nullable `workflow_execution_step_id`), `audit_logs`, `policy_records`, and `mcp_servers` (`tenant_context_mode` defaulting to `'unconfigured'`, failing closed).
2. **Immutable Activity Versioning (`draft` | `published`)**:
   - `activity_versions.version_status` is strictly `'draft'` or `'published'`. Published versions are permanently immutable (`BEFORE UPDATE OR DELETE` DB trigger + `REVOKE DELETE` from `app_runtime`).
   - Rolling back updates `activity_definitions.active_version_id` to a prior published version, records `activity.version.rolled_back` in `audit_logs`, preserves original versions, and creates a new version on future edits.
3. **Database-Verified Trusted Context, Auth Bootstrap & Dedicated `analytics_readonly` Pool**:
   - **Auth Bootstrap**: `users` has `FORCE ROW LEVEL SECURITY`; `get_current_context` / login / refresh use constrained `SECURITY DEFINER` `security_ctx.authenticate_*` functions returning minimum identity fields without broad RLS bypass.
   - **Validated, Immutable Context**: `security_ctx.set_context(...)` validates org/store/user/worker invariants at the DB layer and is immutable within a transaction. Explicit trust boundary: `app_runtime` is a trusted application credential.
   - **Dedicated `analytics_readonly` Pool**: Connects directly as `analytics_readonly` (`NOBYPASSRLS`, zero `app_runtime` membership, cannot `RESET ROLE` / `SET ROLE app_runtime`) via single-use `issue_analytics_ticket` / `claim_analytics_ticket`, querying `WITH (security_invoker = true)` views with column-level `SELECT` on safe base columns only.
   - **Safe Bounded Cleanup**: `security_ctx.cleanup_stale_contexts` deletes only `txid < pg_snapshot_xmin(pg_current_snapshot())`, never touching active transactions or colliding across recycled PIDs (`XID8`).
4. **Safe Deployment, Legacy Compatibility & 26-Suite Security Test Plan**:
   - Split migrations `0011_analytics_role_and_grants` (elevated DBA role) and `0012_analytics_views_and_rls` with a strict 6-step deployment sequence and safe rollback ordering.
   - `0013_seed_legacy_activity_definitions` seeds only the 10 verified `MON-*`/`AUT-*` activities.
   - 26 concrete test suites using non-superuser `app_runtime` and `analytics_readonly` fixtures.

---

## 2. Phase 1 Documentation Index

- [PHASE_1_FINAL_REVIEW.md](file:///Users/nirajvaijinathmore/Desktop/autonomous-store-manager/docs/architecture/phase-1/PHASE_1_FINAL_REVIEW.md) — Final review sign-off report covering all security & DB corrections.
- [PHASE_1_DESIGN_DECISIONS.md](file:///Users/nirajvaijinathmore/Desktop/autonomous-store-manager/docs/architecture/phase-1/PHASE_1_DESIGN_DECISIONS.md) — Decision log for all resolved architectural decisions.
- [DATABASE_DESIGN.md](file:///Users/nirajvaijinathmore/Desktop/autonomous-store-manager/docs/architecture/phase-1/DATABASE_DESIGN.md) — Verified 41-table inventory, 6 proposed platform tables, immutable versioning, and 48-table + 7-view count.
- [TENANT_ISOLATION_AND_RLS_DESIGN.md](file:///Users/nirajvaijinathmore/Desktop/autonomous-store-manager/docs/architecture/phase-1/TENANT_ISOLATION_AND_RLS_DESIGN.md) — `security_ctx` bootstrap, validated/immutable context, `analytics_readonly` pool, `security_invoker` views, and cleanup.
- [LEGACY_COMPATIBILITY_DESIGN.md](file:///Users/nirajvaijinathmore/Desktop/autonomous-store-manager/docs/architecture/phase-1/LEGACY_COMPATIBILITY_DESIGN.md) — 7-step strangler migration for the 10 verified `MON-*`/`AUT-*` activities.
- [MIGRATION_AND_ROLLBACK_PLAN.md](file:///Users/nirajvaijinathmore/Desktop/autonomous-store-manager/docs/architecture/phase-1/MIGRATION_AND_ROLLBACK_PLAN.md) — Incremental Alembic migrations `0009`–`0014`, 6-step RLS deployment, and safe rollback ordering.
- [SECURITY_THREAT_MODEL.md](file:///Users/nirajvaijinathmore/Desktop/autonomous-store-manager/docs/architecture/phase-1/SECURITY_THREAT_MODEL.md) — 13-threat matrix with preventive, detection, and recovery controls.
- [TESTING_AND_ACCEPTANCE_CRITERIA.md](file:///Users/nirajvaijinathmore/Desktop/autonomous-store-manager/docs/architecture/phase-1/TESTING_AND_ACCEPTANCE_CRITERIA.md) — 26 concrete verification suites with non-superuser role fixtures and adversarial tests.

---

## 3. Remaining Unresolved Question
1. **Default Retention TTL for `generated_artifacts`**: Should `generated_artifacts.expires_at` default to 30 days (matching `conversation_retention_days`) or be configurable per organization in `policy_records`?
