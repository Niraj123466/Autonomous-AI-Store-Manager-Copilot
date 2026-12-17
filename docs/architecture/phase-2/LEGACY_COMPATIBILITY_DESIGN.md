# Phase 2: Legacy Compatibility & Frontend Implications

> **Phase**: Phase 2 — Design-Only Specification (Zero Code, SQL, Migration, or Git Changes)
> **Status**: Proposed Design for Review
> **Scope**: MON/AUT Semantic Preservation, Existing Tool Migration Mapping, Bug Fixes, and Future Supervisor Dashboard Implications

---

## 1. Preserving Existing `MON-*` and `AUT-*` Semantics

Phase 2 preserves **100% of existing A-type and H-type behavior** for the 10 verified implemented activities:

| Legacy Code | Class / Type | Canonical Capability Mapping (`capability_key`) | Policy & Approval Semantics Preserved |
|---|---|---|---|
| **MON-01** | Monitoring (Read) | `internal.pos.get_daily_summary` + `internal.sales.evaluate_shortfall` | Read-only (`ALLOW`); `SalesTarget <= 0` -> `blocked`; `Store > Org > Default`. |
| **MON-05** | Monitoring (Read) | `internal.wms.list_inventory` + `internal.inventory.evaluate_stock` | Read-only (`ALLOW`); OOS / below-reorder / shelf-empty detection. |
| **MON-07** | Monitoring (Read) | `internal.erp.list_purchase_orders` + `internal.supply.evaluate_risk` | Read-only (`ALLOW`); lookahead & overdue PO checks. |
| **MON-09** | Monitoring (Read) | `internal.hr.get_coverage_report` + `internal.hr.evaluate_coverage` | Read-only (`ALLOW`); per-day lookahead coverage deficit checks. |
| **MON-10** | Monitoring (Read) | `internal.monitoring.rank_unresolved_issues` | Read-only (`ALLOW`); deterministic urgency/impact ranking. |
| **AUT-11** | Autonomous **`A`** | `internal.task_desk.create_task` + `internal.wms.replenish_shelf` | Chat: `ALLOW_WITH_CONSTRAINTS(confirm)`; Worker: `ALLOW` (cooldown + qty cap); `db_read_back` (`StockMovement`). |
| **AUT-12** | Autonomous **`H`** | `internal.erp.create_purchase_requisition` + `platform.h_approval.request` + `internal.erp.create_purchase_order` | Always **`REQUIRE_APPROVAL`** (`H`); deferred if `AUT-13` active for same SKU (`mutex_scope_key`). |
| **AUT-13** | Autonomous **`H`** | `internal.wms.create_transfer_request` + `platform.h_approval.request` + `internal.wms.transfer_stock` | Always **`REQUIRE_APPROVAL`** (`H`); evaluated **before** `AUT-12`. |
| **AUT-22** | Autonomous **`A`** | `internal.task_desk.create_ticket` | Chat: `ALLOW_WITH_CONSTRAINTS(confirm)`; Worker: `ALLOW`; `db_read_back` (`ServiceTicket`). |
| **AUT-30** | Autonomous **`A`** | `internal.task_desk.send_notification` + `internal.task_desk.escalate_task` | Chat: `ALLOW_WITH_CONSTRAINTS(confirm)`; Worker: `ALLOW` (cooldown + max escalation 3). |

---

## 2. Migrating Copilot Tools & Exposing Hidden Adapter Methods

1. **Dual-Alias Compatibility**: Existing `CopilotToolCatalog` identifiers (`sim.pos.get_daily_summary`, `sim.aut_11.replenish_shelf`, `mcp.<tool>`) remain supported as aliases or mapped deterministically to canonical `capability_key`s (`internal.pos.get_daily_summary`, `internal.wms.replenish_shelf`, `mcp.<server_slug>.<tool_name>`) during transition so existing `ActionProposal` records and integration tests (`test_copilot_*`) pass without breaking.
2. **Exposing Previously Hidden Adapter Methods**: The 15+ REST-only simulated adapter methods (`wms.adjust_inventory`, `wms.receive_stock`, `hr.create_shift`, `hr.update_shift_status`, `erp.list_suppliers`, `task_desk.send_notification`, etc.) are registered as first-class `internal` capabilities with explicit `rw_classification`, `risk_level`, and `PolicyEngine` rules.
3. **Coexistence with `policy_records`**: `MonitoringPolicyService` and `AutonomousPolicyService` continue reading `policy_records` for operational parameters (`shortfall_threshold_pct`, `cooldown_minutes`, `shelf_target_qty`), while `PolicyEngine` reads `policy_definitions` (and optionally `policy_records` thresholds) for authorization, financial limits, and working-hours gates.
4. **Fixing Discovered Implementation Bugs**:
   - Enforce `allowed_roles` in `CapabilityRegistryService.list_for_planner` and `PolicyEngine`.
   - Add `requires_h_approval: bool = False` to `MCPActionPolicyInput` (`schemas/mcp.py`).
   - Replace `f"mcp.{tool.name}"` with `mcp.<server_slug>.<tool_name>` to prevent cross-server collisions.

---

## 3. Frontend Supervisor Dashboard Implications (Design Only)

Inspection of `frontend/src/App.tsx`, `Sidebar.tsx`, and `McpGovernancePage.tsx` shows 9 existing pages (`Overview`, `Copilot`, `Approvals`, `Tasks & Execution`, `Monitoring`, `Audit Logs`, `MCP Governance`, `User Management`). To support Phase 2 in a future frontend phase, the following UI components will be needed:

| Future UI Area | Purpose & Required Capabilities | Role Access |
|---|---|---|
| **Capability Registry Page** (`/capabilities`) | Unified catalog of `internal`, `mcp`, `analytics`, and `platform` capabilities, replacing/extending `McpGovernancePage`'s raw tool list; filter by department, source, R/W, risk, and status. | Admin (full), Manager (read-only enabled store catalog) |
| **Capability Detail & Schema Drawer** | Inspect `input_schema_json`, `output_schema_json`, `version_number`, `spec_hash`, `required_permissions`, `autonomy_eligibility`, and `verification_mode`. | Admin & Manager |
| **Capability Health & Circuit-Breaker Badge** | Display `healthy` / `degraded` / `unavailable` / `circuit_open` status, consecutive failures, and last error code. | Admin & Manager |
| **Capability Enable / Disable & Governance Controls** | Explicit workflow for `Validated -> Authorized -> Enabled/Disabled`, configuring `allowed_roles` and `requires_h_approval` (removing the hardcoded `McpGovernancePage.tsx` approval payload). | Administrator only |
| **Policy Management Page** (`/policies`) | Create, version, and publish `policy_definitions` rules (financial ceilings, quantity caps, working-hours windows, department overrides) with `Store > Org` precedence preview. | Administrator (org/store), Manager (view/request store tightening) |
| **Approval Configuration Panel** | Configure `H`-approval TTLs, department-specific escalation rules, and threshold triggers for `REQUIRE_APPROVAL`. | Administrator |
| **Capability Usage & Execution History Tab** | Filterable view of `policy_evaluation_logs` (`ALLOW`, `DENY`, `REQUIRE_APPROVAL`, `ALLOW_WITH_CONSTRAINTS`) and capability invocation counts/latency. | Admin & Manager (store-scoped) |

