# Phase 2: Final Architecture Review

> **Phase**: Phase 2.1 — Final Architecture Review (Zero Code, SQL, Migration, or Git Changes)
> **Status**: **Ready for Implementation Review**

---

## 1. Resolved Decisions

1. **Lifecycle Separation**: `capability_versions.version_status` is strictly `'draft' | 'published'` (immutable once published); `capability_definitions.lifecycle_status` tracks `'registered' -> 'validated' -> 'authorized' -> 'enabled' <-> 'disabled' -> 'deprecated' -> 'retired'`.
2. **Scope-Unique Keys & Stable MCP Slug**: `capability_key` is unique per `(COALESCE(organization_id, zero_uuid), COALESCE(store_id, zero_uuid))`, tenants cannot shadow `organization_id IS NULL` built-ins, and `mcp_servers.server_slug` is immutable.
3. **Authoritative Financial Resolution**: `FinancialResolver` resolves `selling_price` (`skus.unit_price`), `purchase_cost` (`purchase_orders.unit_cost`), or `unresolved` (forcing `REQUIRE_APPROVAL`) before `PolicyEngine.evaluate()`.
4. **Approval Binding**: `HApprovalRequest` binds `(capability_definition_id, capability_version_id, canonical_arguments_hash, organization_id, store_id, requested_by_user_id, policy_evaluation_id)` and invalidates on any mutation.
5. **Policy Precedence & Relaxation**: Non-overridable Platform Invariants cannot be relaxed; `allow_store_relaxation` requires Administrator authorization on an Org policy with `[min, max]` bounds and emits `policy.store_relaxation.applied`.
6. **Pure `PolicyEngine`**: `PolicyEngine.evaluate(PolicyEvaluationRequest)` is 100% deterministic with zero LLM, DB, clock, or external service calls.
7. **Database Composite FK Integrity**: Enforced same-definition `active_version_id` FK, parent-child ownership inheritance (`UNIQUE NULLS NOT DISTINCT`), tenant-isolated `capability_health` and `policy_evaluation_logs`, and immutable triggers.
8. **Phase 1 Security Continuity**: Preserves 30s hash-only CSPRNG analytics tickets, dedicated `analytics_readonly` connection pool, `security_ctx` RLS, `MON-*`/`AUT-*` semantics, and rollback preservation.

---

## 2. Remaining Open Questions (Non-Blocking for Implementation Start)

1. **Built-In Capability Ownership**: Confirm whether built-in `internal` / `platform` capabilities are seeded once as platform-global templates (`organization_id IS NULL`, recommended) or cloned per organization.
2. **Circuit-Breaker Defaults**: Confirm whether `consecutive_failures = 5` and `circuit_open_seconds = 60` should be global `Settings` or configurable per `mcp_servers` row.

---

## 3. Cross-Document Consistency Checklist

| Check | Verified Consistent Across |
|---|---|
| 5-state trust pipeline (`Discovered -> Registered -> Validated -> Authorized -> Enabled`) | `CAPABILITY_REGISTRY_DESIGN.md`, `CAPABILITY_CONTRACT_SPECIFICATION.md`, `CAPABILITY_EXECUTION_FLOW.md`, `PHASE_2_1_DESIGN_CORRECTIONS.md` |
| `version_status` (`draft \| published`) vs. `lifecycle_status` (`registered..retired`) | `CAPABILITY_CONTRACT_SPECIFICATION.md`, `CAPABILITY_REGISTRY_DESIGN.md`, `DATABASE_DESIGN.md` |
| Scope-unique `capability_key` + immutable `mcp_servers.server_slug` | `CAPABILITY_CONTRACT_SPECIFICATION.md`, `CAPABILITY_REGISTRY_DESIGN.md`, `DATABASE_DESIGN.md` |
| `FinancialResolver` (`selling_price` vs. `purchase_cost` vs. `unresolved`) | `POLICY_ENGINE_DESIGN.md`, `CAPABILITY_EXECUTION_FLOW.md`, `DATABASE_DESIGN.md`, `SECURITY_AND_GOVERNANCE.md` |
| Approval binding + `h_approval.invalidated` | `CAPABILITY_EXECUTION_FLOW.md`, `DATABASE_DESIGN.md`, `SECURITY_AND_GOVERNANCE.md` |
| Pure `PolicyEvaluationRequest` (zero LLM/DB/clock calls) | `POLICY_ENGINE_DESIGN.md`, `CAPABILITY_EXECUTION_FLOW.md`, `TESTING_AND_ACCEPTANCE_CRITERIA.md` |
| Composite FKs (`fk_cap_defs_active_version_same_def`, `fk_cap_versions_parent_scope`) | `DATABASE_DESIGN.md`, `TESTING_AND_ACCEPTANCE_CRITERIA.md` |
| Phase 1 3 mandatory criteria & `MON`/`AUT` preservation | `SECURITY_AND_GOVERNANCE.md`, `LEGACY_COMPATIBILITY_DESIGN.md`, `DATABASE_DESIGN.md`, `TESTING_AND_ACCEPTANCE_CRITERIA.md` |

---

## 4. Updated Lifecycle & ER Summary

- **Capability Definition Lifecycle**: `registered` -> `validated` -> `authorized` -> `enabled` <-> `disabled` -> `deprecated` -> `retired` (with `capability_versions.version_status` strictly `'draft' | 'published'`, decoupled from authorization).
- **Approval Lifecycle**: `awaiting_h_approval` -> `h_approved` (or `invalidated` if bound version/args/policy mutate, `rejected`, `expired`) -> `executing` -> `verifying` -> `completed` (or `reconciliation_required`).
- **Database Integrity**: `capability_definitions` (`uq_cap_defs_id_org_store`, `fk_cap_defs_active_version_same_def`) <-> `capability_versions` (`uq_cap_versions_def_id`, `fk_cap_versions_parent_scope`) -> `capability_health` + `policy_evaluation_logs` (`financial_evidence_json`) + `h_approval_requests` (bound to `capability_version_id`, `canonical_arguments_hash`, `policy_evaluation_id`).

---

## 5. Acceptance Test Coverage

20 Phase 2 acceptance test suites in [TESTING_AND_ACCEPTANCE_CRITERIA.md](file:///Users/nirajvaijinathmore/Desktop/autonomous-store-manager/docs/architecture/phase-2/TESTING_AND_ACCEPTANCE_CRITERIA.md) (Tests 1–13 for registry/policy/RLS/rollback + Tests 14–20 covering every Phase 2.1 correction), executed with non-superuser `app_runtime` and `analytics_readonly` PostgreSQL fixtures alongside the 3 mandatory Phase 1 criteria.

---

## 6. Explicit Implementation Readiness Verdict

**READY FOR PHASE 2 IMPLEMENTATION REVIEW** — All seven Phase 2.1 architectural corrections are resolved, internally consistent across all 11 documents in `docs/architecture/phase-2/`, and preserve all Phase 1 security decisions and `MON`/`AUT` semantics. Zero code, SQL, migrations, config, or Git state were modified.

