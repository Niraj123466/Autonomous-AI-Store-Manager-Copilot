# Phase 1: Legacy MON/AUT Compatibility & Gradual Migration Design

> **Phase**: Phase 1 — Design & Planning Only (Zero Code or DB Modifications)
> **Status**: Proposed Design for Review

---

## 1. Verified Legacy Inventory

### 1.1 Legacy Monitoring Activities (`MON-*`)
Verified in `backend/src/app/services/monitoring_evaluators.py` and `monitoring_prioritization.py`:
- **MON-01** (Sales Shortfall): `evaluate_mon_01` — checks `SalesTarget` vs `SalesRecord` + `POSTransaction` with store timezone & prorated intraday math. Emits `MonitoringFinding` (`MON-01:store:{store_id}:{eval_date}`).
- **MON-05** (Stock Levels): `evaluate_mon_05` — sums `InventoryBalance` across warehouses vs `SKU.reorder_level`; detects OOS, below-reorder, and shelf-empty-with-backroom.
- **MON-07** (Supply Risk): `evaluate_mon_07` — checks `PurchaseOrder` (`ordered`, `in_transit`, `partially_received`) for overdue deliveries and low-stock risk.
- **MON-09** (Shift Coverage): `evaluate_mon_09` — calls `SimulatedHRAdapter.get_coverage_report` per lookahead day.
- **MON-10** (Prioritization): `rank_unresolved_issues` — deterministic urgency/impact ranking of open/acknowledged `MonitoringFinding`s, overdue `OperationalTask`s, and `ServiceTicket`s. (Does not insert into `monitoring_findings`; stores output in `monitoring_runs.activity_results_json`.)

### 1.2 Legacy Autonomous Execution Activities (`AUT-*`)
Verified in `backend/src/app/services/autonomous_execution_service.py` and `autonomous_rule_engine.py`:
- **AUT-11** (Class `A` — Shelf Replenishment): Two-phase flow (`OperationalTask` -> `awaiting_task_completion` -> `desk.task_completed` replay -> `wms.replenish_shelf`).
- **AUT-13** (Class `H` — Inter-Warehouse Transfer): **Evaluated before AUT-12** (`aut13_active_skus`). Creates `TransferRequest` + `HApprovalRequest` (`awaiting_h_approval`); post-approval executes `transfer_stock`.
- **AUT-12** (Class `H` — Supplier Purchase Order): **Deferred if AUT-13 is active for the same SKU** (`has_active_aut13` + DB partial unique index `uq_auto_exec_jobs_active_shortage_scope`). Creates `PurchaseRequisition` + `HApprovalRequest`; post-approval creates `PurchaseOrder`.
- **AUT-22** (Class `A` — Complaint Ticket): Triggered by `desk.customer_complaint` replay or scan; creates `ServiceTicket`.
- **AUT-30** (Class `A` — Overdue Task Reminder/Escalation): Sends `SimulatedNotification` (`reminder` or `escalation`) and increments `escalation_level`.

### 1.3 Verified Hardcoded Blockers
- `monitoring_findings.ck_monitoring_findings_activity_id`: `activity_id IN ('MON-01', 'MON-05', 'MON-07', 'MON-09')`
- `autonomous_execution_jobs.ck_auto_exec_jobs_activity`: `activity_code IN ('AUT-11', 'AUT-12', 'AUT-13', 'AUT-22', 'AUT-30')`
- `autonomous_execution_jobs.uq_auto_exec_jobs_active_shortage_scope`: Partial unique index specifically referencing `activity_code IN ('AUT-12', 'AUT-13')`.

---

## 2. Gradual Migration Strategy (7-Step Strangler Pattern)

**Core Principle**: Do **not** remove working Python evaluators, `AUT-13`/`AUT-12` precedence, or `HApprovalService` flows until the generic engine has proven 100% behavioral parity in shadow mode.

```mermaid
flowchart LR
    S1["1. Preserve Legacy\nEvaluators & Jobs"] --> S2["2. Seed activity_definitions\n& legacy_code Mappings"]
    S2 --> S3["3. Map Actions to\nReusable Capabilities"]
    S3 --> S4["4. Shadow-Mode\nParity Testing"]
    S4 --> S5["5. Feature Flag\n(policy_records)"]
    S5 --> S6["6. Migrate One\nActivity at a Time"]
    S6 --> S7["7. Drop Legacy CHECK\nConstraints (Last)"]
```

