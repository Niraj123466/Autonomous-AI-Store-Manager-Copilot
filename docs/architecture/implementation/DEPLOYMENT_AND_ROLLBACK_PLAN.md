# Deployment and Rollback Plan

> **Phase**: Phase 2.2 — Implementation Readiness Review (Zero Changes Executed)
> **Verified Setup (`backend/README.md`)**: 3 local processes (FastAPI `:8000`, `run-execution-worker`, Vite `:5173`) against PostgreSQL 15+ using `MIGRATION_DATABASE_URL` (`postgres`/owner) and `DATABASE_URL` (`app_runtime`).

---

## 1. Local Development & Staged Migration Sequence

1. **Pre-Migration Backup / Checkpoint**:
   - Take a logical backup before any milestone migration: `pg_dump -Fc -f backup_pre_phase2.dump "$MIGRATION_DATABASE_URL"`. Never run destructive `DROP DATABASE` or `TRUNCATE` on existing demo/production data.
2. **Role Provisioning**:
   - Ensure `app_runtime` (`NOBYPASSRLS`) and `analytics_readonly` (`LOGIN`, `NOBYPASSRLS`, zero `app_runtime` membership) exist; configure `ANALYTICS_DATABASE_URL` in `.env` (not committed).
3. **Staged Deployment for Milestone A (`0009`–`0013`)**:
   - **A.1–A.2**: Provision `analytics_readonly` (`0011`), `0009`–`0010` schema, and `security_ctx` bootstrap/setter functions (without activating `FORCE RLS` yet).
   - **A.3**: Deploy context-aware `core/deps.py`, `auth_service.py`, and `AutonomousWorkerService` -> verify `/health`, `/ready`, login, and existing `MON`/`AUT`/`Copilot` regression tests pass 100%.
   - **A.4**: **Only after A.3 passes**, apply `0012` `FORCE ROW LEVEL SECURITY` + `CREATE POLICY` rules -> run non-superuser `runtime_db_session` RLS tests.
   - **A.5**: Enable dedicated `analytics_readonly` pool + 30s hash-only CSPRNG tickets -> run `analytics_db_session` tests.
   - **A.6**: Apply `0013_seed_legacy_activity_definitions` -> run full Phase 1 regression.
4. **Phase 2 Consolidated Migrations (`0014`–`0016`)**:
   - `0014_capability_registry_and_policy_schema` and `0015_seed_builtin_capabilities` are purely additive; existing `MON-*`/`AUT-*` and demo data (`seed_demo_data`) remain untouched.
   - `0016_relax_legacy_check_constraints` (superseding Phase 1's deferred `0014` proposal) runs **only** after Milestone G shadow-mode parity passes. Never modify an already-applied migration or reuse an Alembic revision ID.
5. **Post-Migration Verification**:
   - Verify `GET /health` and `GET /ready`, confirm table counts (41 -> 48 -> 53), verify `app_runtime` and `analytics_readonly` pool connectivity, and run smoke tests.

---

## 2. Rollback Strategy per Milestone

| Milestone / Migration | Safe Rollback Procedure | Data Preservation & Non-Destructive Recovery |
|---|---|---|
| **Milestone A (`0009`–`0013`)** | Disable analytics flag -> deploy v1-compatible app -> `alembic downgrade 0008_runtime_grants` | If `workflow_executions` rows already exist, preserve them or archive before downgrading `0009`; `0013` downgrade deletes only unreferenced `system_seed` rows. |
| **Milestone B (`0014`)** | `alembic downgrade 0013_seed_legacy_activity_definitions` | If `policy_evaluation_logs` or `capability_versions` have workflow references, **do not force-drop**; toggle app feature flags OFF to stop new writes while preserving audit history. |
| **Milestone C (`0015`)** | `alembic downgrade 0014_capability_registry_and_policy_schema` | Deletes only unreferenced `system_seed` global capabilities; workflow-referenced capabilities remain intact. |
| **Milestones D–F (App Services)** | Toggle feature flags / revert app release | Pure code rollback; DB schema and `policy_evaluation_logs` preserved. |
| **Milestone G (`0016`)** | Flip `policy_records` `engine.legacy_migration.<CODE>` back to `"legacy"` | **Before** running `0016`, rollback is instant via `policy_records` flag. After `0016`, re-adding legacy `CHECK`s is only valid if no non-legacy `activity_code` rows were written. |
| **Milestone H (Frontend)** | Revert frontend bundle | Zero backend or DB impact. |

