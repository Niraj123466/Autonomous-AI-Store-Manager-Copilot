# Activity and Workflow Audit

> **Status**: Verified Phase 0 Audit & Generic Engine Migration Analysis
> **Scope**: Proactive Monitoring (`MON-*`), Autonomous Execution (`AUT-*`), State Persistence, Retries, Verification, and Target Lifecycle

---

## 1. Existing Monitoring Architecture

### 1.1 Implemented Monitoring Activities (`monitoring_evaluators.py`, `monitoring_prioritization.py`)
| Activity | Function | Configurable (`policy_records`) | Hardcoded Python Logic |
|---|---|---|---|
| **MON-01** (Sales Shortfall) | `evaluate_mon_01` | `mode` (`full_day`/`prorated_intraday`), `shortfall_threshold_pct` (`10.0`), `high_severity_pct` (`20.0`), `critical_severity_pct` (`30.0`), `operating_start_hour` (`8`), `operating_end_hour` (`22`), `min_elapsed_hours` (`2.0`) | Store timezone date math, `SalesTarget` <= 0 -> `blocked`, `SalesRecord` + `POSTransaction` aggregation, dedup key `MON-01:store:{store_id}:{eval_date}`. |
| **MON-05** (Stock Levels) | `evaluate_mon_05` | `out_of_stock_severity` (`critical`), `below_reorder_severity` (`high`), `shelf_low_severity` (`medium`), `include_warehouse_breakdown` (`true`) | Sums `InventoryBalance` across warehouses vs `SKU.reorder_level`; flags OOS, below-reorder, and shelf-empty-with-backroom. |
| **MON-07** (Supply Risk) | `evaluate_mon_07` | `risk_lookahead_hours` (`48`), `overdue_high_hours` (`24`), `overdue_critical_hours` (`48`) | Queries `PurchaseOrder` (`ordered`, `in_transit`, `partially_received`), checks overdue & low-stock/at-risk supplier deliveries. |
| **MON-09** (Shift Coverage) | `evaluate_mon_09` | `lookahead_days` (`3`), `critical_deficit_ratio` (`0.5`) | Calls `SimulatedHRAdapter.get_coverage_report` per day; `scheduled == 0` -> `critical`. |
| **MON-10** (Prioritization) | `rank_unresolved_issues` | `severity_weights`, `urgency_weight` (`0.6`), `impact_weight` (`0.4`), `overdue_task_base_urgency` (`70.0`), `overdue_hour_boost` (`1.5`), `max_urgency_score` (`100.0`) | Ranks open/acknowledged `MonitoringFinding`s, overdue `OperationalTask`s, and eligible `ServiceTicket`s with deterministic tiebreakers. |

### 1.2 Triggers, Policy Resolution & Concurrency
- **Triggers**: Manual (`POST /stores/{id}/monitoring/runs`), Scheduled (`POST /monitoring/scheduled-runs` with `X-Monitoring-Schedule-Token` or Admin JWT), and Event Replay (`event_replay_service.replay_events`).
- **Policy Precedence (`monitoring_policy_service.py`)**: `Store > Organization > Documented Default`. Invalid JSONB raises `InvalidMonitoringPolicyError` and marks the activity `blocked`.
- **Pause Fence**: `MonitoringService.run_evaluation` locks `MonitoringState` (`FOR UPDATE`); if `paused`, `scheduled` and `event_replay` runs record `skipped_paused` (manual runs still execute).

---

## 2. Existing Autonomous Execution Architecture

### 2.1 Implemented Autonomous Activities (`autonomous_execution_service.py`, `autonomous_rule_engine.py`)
| Code | Class | Configurable (`policy_records`) | Hardcoded Python Flow |
|---|---|---|---|
| **AUT-11** | `A` | `shelf_min_qty` (`5`), `shelf_target_qty` (`20`), `backroom_min_reserve` (`0`), `cooldown_minutes` (`60`), `task_due_hours` (`2`) | Phase A creates `OperationalTask` (`awaiting_task_completion`); `desk.task_completed` replay re-queues job; Phase B calls `wms.replenish_shelf`. |
| **AUT-13** | `H` | `dest_min_qty` (`10`), `dest_target_qty` (`25`), `src_safety_buffer` (`15`), `min_transfer_qty` (`5`), `cooldown_minutes` (`120`) | Evaluated **before** AUT-12 (`aut13_active_skus`). Creates `TransferRequest` + `HApprovalRequest` (`awaiting_h_approval`); post-approval calls `transfer_stock`. |
| **AUT-12** | `H` | `target_multiplier` (`2`), `min_order_qty` (`10`), `cooldown_minutes` (`240`) | Deferred if AUT-13 active for SKU. Picks lowest `lead_time_days` supplier; creates `PurchaseRequisition` + `HApprovalRequest`; post-approval creates `PurchaseOrder`. |
| **AUT-22** | `A` | `severity_priority`, `default_queue` (`customer_service`), `sla_hours` (`4/12/24/48`) | Triggered by `desk.customer_complaint` replay or scan; creates `ServiceTicket`. |
| **AUT-30** | `A` | `reminder_after_minutes` (`30`), `reminder_cooldown_minutes` (`60`), `escalate_after_minutes` (`120`), `escalation_cooldown_minutes` (`120`), `max_escalation_level` (`3`) | Sends `"escalation"` to Manager/Admin + increments `escalation_level`, or `"reminder"` to assigned employee via `SimulatedNotification`. |

