# End-to-End Demo Scenario Results

**Execution Date**: 2026-12-18  
**Environment**: Local PostgreSQL 16 (`store_manager`), FastAPI (`uvicorn` on `:8000`), React/Vite (`:5173`), Gemini (`gemini-3.5-flash-lite`), `AutonomousWorkerService` CLI.  
**Demo Store**: `STORE-001` (`FreshMart Flagship Store #001`, `b627b91d-5c2b-4380-8760-1e730d76037e`), Initial `sim_now`: `2026-12-16T13:30:00+05:30`.  
**Demo Manager**: `manager@demo.example.com` (`Manager`, assigned to `STORE-001`).

---

## Scenario A — Sales Monitoring (`MON-01` + `MON-10` + Copilot)

- **Status**: **PASS**
- **Preconditions**: Seeded 14 days of POS sales and `SalesTarget` records; `MON-01` open finding (`Daily sales shortfall on 2026-12-15 (92.0% below target)`).
- **Exact Steps Executed**:
  1. Logged in as `manager@demo.example.com` on `/login`.
  2. Verified Store Overview (`/`) KPIs and `MON-10` Prioritized Issue Queue (`MON-01` ranked #1, score `100.0`, `critical`).
  3. Inspected `/monitoring` finding detail and evidence JSON (`evaluation_date: 2026-12-15`, `net_sales: 19.95`, `daily_target: 250.00`, `shortfall_pct: 92.02`).
  4. Created Copilot conversation `"Scenario A - Sales Monitoring"` on `/copilot` and asked `"Explain our recent sales performance and the MON-01 sales shortfall finding."`
- **Relevant API Calls**: `POST /api/v1/auth/login` (`200`), `GET /api/v1/stores/.../monitoring/priorities` (`200`), `GET /api/v1/stores/.../monitoring/findings` (`200`), `POST /api/v1/copilot/conversations` (`201`), `POST /api/v1/copilot/conversations/{id}/messages` (`200`).
- **Expected vs Actual**: Grounded Copilot (`Intent: analysis`) cited exact 7-day POS daily net sales vs targets and `MON-01` finding ID/evidence. Zero console errors.
- **Cleanup**: Read-only scenario (conversation can be deleted or left in demo history).

---

## Scenario B — Inventory Monitoring and `AUT-11`

- **Status**: **PASS**
- **Preconditions**: `SKU-001` (`f9389ec9-...`) at `WH-001`: `shelf_quantity=12, backroom_quantity=30`; `WH-002` rows have `shelf_quantity=0, backroom_quantity > 0`. Zero `replenishment` stock movements.
- **Data Setup**: `POST /api/v1/sim/stores/{store_id}/wms/adjustments` (`quantity_delta: -11, location: "shelf"`, `SKU-001` at `WH-001` → `shelf_quantity=1`).
- **Exact Steps Executed**:
  1. Triggered `POST /api/v1/stores/{store_id}/executions/scan` (`activities: ["AUT-11"], process_inline: true`).
  2. Verified `AUT-11` job `0657919f-...` entered `awaiting_task_completion` (`preparation`) with `linked_task_id=6bc63879-...` and **zero** premature `replenishment` stock movements.
  3. Registered and replayed `desk.task_completed` event for `task_id=6bc63879-...`, then ran `.venv/bin/python -m app.cli run-execution-worker --max-iterations 2 --poll-interval 0.1`.
- **Database State Before / After**:
  - `OperationalTask` `6bc63879-...`: `open` → `completed`.
  - `AutonomousExecutionJob` `0657919f-...`: `awaiting_task_completion` → `completed` (`completion`).
  - `InventoryBalance` (`d8f3f308-...` at `WH-002`): `backroom_quantity: 30 → 10`, `shelf_quantity: 0 → 20`.
  - `StockMovement`: `movement_type='replenishment'`, `quantity_delta=20`.
- **Audit & Frontend Verification**: `desk.task_created`, `autonomous.aut_11.task_assigned`, `desk.task_updated` recorded; `/tasks` (`Execution Jobs` and `Operational Tasks` tabs) reflected `completed` state.
- **Note**: `MON-05` checks *total* store stock vs reorder point, so `MON-05` triggered in Scenario E when total stock was reduced below reorder point.
- **Cleanup**: Reset demo DB via `seed-demo` on a fresh DB or reverse WMS adjustment.

---

## Scenario C — Customer Complaint and `AUT-22`

- **Status**: **PASS**
- **Preconditions**: No `DEMO-CMP-001` complaint or ticket.
- **Data Setup**: `POST /api/v1/sim/stores/{store_id}/desk/complaints` (`complaint_ref: "DEMO-CMP-001"`, `severity: "high"`).
- **Exact Steps Executed**:
  1. Triggered `POST /api/v1/stores/{store_id}/executions/scan` (`activities: ["AUT-22"], idempotency_key: "demo-scenc-aut22-1", process_inline: true`).
  2. Verified 1 `ServiceTicket` created (`priority: "high"`, `status: "open"`).
  3. Re-ran `AUT-22` scan (`demo-scenc-aut22-2`) and confirmed ticket count remained `1` (no duplicate ticket).
- **Audit & Frontend Verification**: `desk.complaint_recorded` and `desk.ticket_created` in `/audit-logs`; `DEMO-CMP-001` visible in `/tasks` → `Service Tickets` tab.
- **Cleanup**: Delete test complaint/ticket or re-seed disposable demo DB.

---

## Scenario D — Overdue Task and `AUT-30`

- **Status**: **PASS**
- **Preconditions**: `sim_now = 2026-12-16T15:30:00+05:30`.
- **Data Setup**: `POST /api/v1/sim/stores/{store_id}/desk/tasks` (`task_ref: "DEMO-OVERDUE-001"`, `due_at = sim_now - 45m`, `priority: "high"`, assigned to active employee).
- **Exact Steps Executed**:
  1. Triggered `AUT-30` scan (`demo-scend-rem`, `process_inline: true`) → verified `SimulatedNotification` (`notification_type="reminder"`, `recipient_type="employee"`).
  2. Advanced simulated clock by `150m` (`2026-12-16T18:00:00+05:30`) and triggered `AUT-30` scan (`demo-scend-esc`, `process_inline: true`).
- **Database State After**:
  - `OperationalTask` `ea32d3c1-...`: `status="open"` (valid constraint status, NOT `'escalated'`), `escalation_level=1`, `escalated_at="2026-12-16T18:00:00+05:30"`.
  - `SimulatedNotification`: `reminder` (`employee`, level `0`) + `escalation` (`manager`, level `1`).
- **Frontend Verification**: Visible in `/tasks` → `Operational Tasks` and `Notifications` tabs.

---

## Scenario E — Human Approval (`AUT-13` and `AUT-12` + Rejection)

- **Status**: **PASS**
- **Data Setup**:
  - Local shortage (`AUT-13`): Adjusted `SKU-002` at `WH-001` to `shelf=0, backroom=0` while `WH-002` retained `backroom=25`.
  - Total shortage (`AUT-12`): Adjusted `SKU-003` and `SKU-004` at both `WH-001` and `WH-002` to `0`.
- **Exact Steps Executed**:
  1. Ran `MON-05` (`POST /monitoring/runs`) → **3** open `MON-05` findings created (`SKU-002`, `SKU-003`, `SKU-004`).
  2. Triggered `AUT-13` + `AUT-12` scan (`process_inline: true`) → **3** pending `HApprovalRequest` records created (`1` `AUT-13` for `SKU-002`, `2` `AUT-12` for `SKU-003`/`SKU-004`); `AUT-13` precedence prevented `AUT-12` on `SKU-002`.
  3. Confirmed `SKU-002` at `WH-001` remained `0` before approval.
  4. Approved `AUT-13` (`22ce675e-...`) and 1 `AUT-12` (`89f91be6-...`), and **rejected** the second `AUT-12` (`bb04c743-...`).
  5. Ran `run-execution-worker --max-iterations 5 --poll-interval 0.1`.
- **Database State After**:
  - `AUT-13` job: `completed` (`completion`), `SKU-002` at `WH-001` `backroom_quantity: 0 → 10` (`wms.transfer_completed`).
  - Approved `AUT-12` job: `completed` (`completion`), `erp.purchase_order_created`.
  - Rejected `AUT-12` job: `rejected` (`authorization`, `exec: not_started`).
- **Audit & Frontend Verification**: `copilot.h_approval.approved`, `copilot.h_approval.rejected`, `wms.transfer_completed`, `erp.purchase_order_created` in `/audit-logs`; all 3 approvals visible in `/approvals` (`All` filter).

---

## Scenario F — Manager and Store Memory

- **Status**: **PASS**
- **Exact Steps Executed**:
  1. Created store memory via `POST /api/v1/memory/stores` (`"Organic leafy greens misting nozzle calibrates every Tuesday at 07:15 AM."`).
  2. Started new Copilot conversation (`Scenario F Memory 1`) and asked `"When does the organic leafy greens misting nozzle calibrate?"` → Gemini cited `"every Tuesday at 07:15 AM"`.
  3. Deleted memory via `DELETE /api/v1/memory/stores/{mem_id}` (`204`).
  4. Started new Copilot conversation (`Scenario F Memory 2`) and asked the same question → Copilot reported it had no access to misting nozzle calibration schedule.
- **Cleanup**: Deleted during test (`store_memories` count = `0`).

---

## Scenario G — Pause and Resume

- **Status**: **PASS**
- **Exact Steps Executed**:
  1. Paused autonomous execution via `POST /api/v1/stores/{store_id}/executions/pause` (`status: "paused"`).
  2. Created new complaint `DEMO-CMP-PAUSE` (`medium`).
  3. Triggered `AUT-22` scan while paused → returned `200` with `status: "skipped_paused"`, `jobs_enqueued: 0`, `jobs_processed: 0`.
  4. Ran `run-execution-worker --max-iterations 1` while paused → `0` tickets created (pause fence held).
  5. Resumed via `POST /api/v1/stores/{store_id}/executions/resume` (`status: "active"`), then triggered `AUT-22` scan → `status: "completed"`, `jobs_processed: 1`, `ServiceTicket` created (`open`).
- **Audit & Frontend Verification**: `autonomous.execution_paused`, `autonomous.scan_skipped_paused`, `autonomous.execution_resumed` in `/audit-logs`; Overview displays `Execution: active (Reason: Scenario G resume)`.

