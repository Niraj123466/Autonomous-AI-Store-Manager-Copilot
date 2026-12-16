# Research & Architectural Decisions: Feature 006 — Autonomous Execution

**Branch**: `006-autonomous-execution` | **Date**: 2026-12-17 | **Spec**: [spec.md](file:///Users/nirajvaijinathmore/Desktop/autonomous-store-manager/specs/006-autonomous-execution/spec.md)

---

## 1. Reuse Audit of Features 001–005

| Feature | Reusable Components | How Feature 006 Reuses Them (Zero Duplication) |
|---|---|---|
| **001 — Platform Foundation** | `AuthenticatedContext`, `Administrator`/`Manager` RBAC, `Organization`, `Store`, `User`, `PolicyRecord`, `AuditLog`, `audit_service.record_event`, `SessionLocal` | Enforces org/store scope checks, stores configurable `autonomous.*` policies in `policy_records`, and writes append-only audit events to `audit_logs`. |
| **002 — Simulated Systems** | `SimulatedWMSAdapter`, `SimulatedERPAdapter`, `SimulatedHRAdapter`, `SimulatedTaskServiceDeskAdapter`, `SimulatedPOSAdapter`, `simulated_clock_service`, `event_replay_service`, `SKU`, `Warehouse`, `Employee`, `InventoryBalance`, `StockMovement`, `PurchaseRequisition`, `PurchaseOrder`, `TransferRequest`, `OperationalTask`, `CustomerComplaint`, `ServiceTicket` | All operational reads/writes for the five activities go through Feature 002 adapter interfaces (`interfaces.py`) and simulated-clock/event-replay services as the primary execution path (no parallel MCP write path). `TaskServiceDeskAdapter` is extended for `SimulatedNotification` (`send_notification`, `list_notifications`). |
| **003 — MCP Tool Registry** | `MCPToolService`, `CopilotToolCatalog` | Reused read-only/governance patterns only; no parallel MCP write execution path is created for `AUT-11`–`AUT-30` without an explicit requirement. |
| **004 — Conversational Copilot** | `HApprovalRequest`, `HApprovalRepository`, `HApprovalService`, `CopilotToolExecutor.execute_approved_h_action`, `wrap_untrusted_data` | `HApprovalRequest.requested_by_user_id` is already `nullable=True` and `source_channel` supports `"autonomous_execution"`. `AUT-12` and `AUT-13` create/reuse `HApprovalRequest` via `HApprovalService.create_approval_request` without fabricating `ActionProposal` rows. `HApprovalService` records the actual `decided_by_user_id` independently of request origin and syncs linked `AutonomousExecutionJob` status via an integration hook. |
| **005 — Proactive Monitoring** | `MonitoringFinding`, `MonitoringState`, `MonitoringService.verify_schedule_token` pattern | Consumes `open`/`acknowledged` `MonitoringFinding` rows (especially `MON-05` stock/shelf findings) as trigger inputs without duplicating `MON-01`–`MON-10` calculations. Reuses the dual-token `hmac.compare_digest` machine-auth pattern for `/api/v1/executions/scheduled-runs`. |

---

## 2. `ADR-031` Resolution (Confirmed): PostgreSQL-Backed Persistent Queue + Dedicated Worker

- **Decision**: Adopt a **PostgreSQL-backed persistent execution-job queue** (`autonomous_execution_jobs`) with a dedicated Python worker loop using atomic claiming (`SELECT ... FOR UPDATE SKIP LOCKED`), paired with a Kubernetes `CronJob` (invoking `/api/v1/executions/scheduled-runs`) to initiate periodic scans without replacing the persistent queue. **Redis is not required** for the initial implementation.
- **Rationale**:
  1. **Transactional Atomicity**: Enqueueing jobs inside `event_replay_service` or scan commits in the same PostgreSQL transaction as `SimulatedEvent` or `MonitoringFinding`, eliminating dual-write split-brain between Redis and PostgreSQL.
  2. **Zero New Infrastructure Bottleneck**: Reuses PostgreSQL 16 + SQLAlchemy 2.0 + Alembic while scaling horizontally across worker pods via `FOR UPDATE SKIP LOCKED`.
  3. **Kubernetes-Native (`ADR-028`)**: Worker runs as a stateless `Deployment` (`python -m app.cli run-execution-worker`), and periodic scans are triggered by a Kubernetes `CronJob`.
- **Alternatives Rejected**:
  - *Redis + Celery / RQ*: Introduces broker serialization, separate retry/dead-letter state outside PostgreSQL, and dual-write race conditions on transactional event replay.
  - *CronJob-Only (No Persistent Queue)*: Cannot support event-driven wakeup (`desk.customer_complaint`, `desk.task_completed`), per-job lease expiration, bounded backoff retries, or `awaiting_task_completion` state tracking.

---

## 3. Worker Lease Lifecycle, Recovery & Safe Stage Rules

- **Claim & Lease Acquisition**: Worker executes an atomic `UPDATE ... WHERE id = (SELECT id FROM autonomous_execution_jobs WHERE ... FOR UPDATE SKIP LOCKED LIMIT 1)` setting `status='evaluating'`, `lease_owner=<worker_id>`, `lease_expires_at = utc_now + lease_seconds`, and `started_at`.
- **Lease Renewal**: Long-running steps may renew `lease_expires_at` only while `lease_owner == current_worker_id`.
- **Stage-Specific Expired-Lease Recovery**:
  - **`evaluating`** *(pre-mutation)*: No operational write has occurred. Safe to reclaim on expired lease, increment `attempt_count`, and reschedule (`queued` with `next_retry_at` exponential backoff) if `attempt_count < max_retries`, else `failed`.
  - **`executing`** *(mutation in flight)*: An operational write may have partially or fully occurred. **Never blindly retry**; expired lease or ambiguous timeout transitions directly to `reconciliation_required`.
  - **`verifying`** *(post-mutation read-back)*: Mutation was committed and only read-back verification was interrupted. Safe to reclaim and re-run idempotent source-system read-back verification (`completed` if verified, `reconciliation_required` if missing/inconsistent).

---

## 4. `AUT-11` Two-Phase Event Lifecycle & Idempotency

- **Decision**: `AUT-11` separates **assignment** from **fulfillment verification**:
  1. `queued` → `evaluating` → creates/assigns `OperationalTask` → `awaiting_task_completion` (zero `InventoryBalance` mutation).
  2. `event_replay_service` handles `desk.task_completed` transactionally: marks `OperationalTask.status = 'completed'` and wakes/transitions the linked `AUT-11` job to `queued`/`executing` for WMS replenishment.
  3. Fulfillment step checks for an existing `StockMovement` with `(store_id, reference_id=job.idempotency_key)` before calling `SimulatedWMSAdapter.replenish_shelf`, preventing duplicate `StockMovement` rows on replay, then verifies `StockMovement` + updated `InventoryBalance` (`verifying` → `completed`).

---

## 5. `AUT-30` `SimulatedNotification`, Recipients & Escalation Reconciliation

- **Decision**:
  1. Add `simulated_notifications` table (`organization_id`, `store_id`, `task_id`, `recipient_type` [`employee` | `manager`], `recipient_employee_id`, `recipient_user_id`, `notification_type`, `escalation_level`, `idempotency_key`, `message`, `sent_at_sim_time`).
  2. Enforce **exactly one** valid recipient reference via `CHECK` constraint and composite tenant FKs; validate recipient ownership/store scope in `TaskServiceDeskAdapter.send_notification`.
  3. Reconcile `AUT-30` verification with `OperationalTask` (`status IN ('open', 'in_progress', 'completed', 'cancelled')`, `escalation_level >= 0`, `escalated_at`). Keep `AuditLog` as the immutable audit record alongside `SimulatedNotification`. *(Note: Feature 004 `CopilotToolExecutor.execute_non_h_action` line 196 `task.status != "escalated"` is flagged as a separate follow-up fix and not modified here.)*

---

## 6. `AUT-13`-Before-`AUT-12` Precedence & `HApprovalRequest` Integration

- **Precedence**: Unique shortage-resolution scope per `(organization_id, store_id, sku_id)`. While an `AUT-13` job (`queued`, `evaluating`, `awaiting_h_approval`, `executing`, `verifying`) or `TransferRequest(status='pending')` is active for a SKU, `AUT-12` is suppressed (enforced in `AutonomousRuleEngine`/`AutonomousExecutionService` and via partial unique/active-scope guard). If `AUT-13` is `rejected`, `expired`, `failed`, or `completed` with remaining net shortage (`total_available <= reorder_level`), `AUT-12` becomes eligible.
- **H-Approval Synchronization**: `HApprovalService` adds a `_sync_linked_execution_job_status` hook alongside `_sync_linked_proposal_status`. For background-originated `HApprovalRequest` (`source_channel="autonomous_execution"`), recording formal approval transitions the linked `AutonomousExecutionJob` from `awaiting_h_approval` → `queued` (unleased: `lease_owner=None`, `lease_expires_at=None`, preserving `lifecycle_stage` and `idempotency_key`). Only the `AutonomousWorkerService` may atomically claim the `queued` job, establish `lease_owner` + `lease_expires_at`, and transition it to `executing` → `verifying` → `completed` (syncing `HApprovalRequest.execution_status` on completion, failure, or `reconciliation_required`). Rejection/expiration transitions the job to `rejected`/`expired`. Duplicate approval callbacks are idempotent and never create unleased `executing` jobs or duplicate executions.

---

## 7. Distinct Per-Store Pause/Resume (`AutonomousExecutionState`)

- **Decision**: `autonomous_execution_states` (`active` | `paused`) per `(organization_id, store_id)` is independent of `monitoring_states`.
- **Consistent Semantics**:
  - `skipped_paused` is a **scan outcome** (`ExecutionScanResponse.status`), **not** a terminal `AutonomousExecutionJob.status`.
  - Existing `queued` jobs remain `queued` while paused; resume makes them claimable again.
  - New scans during pause enqueue zero jobs and return `skipped_paused`.
  - `awaiting_task_completion` and `awaiting_h_approval` jobs retain their states; no new irreversible operation may start after pause takes effect (worker re-checks `AutonomousExecutionState` inside the claim/execution boundary).
  - In-flight `executing` operations finish their current atomic step or reconcile safely.

---

## 8. Configurable Policy Validation & Demo Defaults (`ADR-036`)

Resolution order: **Store > Organization > Documented Default**. An invalid persisted `PolicyRecord` raises `InvalidAutonomousPolicyError` and blocks **only** the affected activity (`status='blocked'`, `error_code='INVALID_POLICY'`), never silently substituting defaults for invalid values and never blocking unrelated activities.

| `policy_key` | Field Constraints & Cross-Field Rules | Documented Demo Default |
|---|---|---|
| `autonomous.replenishment` | `shelf_min_qty >= 0`, `shelf_target_qty >= 1`, `shelf_min_qty < shelf_target_qty`, `backroom_min_reserve >= 0`, `cooldown_minutes >= 1`, `task_due_hours >= 1` | `shelf_min_qty=5`, `shelf_target_qty=20`, `backroom_min_reserve=0`, `cooldown_minutes=60`, `task_due_hours=2` |
| `autonomous.transfer` | `dest_min_qty >= 0`, `dest_target_qty >= 1`, `dest_min_qty < dest_target_qty`, `src_safety_buffer >= 0`, `min_transfer_qty >= 1`, `cooldown_minutes >= 1` | `dest_min_qty=10`, `dest_target_qty=25`, `src_safety_buffer=15`, `min_transfer_qty=5`, `cooldown_minutes=120` |
| `autonomous.purchasing` | `target_multiplier >= 1` (`<= 10`), `min_order_qty >= 1`, `cooldown_minutes >= 1` | `target_multiplier=2`, `min_order_qty=10`, `cooldown_minutes=240` |
| `autonomous.complaints` | Valid priority enum values (`low`/`medium`/`high`/`critical`), `sla_hours >= 1` (`<= 720`) per priority | `severity_priority={"critical":"critical","high":"high","medium":"medium","low":"low"}`, `default_queue="customer_service"`, `sla_hours={"critical":4,"high":12,"medium":24,"low":48}` |
| `autonomous.overdue_tasks` | `reminder_after_minutes >= 1`, `escalate_after_minutes > reminder_after_minutes`, `reminder_cooldown_minutes >= 1`, `escalation_cooldown_minutes >= 1`, `1 <= max_escalation_level <= 10` | `reminder_after_minutes=30`, `reminder_cooldown_minutes=60`, `escalate_after_minutes=120`, `escalation_cooldown_minutes=120`, `max_escalation_level=3` |
| `autonomous.worker` | `10 <= lease_seconds <= 3600`, `0 <= max_retries <= 10`, `1 <= backoff_base_seconds <= 600` | `lease_seconds=120`, `max_retries=3`, `backoff_base_seconds=15` |
