# Phase 3: Worker Orchestration, Policy Enforcement & Approval Resumption

> **Phase**: Phase 3 — C.1 Architecture Only (Zero Code, Migration, or Config Changes)  
> **Scope**: Worker Leasing & Recovery, Step Capability Invocation, H-Approval Resumption, Triggers & Scheduling, and Execution Sequence Diagram

---

## 1. Worker Orchestration, Concurrency, Leasing & Crash Recovery

Phase 3 reuses the exact **PostgreSQL-backed queue + lease pattern** proven in Phase 1/2 (`AutonomousWorkerService` + `security_ctx` functions) — **no Redis, Celery, or external message broker is introduced**.

### 1.1 Why Step-Level Claiming?
Instead of locking an entire workflow run for the duration of all steps, workers claim **individual `workflow_execution_steps` rows** in `status = 'queued'`:
- **Parallelism for free**: If step A fans out to steps B and C, both B and C become `queued` and two worker threads/pods can claim and execute them concurrently.
- **Per-store concurrency cap**: `security_ctx.worker_claim_next_workflow_step()` enforces `max_parallel_steps` (and a per-store cap) by counting active `running` steps for that `workflow_execution_id` before claiming.
- **Pause fence**: Just like `worker_claim_next_job()` in `0014_worker_claim_stage.py`, the claim function checks `autonomous_execution_states` (`status = 'paused'`) with `FOR UPDATE` so paused stores never start new steps.

### 1.2 Atomic Claim & Lease Lifecycle
1. **Claim (`SECURITY DEFINER`)**: `security_ctx.worker_claim_next_workflow_step(p_worker_id, p_lease_seconds, p_now)` selects one `workflow_execution_steps` row where `status = 'queued'` and `(next_retry_at IS NULL OR next_retry_at <= p_now)` using `FOR UPDATE SKIP LOCKED`, verifies the store is not paused, sets `status = 'running'`, `lease_owner = p_worker_id`, `lease_expires_at = p_now + lease_seconds`, and transitions the parent `workflow_executions.status` to `'running'` if it was `'queued'`.
2. **Scoped transaction**: The worker calls `security_context.set_security_context(db, organization_id=org_id, store_id=store_id, actor_role="system_worker", scope_mode="store", job_id=step_id)` so all subsequent reads/writes run under strict PostgreSQL RLS.
3. **Crash recovery (`worker_recover_expired_workflow_leases`)**:
   - Scans `workflow_execution_steps` where `status = 'running'` and `lease_expires_at < now()`.
   - **If `capability_version` is read-only or `idempotency_mode IN ('native_idempotent', 'required_key')` AND `attempt_count < max_retries`**: increments `attempt_count`, sets `status = 'queued'`, clears lease, and sets `next_retry_at = now() + backoff_base * 2^attempt_count`.
   - **If `idempotency_mode = 'non_idempotent'` (or `rw_classification = 'write'` without idempotency key)**: transitions the step and parent workflow to **`reconciliation_required`** so an operator can verify whether the external side effect occurred before any retry.
   - **If `attempt_count >= max_retries`**: marks step `failed` (`error_code = 'LEASE_EXPIRED_MAX_RETRIES'`) and evaluates `on_failure` (`fail_fast`, `continue_on_error`, or `fallback`).

---

## 2. Capability Invocation & Policy Enforcement at Every Step

The workflow engine **never** calls adapters (`SimulatedWMSAdapter`, `SimulatedERPAdapter`, `MCPTransport`) directly. Every `capability` step must go through:

```
WorkflowStepRunner
  ├─ 1. Resolve input_mapping from input_context + completed upstream steps
  ├─ 2. Resolve idempotency_key = f"wf:{execution_id}:step:{step_key}:v{attempt_or_stable}"
  └─ 3. Call CapabilityExecutionService.invoke(...)
        ├─ CapabilityRegistryService.assert_executable(...)
        ├─ JSON Schema validation (input_schema_json)
        ├─ PolicyContextBuilder.build_request(...)  [authoritative DB prices/hours/pause]
        ├─ PolicyEngine.evaluate_and_log(...)       [ALLOW | DENY | REQUIRE_APPROVAL | ALLOW_WITH_CONSTRAINTS]
        ├─ Enforce decision (create HApprovalRequest if REQUIRE_APPROVAL)
        └─ Dispatch adapter + validate output_schema_json
```

### Key Guarantees
- **Zero Policy Bypass**: Even if a manager builds a workflow with `autonomy_tier = 'auto_execute'`, if a step invokes `internal.erp.create_purchase_order` or exceeds a `PolicyDefinition` financial threshold, `PolicyEngine` deterministically returns `REQUIRE_APPROVAL` or `DENY`.
- **Policy Evaluation Audit**: Every step records `capability_version_id` and `policy_evaluation_id` on `workflow_execution_steps` for full traceability.
- **Actor Context**:
  - Scheduled and event-triggered workflows always execute under `actor_role = "system_worker"` and `channel = "autonomous_worker"`.
  - Manual initiation records and authorizes the initiating manager separately (`triggered_by_user_id` on `workflow_executions` and RBAC check at the API boundary), while background step execution runs as `system_worker` — **never impersonating a manager**.

