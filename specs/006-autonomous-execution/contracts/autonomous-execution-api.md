# API & Adapter Contracts: Feature 006 — Autonomous Execution

**Base Prefix**: `/api/v1` | **Auth**: Bearer JWT (`AuthenticatedContext`, Feature 001) unless noted for scheduled trigger

---

## 1. Store Autonomous Execution Scans, Jobs & Pause/Resume

### `POST /api/v1/stores/{store_id}/executions/scan`
Enqueue and/or trigger a deterministic autonomous execution scan for `store_id` (`AUT-11`, `AUT-12`, `AUT-13`, `AUT-22`, `AUT-30`).
- **Auth**: `Administrator` (org scope) or `Manager` (assigned store scope).
- **Request Body** (optional):
  ```json
  {
    "activities": ["AUT-11", "AUT-12", "AUT-13", "AUT-22", "AUT-30"],
    "idempotency_key": "scan-2026-12-17T14:00Z",
    "process_inline": false
  }
  ```
  - Rejects excluded activity IDs (`AUT-14`–`AUT-21`, `AUT-23`–`AUT-29`) with `422 Unprocessable Entity`.
  - If `AutonomousExecutionState.status == "paused"`, returns `200 OK` with `ExecutionScanResponse(status="skipped_paused", jobs_enqueued=0, jobs_deduplicated=0, jobs_processed=0, jobs=[])` without enqueuing or mutating jobs.
- **Response (`200 OK` / `201 Created`)**: `ExecutionScanResponse` (`store_id`, `status` [`completed` | `partial_failure` | `skipped_paused`], `jobs_enqueued`, `jobs_deduplicated`, `jobs_processed`, `jobs`).

### `GET /api/v1/stores/{store_id}/executions/jobs`
List `AutonomousExecutionJob` records for `store_id` (paginated, newest first).
- **Query Params**: `status`, `activity_code` (`AUT-11`..`AUT-30`), `classification` (`A` | `H`), `limit`, `offset`.

### `GET /api/v1/stores/{store_id}/executions/jobs/{job_id}`
Get full `AutonomousExecutionJob` detail including `payload_json`, `verification_evidence_json`, `h_approval_request_id`, `linked_task_id`, `linked_ticket_id`, `lease_owner`, `lease_expires_at`, and `error_summary`.

### `POST /api/v1/stores/{store_id}/executions/jobs/{job_id}/reconcile`
Manually reconcile a job in `reconciliation_required` state.
- **Auth**: `Administrator` (org scope) or `Manager` (assigned store scope).
- **Request Body**:
  ```json
  {
    "resolution": "confirm_completed",
    "operator_note": "Verified StockMovement SM-123 in WMS after worker timeout.",
    "source_reference_id": "idem-key-or-movement-id"
  }
  ```
  - `resolution`: `"confirm_completed"` | `"mark_failed"`.
  - For `"confirm_completed"`, backend **must** perform source-system read-back verification (`StockMovement`, `PurchaseOrder`, `ServiceTicket`, or `OperationalTask` + `SimulatedNotification`) and attach verified evidence before transitioning to `completed`; if verification fails, returns `409 Conflict` (`RECONCILIATION_VERIFICATION_FAILED`).
  - Records `AuditLog` event with `actor_user_id` and `operator_note`.

### `GET /api/v1/stores/{store_id}/executions/state`
Return current `AutonomousExecutionState` (`active` | `paused`) and queue depth summary (`queued`, `awaiting_task_completion`, `awaiting_h_approval`, `reconciliation_required`).

### `POST /api/v1/stores/{store_id}/executions/pause`
Pause autonomous execution for `store_id` (`DASH-02`), independent of `MonitoringState`.
- **Body**: `{"reason": "Physical inventory count in progress"}`
- **Behavior**: Existing `queued`, `awaiting_task_completion`, and `awaiting_h_approval` jobs retain their states; new scans return `skipped_paused`; worker stops claiming new jobs or starting new irreversible operations for `store_id`.

