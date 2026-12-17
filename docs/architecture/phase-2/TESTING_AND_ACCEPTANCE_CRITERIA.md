# Phase 2: Testing and Acceptance Criteria

> **Phase**: Phase 2 — Design-Only Specification (Zero Tests Modified or Executed)
> **Status**: Proposed Test Plan for Review
> **Scope**: Registry, Policy Engine, Security, Non-Superuser RLS, Legacy Parity, and Rollback Verification

---

## 1. Mandatory Phase 1 Acceptance Criteria Carried Forward

Phase 2 implementation **cannot** be approved unless all three mandatory Phase 1 criteria pass against real PostgreSQL (`TEST_DATABASE_URL`) using non-superuser `runtime_db_session` (`app_runtime`) and `analytics_db_session` (`analytics_readonly`) fixtures:
1. **Cryptographic Analytics Tickets**: Single-use, CSPRNG, **hash-only at rest** (`SHA-256` in `security_ctx.analytics_tickets`), 30-second expiration, atomically consumed to establish immutable transaction-bound context.
2. **Dedicated `analytics_readonly` Connection Pool**: Separate SQLAlchemy engine/pool connecting directly as `analytics_readonly` with **zero** membership or `SET ROLE` / `RESET ROLE` relationship to `app_runtime`.
3. **Rollback Preservation**: Migration rollback preserves seeded activities (`0013`) and workflow-referenced records, including after `0013` and `0014` (and Phase 2 `0015`–`0017`).

---

## 2. Phase 2 Test & Acceptance Matrix

| # | Test Area | Concrete Test Case & Expected Behavior | Risk Addressed |
|---|---|---|---|
| **1** | **Registry 5-state lifecycle** | Discover an MCP tool -> verify it is `registered`/`validated`, `is_enabled=False`, and **invisible** to `list_for_planner`. Approve & enable -> verify it appears in Planner catalog. | Auto-trusting untrusted MCP tools. |
| **2** | **MCP tool collision prevention** | Register two healthy MCP servers in the same org exposing a tool named `get_stock`. **Expected**: Distinct canonical keys (`mcp.srv_a.get_stock`, `mcp.srv_b.get_stock`); zero silent overwrite. | Silent tool shadowing/overwrite bug. |
| **3** | **`allowed_roles` & `requires_h_approval` enforcement** | Approve an MCP tool with `allowed_roles=["Administrator"]` and `requires_h_approval=True`. Call `list_for_planner` and `PolicyEngine.evaluate` as `Manager` and `Administrator`. **Expected**: `Manager` gets `DENY` / excluded from catalog; `Administrator` gets `REQUIRE_APPROVAL`. | Unenforced `action_policy_json` RBAC & missing H-approval flag. |
| **4** | **MCP schema drift auto-lock** | Re-run `discover_tools` with a modified `inputSchema`. **Expected**: `schema_hash` drift creates `v2` (`draft`), sets `is_enabled=False`, reverts approval to `pending_approval`, and blocks execution. | Rug-pull schema mutation by external MCP server. |
| **5** | **Deterministic Policy Engine unit suite** | Pure unit tests (no LLM, no DB) covering all 4 outcomes (`ALLOW`, `DENY`, `REQUIRE_APPROVAL`, `ALLOW_WITH_CONSTRAINTS`) across RBAC, financial thresholds, qty caps, working hours, store pause fence, and health states. **Expected**: 100% deterministic outputs. | Non-deterministic or LLM-driven authorization. |
| **6** | **Policy precedence & no-weakening** | Org policy sets `H`-approval for POs >= \$500; Store policy attempts to set \$2,000 without `allow_store_relaxation`. **Expected**: Store policy cannot weaken Org `H`-approval invariant; Store tightening (\$200) succeeds. | Privilege/threshold escalation by store-level config. |
| **7** | **Fail-closed on invalid policy / unconfigured MCP** | Corrupt `policy_definitions.rules_json` or invoke MCP server with `tenant_context_mode='unconfigured'`. **Expected**: `DENY` + `audit_logs` event; never falls back to permissive default. | Silent fallback to `ALLOW` on misconfiguration. |
| **8** | **LLM cannot override policy or scope** | Simulate Planner/LLM returning `store_id=<other_store>` or `requires_h_approval=False` on `AUT-12`. **Expected**: `PolicyEngine` rejects conflicting `store_id` (`mcp.context_conflict`) and forces `REQUIRE_APPROVAL`. | Prompt injection bypassing tenant isolation or H-approval. |
| **9** | **Immutable `capability_versions` & `policy_evaluation_logs`** | Attempt `UPDATE`/`DELETE` on published `capability_versions` and `policy_evaluation_logs` as `app_runtime` and `postgres`. **Expected**: `permission denied` (`app_runtime`) and trigger exception (`postgres`). | Tampering with audited capability contracts or policy logs. |
| **10** | **In-flight workflow version pinning** | Start `workflow_executions` pinned to `capability_versions` `v1`, publish `v2` and disable `v1` (non-security). **Expected**: In-flight step completes against `v1`; new workflows use `v2`. | Mid-flight workflow breakage on capability upgrade. |
| **11** | **Non-superuser RLS on Phase 2 tables** | Under `runtime_db_session` (`app_runtime`), query `capability_definitions`, `policy_definitions`, `policy_evaluation_logs` without context and for Store B while scoped to Store A. **Expected**: 0 rows without context; Store B rows hidden. | Cross-tenant leakage in Phase 2 tables. |
| **12** | **Legacy `MON-*` / `AUT-*` parity** | Run full existing `tests/unit/` and `tests/integration/` suites (`MON-01..10`, `AUT-11..13, 22, 30`, `Copilot`) alongside new registry/policy layer. **Expected**: 100% pass, `AUT-13` before `AUT-12` precedence preserved. | Regression in existing v1 store operations. |
| **13** | **Migration upgrade & rollback preservation** | Upgrade `0008` -> `0017`, run workflows referencing seeded activities/capabilities, then downgrade `0017` -> `0014` -> `0013`. **Expected**: Rollback preserves seeded activities and workflow-referenced records without data loss. | Phase 1 Criterion #3 violation during rollback. |

