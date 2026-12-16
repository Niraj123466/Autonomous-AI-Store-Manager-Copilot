# Quickstart & Validation Guide: Feature 006 — Autonomous Execution

**Branch**: `006-autonomous-execution` | **Spec**: [spec.md](file:///Users/nirajvaijinathmore/Desktop/autonomous-store-manager/specs/006-autonomous-execution/spec.md) | **Plan**: [plan.md](file:///Users/nirajvaijinathmore/Desktop/autonomous-store-manager/specs/006-autonomous-execution/plan.md)

---

## 1. Prerequisites

1. PostgreSQL 16 running with Features 001–005 migrations applied.
2. Apply Feature 006 migration:
   ```bash
   cd backend && uv run alembic upgrade head
   ```
3. Seed deterministic demo store (1 store, 2 warehouses, 20 SKUs, 7 employees, 14 days sales):
   ```bash
   uv run python -m app.cli seed-demo
   ```

---

## 2. Running the Background Worker

Start the PostgreSQL-backed execution worker (`SELECT ... FOR UPDATE SKIP LOCKED` + lease recovery):
```bash
cd backend && uv run python -m app.cli run-execution-worker
```
*(In Kubernetes, this runs as a stateless worker `Deployment`, while a `CronJob` invokes `POST /api/v1/executions/scheduled-runs` on schedule to initiate periodic scans without replacing the persistent queue.)*

---

## 3. End-to-End Validation Scenarios

1. **`AUT-11` Two-Phase Shelf Replenishment**:
   - Trigger scan (`POST /api/v1/stores/{store_id}/executions/scan`) with low shelf stock + available backroom stock.
   - Verify `OperationalTask` is created and `AutonomousExecutionJob.status == "awaiting_task_completion"` with **zero** `InventoryBalance` mutation.
   - Replay `desk.task_completed` event via `POST /api/v1/stores/{store_id}/simulation/events/replay` and let the worker process the awakened job.
   - Verify `StockMovement` (`movement_type="replenishment"`, `reference_id=job.idempotency_key`), updated `InventoryBalance`, and `AutonomousExecutionJob.status == "completed"`.
2. **`AUT-13`-Before-`AUT-12` Precedence & Formal H-Approval**:
   - Seed `WH-001` shortage + `WH-002` surplus → verify `AUT-13` creates `TransferRequest` (`status="pending"`) + `HApprovalRequest` (`source_channel="autonomous_execution"`, `requested_by_user_id=None`, **zero** `ActionProposal` rows) and suppresses `AUT-12`.
   - Reject the `AUT-13` `HApprovalRequest` → verify fallback `AUT-12` creates `PurchaseRequisition` (`status="pending"`) + `HApprovalRequest`.
   - Approve via `POST /api/v1/copilot/approvals/{id}/approve` → verify `decided_by_user_id` records the approver and `AutonomousExecutionJob` transitions `awaiting_h_approval` → `queued` (unleased, never unleased `executing`), then let the worker atomically claim the `queued` job (`lease_owner`/`lease_expires_at` set), execute `PurchaseOrder` or `transfer_stock` `StockMovement`, verify persistence, and sync `AutonomousExecutionJob.status == "completed"` and `HApprovalRequest.execution_status == "completed"`.
3. **`AUT-22` Complaint Ticket Deduplication**:
   - Replay the same `desk.customer_complaint` event twice → verify exactly one `ServiceTicket` linked via `complaint_id`.
4. **`AUT-30` Overdue Task Reminders & Escalation**:
   - Advance `SimulatedClock` past reminder and escalation SLAs → verify `SimulatedNotification` (`recipient_type="employee"` for reminder, `recipient_type="manager"` or `"employee"` for escalation), `OperationalTask.escalation_level` increment, `escalated_at`, and cooldown deduplication.
5. **Pause/Resume & Worker Recovery**:
   - Pause via `POST /api/v1/stores/{store_id}/executions/pause` → verify `MonitoringState` remains `active`, existing `queued` jobs remain `queued`, new scans return `status: "skipped_paused"` with zero enqueued jobs, and `awaiting_*` jobs retain state.
   - Resume via `POST /api/v1/stores/{store_id}/executions/resume` → verify `queued` jobs are claimed and processed.
   - Simulate expired worker lease during `evaluating` (reclaimed with backoff retry) vs. `executing` (transitions to `reconciliation_required`, resolved via `/reconcile` with read-back verification).

---

## 4. Automated Test Suite

```bash
cd backend && uv run pytest tests/unit/test_autonomous_rules.py tests/integration/test_autonomous_execution_lifecycle.py tests/integration/test_autonomous_worker_recovery_and_security.py
```