### 2.2 Queueing, Worker Recovery, Idempotency & Verification
- **Queueing**: `autonomous_execution_jobs` table deduplicated by `(organization_id, store_id, idempotency_key)` and partial unique `shortage_scope_key` (preventing concurrent AUT-12/AUT-13 for the same SKU).
- **Worker (`autonomous_worker_service.py`)**: `run_once` calls `recover_expired_leases`, then `claim_next_job` (`SELECT ... FOR UPDATE SKIP LOCKED` excluding paused stores).
- **Lease Recovery (`WorkerPolicy`: `lease_seconds=120`, `max_retries=3`, `backoff_base_seconds=15`)**:
  - `evaluating` -> exponential backoff retry up to `max_retries`, else `failed`.
  - `executing` -> **never auto-retried**; transitions to `reconciliation_required`.
  - `verifying` -> immediately re-queued for read-back verification.
- **Verification (`_verify_existing_job`)**: Verifies `StockMovement`, `ServiceTicket`, `OperationalTask` + `SimulatedNotification`, or `PurchaseOrder` in PostgreSQL before marking `completed`.
- **Audit Events (`audit_service.py`)**: Every pause, resume, skip, task assignment, approval, execution, rejection, and reconciliation emits an append-only `AuditLog`.

---

## 3. Transitioning to a Generic Activity & Workflow Engine

### Current Limitations Blocking Plug-and-Play Autonomy
1. **Hardcoded `CHECK` Constraints**: `monitoring_findings.activity_id` and `autonomous_execution_jobs.activity_code` reject any code outside the 4 `MON-*` and 5 `AUT-*` literals.
2. **Hardcoded Evaluators & Rules**: Conditions, queries, and side-effecting steps are Python functions (`monitoring_evaluators.py`, `autonomous_rule_engine.py`), not declarative specs.
3. **Single-Step Jobs**: `AutonomousExecutionJob` tracks one `lifecycle_stage` string, lacking multi-step DAG state, branching, or parallel/sequential step dependencies.
4. **No MCP Integration in Autonomous Execution**: Autonomous jobs cannot invoke `mcp.*` capabilities.

### Proposed Target Lifecycles (To Be Designed in Phase 1+)

#### Proposed Dynamic Activity Lifecycle
```mermaid
flowchart LR
    NL["Manager Natural Language\nor Visual Activity Builder"] -->|"Copilot Draft / Builder"| Def["activity_definitions\n+ activity_versions (v1)"]
    Def -->|"Schema & Policy Validation"| Val["Policy & Guardrail Check\n(Read-Only / A / H)"]
    Val -->|"Admin/Manager Approval if H"| Active["Published Active Version"]
    Active -->|"Cron / Event / Manual / Copilot"| Eval["Generic Condition Evaluator\n(Dynamic Query / Metric / MCP Read)"]
    Eval -->|"Triggered"| WF["Instantiate workflow_executions"]
    WF -->|"Verify & Audit"| Audit["audit_events + generated_artifacts"]
```

#### Proposed Generic Workflow Execution Lifecycle
```mermaid
stateDiagram-v2
    [*] --> queued: Triggered by Activity / Copilot
    queued --> running: Worker claims workflow_execution
    running --> step_executing: Claim next ready step in DAG
    step_executing --> awaiting_approval: Policy requires H-Approval
    awaiting_approval --> step_executing: Approved (HApprovalRequest)
    awaiting_approval --> cancelled: Rejected / Expired
    step_executing --> step_verifying: Capability executed (Internal / MCP / SQL)
    step_verifying --> step_executing: Verified -> advance DAG
    step_executing --> reconciliation_required: Lease expired or indeterminate MCP
    step_verifying --> completed: All terminal steps verified
    completed --> [*]
```