### `POST /api/v1/stores/{store_id}/executions/resume`
Resume autonomous execution for `store_id`, making eligible `queued` jobs (including approved H-type jobs) claimable by the worker again.

> **H-Approval Synchronization Contract (`POST /api/v1/copilot/approvals/{approval_id}/approve`)**: When approving a background-originated `HApprovalRequest` (`source_channel="autonomous_execution"`), `HApprovalService` commits `approval_status="approved"` and transitions the linked `AutonomousExecutionJob` from `awaiting_h_approval` → `queued` (unleased, preserving `lifecycle_stage` and `idempotency_key`). Only the worker claims the `queued` job, establishes `lease_owner` + `lease_expires_at`, transitions to `executing` → `verifying` → `completed`, and syncs `HApprovalRequest.execution_status`. Duplicate approval callbacks are idempotent.

---

## 2. Authenticated Internal Scheduled Trigger

### `POST /api/v1/executions/scheduled-runs`
Invoked by a Kubernetes `CronJob` or external scheduler to initiate periodic scans (enqueues jobs into `autonomous_execution_jobs`; does not replace the persistent worker queue).
- **Auth**: Machine-trigger auth via `X-Execution-Schedule-Token` (constant-time `hmac.compare_digest` against `EXECUTION_SCHEDULE_TOKEN` / `EXECUTION_SCHEDULE_PREVIOUS_TOKEN`) **or** `Administrator` JWT. `Manager` JWTs are rejected (`403 Forbidden`).
- **Scope**: Validates `(organization_id, store_id)` ownership and optional allowlists; respects `AutonomousExecutionState.status == "paused"`.

---

## 3. Policies & Simulated Notifications

### `GET /api/v1/stores/{store_id}/executions/policies`
Return effective `autonomous.*` policies (`autonomous.replenishment`, `autonomous.transfer`, `autonomous.purchasing`, `autonomous.complaints`, `autonomous.overdue_tasks`, `autonomous.worker`) with resolution source (`store` | `organization` | `default`).

### `PUT /api/v1/stores/{store_id}/executions/policies/{policy_key}`
Upsert store-level `PolicyRecord` (`Administrator` or authorized `Manager`) with strict Pydantic validation (`422` on invalid numeric/cross-field values; never silently falls back to defaults for invalid records).

### `GET /api/v1/stores/{store_id}/executions/notifications`
List `SimulatedNotification` records for `store_id` (filterable by `task_id`, `notification_type`, `recipient_type`).

---

## 4. Adapter & Event Replay Extensions

### `TaskServiceDeskAdapter` Extension (`backend/src/app/adapters/interfaces.py`)
- `send_notification(*, store_id: uuid.UUID, task_id: uuid.UUID, recipient_type: str, recipient_employee_id: uuid.UUID | None = None, recipient_user_id: uuid.UUID | None = None, notification_type: str, escalation_level: int, idempotency_key: str, message: str, sent_at_sim_time: datetime, actor_user_id: uuid.UUID | None = None, actor_role: str | None = None) -> dict[str, Any]`
  - Validates `recipient_type` (`'employee'` | `'manager'`), enforces **exactly one** recipient ID, verifies employee belongs to `store_id` or Manager/Admin user belongs to `organization_id` (and `store_id` for `Manager`), and enforces `(organization_id, store_id, idempotency_key)` uniqueness.
- `list_notifications(*, store_id: uuid.UUID, task_id: uuid.UUID | None = None, notification_type: str | None = None, recipient_type: str | None = None) -> list[dict[str, Any]]`

### `SimulatedEvent` Hook (`desk.task_completed`)
- `event_type = "desk.task_completed"`, `payload = {"task_id": "<uuid>" | "task_ref": "<str>", "completed_by_employee_id": "<uuid>"}`.
- Executed transactionally inside Feature 002's `event_replay_service`: marks `OperationalTask.status = "completed"` and wakes/transitions any linked `AUT-11` `AutonomousExecutionJob` from `awaiting_task_completion` to `queued` (ready for worker `executing` -> `verifying` -> `completed`).
