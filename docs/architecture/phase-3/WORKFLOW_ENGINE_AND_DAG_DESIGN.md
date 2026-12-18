# Phase 3: Workflow Engine & DAG Execution Design

> **Phase**: Phase 3 — C.1 Architecture Only (Zero Code, Migration, or Config Changes)  
> **Scope**: Workflow Definition & Versioning, DAG Execution Model, Lifecycle State Machines, and 4 Concrete End-to-End Examples

---

## 1. Workflow Definition and Versioning Model

Phase 1 introduced `activity_definitions` and `activity_versions` (implemented in migration `0013_legacy_activity_definitions`). Phase 3 builds on that foundation by adding `workflow_definitions` as the **executable DAG blueprint** bound to an activity version (or invoked standalone).

### 1.1 Separation of Concerns: Activity vs. Workflow vs. Execution

| Layer | Table | Responsibility | Mutability |
|---|---|---|---|
| **Logical Identity** | `activity_definitions` | Name, department (`12` department slugs), `activity_kind`, `creation_source`, `status` (`draft`, `published`, `disabled`, `archived`), and `active_version_id`. | Mutable metadata; `active_version_id` atomically points to the active published version. |
| **Activity Snapshot** | `activity_versions` | Versioned trigger/schedule config, `autonomy_tier`, `spec_json`, `spec_hash`, and `version_status` (`draft`, `published`). | **Immutable once `published`** (enforced by DB trigger + `REVOKE DELETE`). |
| **Workflow Blueprint** | `workflow_definitions` | Versioned DAG of steps (`steps_spec_json`), edges (`depends_on`), conditions, retry/timeout defaults, and `spec_hash`. | **Immutable content once `published`** (DAG spec, retry policy, `spec_hash` cannot change; disabling/archiving only changes `status`). |
| **Runtime Run** | `workflow_executions` | Single store-scoped run pinned to exact `(activity_version_id, workflow_definition_id)`. | Mutable runtime state (`queued` → `completed`/`failed`/etc.). |
| **Step Run** | `workflow_execution_steps` | Per-step execution state, `step_spec_snapshot_json` (exact declarative step config), capability version pin, policy log link, approval link, and outputs. | Mutable runtime state per step (`step_spec_snapshot_json` is fixed at creation). |

