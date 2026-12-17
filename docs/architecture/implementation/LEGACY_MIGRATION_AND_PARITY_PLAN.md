# Legacy Migration and Parity Plan

> **Phase**: Phase 2.2 — Implementation Readiness Review (Zero Code Implemented)
> **Rule**: Never remove legacy `MON-*` / `AUT-*` dispatch paths until 100% behavioral parity is proven in shadow mode.

---

## 1. Strangler Migration Flow

```mermaid
flowchart LR
    L["1. Legacy Execution\n(mode='legacy' default\nExisting Python Evaluators & Rules)"] --> S["2. Shadow Evaluation\n(mode='shadow'\nLegacy executes; Generic runs read-only & diffs)"]
    S --> P["3. Parity Verification\n(100% match on findings, quantities,\nseverities, AUT-13-before-AUT-12)"]
    P --> G["4. Generic Execution\n(mode='generic'\nPer-store/org flag in policy_records)"]
    G --> C["5. Deferred Constraint Drop\n(0016_relax_legacy_check_constraints\nOnly after all stores on generic)"]
```

---

## 2. Preserved Legacy Semantics Matrix

| Activity | Class | Preserved Behavior & Precedence | Capability Mapping | Cutover Order |
|---|---|---|---|---|
| **MON-09** | Read | `SimulatedHRAdapter.get_coverage_report`; `scheduled == 0` -> `critical` | `internal.hr.get_coverage_report` + `evaluate_coverage` | 1 (Monitoring) |
| **MON-07** | Read | Overdue & at-risk `PurchaseOrder` lookahead (`48h`) | `internal.erp.list_purchase_orders` + `evaluate_risk` | 2 (Monitoring) |
| **MON-05** | Read | Cross-warehouse `InventoryBalance` vs `SKU.reorder_level` | `internal.wms.list_inventory` + `evaluate_stock` | 3 (Monitoring) |
| **MON-01** | Read | Store timezone prorated intraday math; `SalesTarget <= 0` -> `blocked` | `internal.pos.get_daily_summary` + `evaluate_shortfall` | 4 (Monitoring) |
| **MON-10** | Read | Deterministic urgency/impact ranking into `monitoring_runs.activity_results_json` | `internal.monitoring.rank_unresolved_issues` | 5 (Monitoring) |
| **AUT-30** | **`A`** | Reminder/escalation `SimulatedNotification` + `escalation_level <= 3` | `internal.task_desk.send_notification` + `escalate_task` | 6 (Simple A) |
| **AUT-22** | **`A`** | `desk.customer_complaint` -> `ServiceTicket` + DB read-back | `internal.task_desk.create_ticket` | 7 (Simple A) |
| **AUT-11** | **`A`** | Phase A `OperationalTask` -> `desk.task_completed` -> Phase B `wms.replenish_shelf` | `internal.task_desk.create_task` + `wms.replenish_shelf` | 8 (Two-phase A) |
| **AUT-13** | **`H`** | **Evaluated before AUT-12**; `TransferRequest` + `HApprovalRequest` -> `transfer_stock` | `internal.wms.create_transfer_request` + `platform.h_approval.request` + `transfer_stock` | 9 (Coupled H, with AUT-12) |
| **AUT-12** | **`H`** | **Deferred if AUT-13 active for SKU** (`mutex_scope_key`); `PurchaseRequisition` + `HApprovalRequest` -> `PurchaseOrder` | `internal.erp.create_purchase_requisition` + `platform.h_approval.request` + `create_purchase_order` | 9 (Coupled H, with AUT-13) |

---

## 3. Policy Evaluation & Approval Continuity Diagram

```mermaid
sequenceDiagram
    participant Caller as Copilot / Worker / API
    participant Ctx as PolicyContextBuilder + FinancialResolver
    participant PE as PolicyEngine (Pure)
    participant H as HApprovalService
    participant Exec as Controlled Executor

    Caller->>Ctx: Pre-resolve time, health, policies, authoritative cost
    Ctx->>PE: PolicyEvaluationRequest
    PE-->>Caller: ALLOW | ALLOW_WITH_CONSTRAINTS | REQUIRE_APPROVAL | DENY
    alt REQUIRE_APPROVAL (AUT-12, AUT-13, High-Risk)
        Caller->>H: Create bound HApprovalRequest
        H-->>Caller: Paused (awaiting_h_approval)
        Note over H: On Manager/Admin approve: verify binding + re-evaluate PolicyEngine
    end
    Caller->>Exec: Dispatch with idempotency_key + DB read-back verification
```

---

## 4. Demo Data & Adapter Preservation
- Existing `seed_demo_data` (`services/seed_service.py`) users, stores, SKUs, and historical records remain untouched.
- Existing `SimulatedPOSAdapter`, `SimulatedERPAdapter`, `SimulatedWMSAdapter`, `SimulatedHRAdapter`, and `SimulatedTaskServiceDeskAdapter` remain the underlying execution adapters for `internal.*` capabilities.
- Existing `AutonomousWorkerService` lease recovery (`lease_seconds=120`, `max_retries=3`, `backoff_base_seconds=15`) and `reconciliation_required` semantics remain unchanged.

