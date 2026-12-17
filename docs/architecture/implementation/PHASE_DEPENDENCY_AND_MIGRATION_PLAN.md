# Phase Dependency and Migration Plan

> **Phase**: Phase 2.2 — Implementation Readiness Review (Zero Migrations Created)
> **Current Alembic Head**: `0008_runtime_grants`

---

## 1. Critical Dependency Analysis: Phase 1 Must Precede Phase 2 Schema

Phase 2 **cannot** be implemented without Phase 1's security and workflow foundation (`0009`–`0013`) in place first:
1. `workflow_execution_steps` (extended by Phase 2 with `capability_version_id` and `policy_evaluation_id`) is created in Phase 1 (`0009`).
2. `FORCE ROW LEVEL SECURITY` on all Phase 2 tables (`capability_definitions`, `capability_versions`, `capability_health`, `policy_definitions`, `policy_evaluation_logs`) depends on `security_ctx.current_org_id()`, `current_store_id()`, and `active_contexts` created in Phase 1 (`0011`–`0012`).
3. `analytics.query.execute` capability depends on `analytics_readonly` role, `analytics.v_*` views, and `issue_analytics_ticket` / `claim_analytics_ticket` from `0011`–`0012`.
4. **Consolidated Migration Numbering (Superseding Phase 1 Draft `0014`)**:
   - The earlier Phase 1 proposal for migration `0014_relax_legacy_check_constraints` is **explicitly deferred and superseded** by the consolidated `0009`–`0016` sequence below, placing Phase 2 schema (`0014`) and built-in seeds (`0015`) ahead of deferred legacy constraint relaxation (`0016`) so `ck_monitoring_findings_activity_id` and `ck_auto_exec_jobs_activity` are never dropped before Milestone G shadow-mode parity is proven.
   - **Immutability Rule**: Never modify an already-applied migration or reuse an Alembic revision identifier.

---

## 2. Proposed Alembic Migration Sequence (From `0008_runtime_grants`)

```mermaid
flowchart LR
    M08["0008_runtime_grants\n(Current Head, 41 Tables)"] --> M09["0009_dynamic_activity_workflow_schema\n(Milestone A: 6 Platform Tables)"]
    M09 --> M10["0010_extend_governance_tables\n(Milestone A: HApproval & MCP Context)"]
    M10 --> M11["0011_analytics_role_and_grants\n(Milestone A: DBA Role & Schemas)"]
    M11 --> M12["0012_analytics_views_and_rls\n(Milestone A: security_ctx, Views, FORCE RLS)"]
    M12 --> M13["0013_seed_legacy_activity_definitions\n(Milestone A: 10 MON/AUT Seeds)"]
    M13 --> M14["0014_capability_registry_and_policy_schema\n(Milestone B: 5 Phase 2 Tables + FKs + RLS)"]
    M14 --> M15["0015_seed_builtin_capabilities\n(Milestone C: Global Built-in Seeds)"]
    M15 -.->|"Deferred until Milestone G Parity"| M16["0016_relax_legacy_check_constraints\n(Milestone G: Drop Legacy CHECKs)"]
```

### Consolidation Assessment
- **`0009` + `0010`**: May remain separate (cleanest rollback) or be combined safely since both are additive DDL under `migration_database_url`. Keeping them separate preserves Phase 1's tested rollback boundaries.
- **`0011` vs. `0012`**: **Must NOT be consolidated** with app-level migrations if role provisioning requires elevated DBA `CREATEROLE` verification; keep `0011` separate.
- **`0014` (Phase 2 schema) vs. `0015` (built-in seeds)**: **Must remain separate** so `alembic downgrade 0014` can cleanly remove unreferenced seeded capabilities without dropping schema tables.
- **`0016` (relax legacy CHECKs)**: **Must remain deferred** until Milestone G parity tests pass.