### 1.2 Why Pin Executions to Immutable Versions?
- **Unambiguous version resolution**: A `workflow_triggers` row references `activity_definition_id` (and optionally pins a specific `workflow_definition_id`). At trigger fire time, it resolves to **one specific published `workflow_definitions` row** (either the trigger's pinned `workflow_definition_id` or the published `workflow_definitions` row bound to `activity_definitions.active_version_id`) and pins both `activity_version_id` and `workflow_definition_id` on `workflow_executions`.
- **In-flight safety**: If a manager edits a workflow to `v2` or rolls back `active_version_id` to `v1` while a `workflow_executions` run is `running` or `awaiting_approval`, the in-flight run **continues using the exact `workflow_definition_id`, `activity_version_id`, and `step_spec_snapshot_json` it started with**.
- **Audit reproducibility**: Months later, an auditor can inspect `workflow_executions` → `workflow_definitions` → `workflow_execution_steps.capability_version_id` → `policy_evaluation_logs` and see the exact logic and schemas that ran.
- **Editing & retirement**: Never mutates published DAG content (`steps_spec_json`, `retry_policy_json`, `spec_hash`). Creating an edit clones the active `workflow_definitions` into `version_number = max + 1` with `status = 'draft'`. Disabling or archiving a published workflow only transitions `status` (`published -> disabled | archived`) without altering its DAG content or `spec_hash`.

### 1.3 Pre-Publication Validation Gate
Before a `workflow_definitions` row can transition from `draft` to `published`, a deterministic **WorkflowValidator** must pass:
1. **Structural DAG check**: Every `step_key` is unique; every `depends_on` references an existing `step_key`; **zero cycles** (verified via Kahn's topological sort); at least one entry step (`depends_on: []`).
2. **Capability resolution & pin check**: Every step's `capability_key` resolves in `CapabilityRegistryService` for the target scope, is `enabled` with a `published` version, and is not `retired`.
3. **Input mapping & schema check**: Static arguments and parameter types in `input_mapping` are validated against the capability's `input_schema_json` (template bindings like `{{steps.check_stock.output.items}}` are type-checked where statically known, or verified to reference an upstream step in `depends_on` ancestors).
4. **Condition expression check**: Every `condition` / `branch` predicate parses cleanly under the safe deterministic expression evaluator (no arbitrary code).
5. **Approval & autonomy consistency**: If any step invokes a capability with `autonomy_eligibility = 'h_approval_required'` (e.g., `internal.erp.create_purchase_order`, `internal.wms.transfer_stock`), the activity's `autonomy_tier` cannot claim `read_only` (and the validator warns/informs the manager that the step will pause for H-approval).
6. **Hash computation**: Computes canonical SHA-256 `spec_hash` over `steps_spec_json` + `retry_policy_json` and freezes the row as `published`.

---

## 2. Workflow DAG and Step Execution Model

### 2.1 Why a Declarative JSON DAG (No Arbitrary Code)?
Managers configure workflows visually or via natural language. Allowing arbitrary Python or LLM-generated code would violate security and determinism. Instead, `workflow_definitions.steps_spec_json` is a **strictly typed, schema-validated JSON DAG** where every node is one of two deterministic step kinds:
1. **`capability` step**: Invokes a registered capability through `CapabilityExecutionService.invoke()`.
2. **`condition` / `router` step** *(optional lightweight control node)*: Evaluates a deterministic predicate over `input_context` and upstream step outputs to select which downstream branch(es) proceed, without calling any external adapter. (Individual `capability` steps can also carry a `when` guard condition directly, avoiding extra nodes for simple branches.)

### 2.2 Step Specification Schema (`steps_spec_json`)
Each element in `steps_spec_json` is a step object:

```json
{
  "step_key": "create_po",
  "step_type": "capability",
  "capability_key": "internal.erp.create_purchase_order",
  "depends_on": ["check_stock"],
  "when": {
    "all": [
      { "path": "$.steps.check_stock.output.items.length", "op": "gt", "value": 0 },
      { "path": "$.steps.check_stock.output.backroom_qty", "op": "eq", "value": 0 }
    ]
  },
  "input_mapping": {
    "sku_id": "$.steps.check_stock.output.items[0].sku_id",
    "supplier_id": "$.input.default_supplier_id",
    "quantity": "$.steps.check_stock.output.recommended_order_qty"
  },
  "retry_policy": {
    "max_retries": 2,
    "backoff_seconds": 15,
    "retry_on": ["TRANSIENT_ADAPTER_ERROR", "TIMEOUT"]
  },
  "timeout_seconds": 60,
  "on_failure": "fail_fast",
  "fallback_step_key": null
}
```

### 2.3 Deterministic Expression & Template Language
To eliminate `eval()`, `exec()`, and injection risks:
- **Path bindings (`$.input.*`, `$.steps.<step_key>.output.*`, `$.context.store_id`, `$.context.sim_time`)**: Resolved by a small, pure-Python safe path walker (dot/index lookup only, no attribute dunder access, bounded depth).
- **Condition operators (`when`)**: Fixed allowlist: `eq`, `neq`, `gt`, `gte`, `lt`, `lte`, `in`, `not_in`, `exists`, `is_empty`, combined with `all` (AND), `any` (OR), `not`.
- **No loops / no recursion**: Workflows are strictly **Directed Acyclic Graphs (DAGs)** so termination is mathematically guaranteed.

### 2.4 Sequential, Parallel, and Branching Semantics
1. **Sequential**: Step B lists `"depends_on": ["A"]`. B becomes `ready` only after A is `completed`.
2. **Parallel fan-out**: Steps B and C both list `"depends_on": ["A"]`. Once A is `completed`, **both** B and C transition to `ready` and can be claimed concurrently by workers (or executed in parallel up to the per-store concurrency cap).
   - **Safety rule for parallel writes**: Steps that mutate the same SKU/resource or have `side_effect_class = 'financial_commitment'` should either be serialized via `depends_on` or rely on `CapabilityExecutionService` + DB row locks/idempotency keys. The validator can flag parallel `write` steps as a warning in the builder UI.
3. **Fan-in (Join)**: Step D lists `"depends_on": ["B", "C"]`. By default (`join_mode: "all_done"`), D becomes `ready` when every dependency in `depends_on` is in a terminal non-failed state (`completed` or `skipped`), **unless all dependencies were `skipped`**, in which case D is also automatically marked `skipped` (dead-path propagation). An optional `join_mode: "any_completed"` supports merge points after mutually exclusive `if/else` branches.
4. **Conditional branching (`when`)**: When all dependencies of step X are satisfied, the engine evaluates `X.when`.
   - If `true`: X transitions to `queued` / `running`.
   - If `false`: X is marked `skipped` (with `output_json: {"skipped_reason": "condition_not_met"}`), and downstream steps that depend solely on X cascade to `skipped` (unless they use `join_mode: "any_completed"`).

### 2.5 Retries, Timeouts, and Failure Handling
- **Timeouts**: Each step has `timeout_seconds` (default `60`, bounded `[5, 600]`), enforced via `lease_expires_at` in PostgreSQL and adapter request timeouts.
- **Retries**:
  - **Read-only & `native_idempotent` / `required_key` capabilities**: Safe to retry up to `max_retries` with exponential backoff (`backoff_seconds * 2^attempt`).
  - **Non-idempotent write capabilities (`idempotency_mode = 'non_idempotent'`)**: **Never auto-retried** after dispatch begins (matches Phase 2 `CapabilityExecutionService` rule: `allow_retries = False`). If a worker crashes mid-dispatch, lease recovery moves the step to `reconciliation_required` for human/admin inspection rather than risking duplicate side effects.
- **Failure modes (`on_failure`)**:
  - `fail_fast` *(default)*: Marks the step `failed` and transitions the parent `workflow_executions` run to `failed` (cancelling/skipping unstarted `pending` steps).
  - `continue_on_error`: Marks the step `failed` with error details, allows independent branches or downstream steps with `allow_failed_dependency: true` to continue.
  - `fallback`: Marks the primary step `failed` and activates `fallback_step_key` (which must be a declared step in the DAG with `when_fallback_for: "<step_key>"`).

---

## 3. Execution Lifecycle and State Transitions

### 3.1 Workflow Execution Lifecycle (`workflow_executions.status`)

```mermaid
stateDiagram-v2
    [*] --> queued: Triggered (manual / schedule / event)
    queued --> running: Worker claims ready step
    running --> awaiting_approval: Step returns REQUIRE_APPROVAL
    awaiting_approval --> running: H-approval approved (resumes step)
    awaiting_approval --> failed: H-approval rejected / expired / invalidated
    running --> paused_blocked: Store autonomous pause fence active
    paused_blocked --> running: Store resumed
    running --> completed: All steps completed or skipped
    running --> failed: Step failed (fail_fast) or max retries exceeded
    running --> reconciliation_required: Crash during non-idempotent write
    queued --> cancelled: Manager/Admin cancels run
    running --> cancelled: Manager/Admin cancels run
    awaiting_approval --> cancelled: Manager/Admin cancels run (cancels pending approval)
```

### 3.2 Step Execution Lifecycle (`workflow_execution_steps.status`)

| Status | Meaning | Next Valid States |
|---|---|---|
| `pending` | Waiting on `depends_on` ancestors. | `queued`, `skipped`, `cancelled` |
| `queued` | All dependencies satisfied & `when` = true; ready for worker claim. | `running`, `cancelled` |
| `running` | Claimed by a worker with active `lease_owner` and `lease_expires_at`. | `completed`, `awaiting_approval`, `queued` (retry), `failed`, `reconciliation_required` |
| `awaiting_approval` | `CapabilityExecutionService` returned `REQUIRE_APPROVAL` and created `h_approval_requests` row. | `queued` (on approval, ready to execute), `failed` (rejected/expired/invalidated), `cancelled` |
| `completed` | Capability executed & output schema/verification passed. | *(terminal)* |
| `skipped` | `when` condition evaluated `false`, or dead-path propagated from skipped parent. | *(terminal)* |
| `failed` | Policy `DENY`, validation error, or retries exhausted. | *(terminal)* |
| `reconciliation_required` | Worker lease expired during non-idempotent write dispatch; requires operator resolution. | `completed`, `failed` |
| `cancelled` | Parent workflow was cancelled by user/admin. | *(terminal)* |

---

## 4. Concrete End-to-End Examples

All 4 examples below use **existing Phase 2 capabilities** (seeded in `0015_capability_registry_schema.py` or registered via standard capability contracts) without any activity-specific backend code.

### Example 1: Low-Stock Replenishment Workflow (Sequential, Auto-Eligible)
**Goal**: Detect low shelf stock, create a floor replenishment task, and move stock from backroom to shelf.  
**Trigger**: Scheduled every 30 minutes (or `monitoring_finding` from `MON-05`).  
**Autonomy Tier**: `auto_execute` (all capabilities are `low` risk, `auto_eligible`).

```json
{
  "workflow_key": "wf_low_stock_replenishment",
  "version_number": 1,
  "steps": [
    {
      "step_key": "scan_inventory",
      "step_type": "capability",
      "capability_key": "internal.wms.list_inventory",
      "depends_on": [],
      "input_mapping": { "low_stock_only": true }
    },
    {
      "step_key": "create_restock_task",
      "step_type": "capability",
      "capability_key": "internal.desk.create_task",
      "depends_on": ["scan_inventory"],
      "when": {
        "all": [{ "path": "$.steps.scan_inventory.output.items.length", "op": "gt", "value": 0 }]
      },
      "input_mapping": {
        "title": "Restock shelf from backroom",
        "sku_id": "$.steps.scan_inventory.output.items[0].sku_id",
        "priority": "high"
      }
    },
    {
      "step_key": "replenish_shelf",
      "step_type": "capability",
      "capability_key": "internal.wms.replenish_shelf",
      "depends_on": ["create_restock_task"],
      "input_mapping": {
        "sku_id": "$.steps.scan_inventory.output.items[0].sku_id",
        "quantity": "$.steps.scan_inventory.output.items[0].recommended_replenish_qty"
      },
      "on_failure": "fail_fast"
    }
  ]
}
```
- **Trace**: `scan_inventory` (`completed`) → `create_restock_task` (`completed`) → `replenish_shelf` (`completed`, verified via `db_read_back`). If `items` is empty, `create_restock_task` and `replenish_shelf` are `skipped`, and the workflow completes cleanly.

---

### Example 2: Expiry Monitoring and Escalation Workflow (Parallel + Escalation)
**Goal**: Check near-expiry inventory, notify the department manager, and log an operational task for markdown/removal.  
**Trigger**: Daily schedule at `06:00` store local time.  
**Capabilities**: Uses a developer-provided read capability (`internal.wms.list_expiring_batches` or an MCP tool) + existing `internal.desk.create_task` + `internal.notifications.send`.

```json
{
  "workflow_key": "wf_expiry_monitoring_escalation",
  "version_number": 1,
  "steps": [
    {
      "step_key": "check_expiring_stock",
      "step_type": "capability",
      "capability_key": "internal.wms.list_expiring_batches",
      "depends_on": [],
      "input_mapping": { "days_until_expiry": 3 }
    },
    {
      "step_key": "create_markdown_task",
      "step_type": "capability",
      "capability_key": "internal.desk.create_task",
      "depends_on": ["check_expiring_stock"],
      "when": {
        "all": [{ "path": "$.steps.check_expiring_stock.output.batches.length", "op": "gt", "value": 0 }]
      },
      "input_mapping": {
        "title": "Review near-expiry batches for markdown or removal",
        "priority": "urgent"
      }
    },
    {
      "step_key": "notify_store_manager",
      "step_type": "capability",
      "capability_key": "internal.notifications.send",
      "depends_on": ["check_expiring_stock"],
      "when": {
        "all": [{ "path": "$.steps.check_expiring_stock.output.batches.length", "op": "gt", "value": 0 }]
      },
      "input_mapping": {
        "recipient_role": "Manager",
        "message": "Near-expiry inventory detected; review markdown task."
      }
    }
  ]
}
```
- **Trace**: Once `check_expiring_stock` finds batches, `create_markdown_task` and `notify_store_manager` both become `queued` and execute **in parallel**.

---

### Example 3: Workflow Containing a Human Approval Step (H-Approval Pause & Resume)
**Goal**: When a SKU is out of stock everywhere in the store, create a Purchase Requisition (auto) and then create a Supplier Purchase Order (requires H-approval), then notify staff once approved.  
**Autonomy Tier**: `h_approval_required`.

```json
{
  "workflow_key": "wf_supplier_procurement_with_approval",
  "version_number": 1,
  "steps": [
    {
      "step_key": "create_pr",
      "step_type": "capability",
      "capability_key": "internal.erp.create_purchase_requisition",
      "depends_on": [],
      "input_mapping": {
        "sku_id": "$.input.sku_id",
        "supplier_id": "$.input.supplier_id",
        "quantity": "$.input.quantity"
      }
    },
    {
      "step_key": "create_po",
      "step_type": "capability",
      "capability_key": "internal.erp.create_purchase_order",
      "depends_on": ["create_pr"],
      "input_mapping": {
        "sku_id": "$.input.sku_id",
        "supplier_id": "$.input.supplier_id",
        "quantity": "$.input.quantity"
      }
    },
    {
      "step_key": "notify_receiving_team",
      "step_type": "capability",
      "capability_key": "internal.notifications.send",
      "depends_on": ["create_po"],
      "input_mapping": {
        "recipient_role": "Manager",
        "message": "Approved PO created; expect supplier delivery."
      }
    }
  ]
}
```
- **Trace**:
  1. `create_pr` executes and completes.
  2. `create_po` calls `CapabilityExecutionService.invoke()`. `PolicyEngine` returns `REQUIRE_APPROVAL` (because `internal.erp.create_purchase_order` is a protected H-capability with `financial_commitment`).
  3. `CapabilityExecutionService` creates an `h_approval_requests` row (cryptographically bound to `capability_version_id` and `canonical_arguments_hash`) and returns `status="awaiting_h_approval"`.
  4. The step `create_po` and parent `workflow_executions` both transition to `awaiting_approval` and release the worker.
  5. Later, a Manager/Admin approves in the UI → `HApprovalService` verifies cryptographic binding (`capability_version_id`, `canonical_arguments_hash`), re-evaluates `PolicyEngine`, records the formal approval, and **re-enqueues the `create_po` step into the worker queue** (rather than executing it inline from the API). The worker then claims and executes `create_po`, marks it `completed`, and advances `notify_receiving_team` to `queued`.

---

### Example 4: Workflow with Conditional Branching (Transfer vs. Purchase)
**Goal**: Handle a store shortage by checking if another warehouse/location can transfer stock first (`AUT-13` precedence); only if transfer is not possible, branch to supplier purchase (`AUT-12`).

```json
{
  "workflow_key": "wf_shortage_transfer_or_purchase",
  "version_number": 1,
  "steps": [
    {
      "step_key": "check_stock_sources",
      "step_type": "capability",
      "capability_key": "internal.wms.list_inventory",
      "depends_on": [],
      "input_mapping": { "sku_id": "$.input.sku_id" }
    },
    {
      "step_key": "branch_transfer",
      "step_type": "capability",
      "capability_key": "internal.wms.transfer_stock",
      "depends_on": ["check_stock_sources"],
      "when": {
        "all": [{ "path": "$.steps.check_stock_sources.output.transferable_qty", "op": "gte", "value": "$.input.needed_qty" }]
      },
      "input_mapping": {
        "sku_id": "$.input.sku_id",
        "quantity": "$.input.needed_qty"
      }
    },
    {
      "step_key": "branch_purchase_order",
      "step_type": "capability",
      "capability_key": "internal.erp.create_purchase_order",
      "depends_on": ["check_stock_sources"],
      "when": {
        "all": [{ "path": "$.steps.check_stock_sources.output.transferable_qty", "op": "lt", "value": "$.input.needed_qty" }]
      },
      "input_mapping": {
        "sku_id": "$.input.sku_id",
        "supplier_id": "$.input.supplier_id",
        "quantity": "$.input.needed_qty"
      }
    },
    {
      "step_key": "log_resolution",
      "step_type": "capability",
      "capability_key": "internal.notifications.send",
      "depends_on": ["branch_transfer", "branch_purchase_order"],
      "join_mode": "any_completed",
      "input_mapping": {
        "recipient_role": "Manager",
        "message": "Shortage resolution step completed."
      }
    }
  ]
}
```
- **Trace**: Exactly one of `branch_transfer` or `branch_purchase_order` evaluates `when = true` (and pauses for H-approval); the other is marked `skipped`. After the chosen branch is approved and completes, `log_resolution` (with `join_mode: "any_completed"`) becomes `queued` and finishes the workflow.