---

## 3. Approval Handling & Workflow Resumption

When `CapabilityExecutionService.invoke()` returns `status == "awaiting_h_approval"`:
1. The step records `h_approval_request_id` and transitions to `status = 'awaiting_approval'`.
2. `h_approval_requests.workflow_execution_step_id` is linked to this step.
3. The parent `workflow_executions` transitions to `status = 'awaiting_approval'` (unless other parallel branches are still `running`, in which case it stays `running` until all active branches are either terminal or `awaiting_approval`).
4. **When a Manager/Admin acts on the approval (`HApprovalService`)**:
   - **Approved**: `HApprovalService` verifies cryptographic binding (`capability_version_id`, `canonical_arguments_hash`), re-evaluates `PolicyEngine`, and persists the formal approval decision—**it does not execute the workflow step directly from the approval API**. Instead, it transitions `workflow_execution_steps.status` back to `'queued'` (and `workflow_executions.status` to `'running'`) so the worker claims and executes the approved step asynchronously under `system_worker`, then calls `WorkflowDAGAdvancer.advance_after_step()` to enqueue downstream `ready` steps.
   - **Rejected / Expired / Invalidated**: Marks `workflow_execution_steps.status = 'failed'` (with `error_code = 'H_APPROVAL_REJECTED' | 'H_APPROVAL_EXPIRED' | 'H_APPROVAL_INVALIDATED'`) and evaluates `on_failure` (`fail_fast` → workflow `failed`, or `fallback` → activates fallback step).

---

## 4. Trigger and Scheduling Architecture

Managers configure triggers in `workflow_triggers` without writing code:

| Trigger Type | How It Fires | Idempotency Key Format |
|---|---|---|
| **Manual** (`POST /api/v1/workflows/{activity_id}/run`) | Manager clicks "Run Now" in UI or Copilot triggers it. | `manual:{activity_id}:{client_request_id}` |
| **Schedule** (`trigger_type = 'schedule'`) | `WorkflowSchedulerTick` inside the existing `AutonomousWorkerService` run loop polls due `workflow_triggers` with PostgreSQL `FOR UPDATE SKIP LOCKED` (`is_enabled = true AND next_fire_at <= eval_clock`). | `sched:{trigger_id}:{store_id}:{slot_iso}` |
| **Business Event** (`trigger_type = 'business_event'`) | Emitted synchronously/in-transaction by `MonitoringService` (when a `monitoring_findings` row is created), `EventReplayService`, or domain services into `WorkflowTriggerService.dispatch_event(org_id, store_id, event_type, payload)`. | `event:{trigger_id}:{store_id}:{source_event_id}` |

### Preventing Duplicate Runs & Trigger Storms
1. **Idempotency key**: `uq_workflow_execs_tenant_idem` guarantees the same schedule slot or business event can never create two `workflow_executions` rows.
2. **Cooldown window**: `workflow_triggers.cooldown_seconds` (e.g., `300s`) prevents rapid re-firing for noisy events.
3. **Concurrency key**: Optional `concurrency_key` (e.g., `wf_low_stock:sku:<uuid>`) prevents a second run from starting while an earlier run for the same SKU is still `queued`, `running`, or `awaiting_approval`.

---

## 5. Execution Sequence Diagram

```mermaid
sequenceDiagram
    autonumber
    participant T as Trigger / Scheduler
    participant DB as PostgreSQL (RLS)
    participant W as Worker (system_worker)
    participant DAG as WorkflowDAGAdvancer
    participant CES as CapabilityExecutionService
    participant PE as PolicyEngine
    participant HA as HApprovalService
    participant M as Store Manager (UI)

    T->>DB: Insert workflow_executions (pinned versions) + initial steps (queued)
    W->>DB: worker_claim_next_workflow_step() [SKIP LOCKED]
    DB-->>W: step_id, org_id, store_id
    W->>DB: set_security_context(org_id, store_id, system_worker)
    W->>CES: invoke(capability_key, resolved_args, idempotency_key)
    CES->>PE: evaluate_and_log(PolicyEvaluationRequest)
    PE-->>CES: REQUIRE_APPROVAL (logged to policy_evaluation_logs)
    CES->>HA: create_approval_request(bound to version + args_hash)
    CES-->>W: status = awaiting_h_approval
    W->>DB: Update step & workflow -> awaiting_approval

    M->>HA: POST /api/v1/approvals/{id}/approve
    HA->>PE: Verify binding + re-evaluate PolicyEngine
    PE-->>HA: ALLOW
    HA->>CES: Dispatch capability + db_read_back verification
    HA->>DB: Mark step completed
    HA->>DAG: advance_after_step(workflow_execution_id)
    DAG->>DB: Enqueue downstream ready steps (queued) & set workflow -> running
    W->>DB: Claim next queued step & complete workflow
```