### Step-by-Step Plan
1. **Preserve Existing Paths**: Keep `MonitoringService`, `AutonomousExecutionService`, `AutonomousWorkerService`, and `HApprovalService` running unchanged for all 10 legacy activities.
2. **Seed Metadata Mappings (Verified 10 Activities Only)**: In migration `0013_seed_legacy_activity_definitions`, create `activity_definitions` (`creation_source = 'system_seed'`) and `activity_versions` (`v1`, `published`) **strictly for the 10 verified implemented activities**:
   - Monitoring: `MON-01`, `MON-05`, `MON-07`, `MON-09`, `MON-10`
   - Autonomous: `AUT-11`, `AUT-12`, `AUT-13`, `AUT-22`, `AUT-30`
   Do **not** create placeholder definitions for any unimplemented activity IDs.
3. **Map Actions to Reusable Capabilities**:
   - `AUT-11` -> `desk.create_task` + `wms.replenish_shelf`
   - `AUT-13` -> `wms.create_transfer_request` + `h_approval.request` + `wms.transfer_stock`
   - `AUT-12` -> `erp.create_purchase_requisition` + `h_approval.request` + `erp.create_purchase_order`
   - `AUT-22` -> `desk.create_service_ticket`
   - `AUT-30` -> `desk.send_notification`
4. **Shadow-Mode Parity Testing**: Run the generic workflow/condition evaluator in read-only/shadow mode and assert identical findings, quantities, severities, and approval payloads against `monitoring_evaluators.py` and `autonomous_rule_engine.py`.
5. **Controlled Feature Flags**: Use `policy_records` (`policy_key = 'engine.legacy_migration.<CODE>'`, `{"mode": "legacy" | "shadow" | "generic"}`, default `"legacy"`). Precedence remains `Store > Organization > Default ("legacy")`.
6. **One-by-One Cutover Order** (lowest coupling first):
   - Phase A (Monitoring): `MON-09` -> `MON-07` -> `MON-05` -> `MON-01` -> `MON-10`.
   - Phase B (Simple Class A): `AUT-30` -> `AUT-22` -> `AUT-11`.
   - Phase C (Coupled Class H): `AUT-13` + `AUT-12` **together** (see Section 3).
7. **Remove Old Constraints Last**: Only after all stores and tests run on generic mode without regression, drop `ck_monitoring_findings_activity_id` and `ck_auto_exec_jobs_activity` (or mark `autonomous_execution_jobs` read-only/archived).

---

## 3. Preserving `AUT-13` / `AUT-12` Precedence & `HApproval` Behavior

1. **Shortage-Scope Mutual Exclusion**:
   - Currently, `AUT-13` runs before `AUT-12`, and `uq_auto_exec_jobs_active_shortage_scope` prevents both an active `AUT-12` and `AUT-13` job for the same `(organization_id, store_id, shortage_scope_key)`.
   - **Design**: When `AUT-12`/`AUT-13` migrate to `workflow_executions`, `workflow_executions` will include an optional `mutex_scope_key` (`VARCHAR(128)`, nullable) with a partial unique index `uq_workflow_execs_active_mutex` on `(organization_id, store_id, mutex_scope_key)` where `status IN ('queued', 'running', 'awaiting_approval', 'verifying', 'reconciliation_required')`. Both `AUT-13` and `AUT-12` use `mutex_scope_key = 'shortage:sku:{sku_id}'`, and `AUT-13` retains higher priority in the evaluation schedule.
2. **`HApprovalService` Continuity**:
   - `h_approval_requests.activity_code` is already `VARCHAR(32)` with **no** hardcoded `CHECK` constraint.
   - `HApprovalService.approve_and_execute` continues to handle legacy `AutonomousExecutionJob` and `ActionProposal` records while adding a clean branch for `workflow_execution_step_id` when generic workflows pause for H-approval.

---

## 4. Assumptions, Open Questions, Risks & Decisions Requiring Review

- **Assumptions**: Legacy `MON-*` / `AUT-*` integration tests remain the authoritative regression suite throughout Phases 1–4.
- **Open Questions**: Should `monitoring_findings` continue to be the unified findings table for generic monitoring activities (after relaxing `ck_monitoring_findings_activity_id`), or should generic monitoring emit to `workflow_executions` + `generated_artifacts`? (Recommended: keep `monitoring_findings` for operational issues by relaxing `ck_monitoring_findings_activity_id` in Phase 3.)
- **Risks**: Dual-execution if both legacy and generic flags are accidentally enabled for the same store/activity; mitigated by a single `mode` enum (`legacy | shadow | generic`) in `policy_records`.
- **Decisions Requiring Review**: Approve the 7-step strangler migration and `mutex_scope_key` design for `AUT-13`/`AUT-12` precedence.

