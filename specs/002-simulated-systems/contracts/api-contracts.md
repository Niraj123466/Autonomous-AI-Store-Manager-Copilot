# API Contracts: `002-simulated-systems`

**Base Prefix**: `/api/v1/sim`  
**Auth**: Bearer JWT required on all endpoints (`get_current_context`).  
**Store Scoping**: All endpoints take `{store_id}` path parameter. `Manager` callers are restricted to `ctx.store_id == store_id` (else `403 AUTHZ_FORBIDDEN` + audit denial). `Administrator` callers may access any valid store.  
**Error Envelope**: Matches Feature 001 (`{"error": {"code": "...", "message": "...", "details": ...}}`).

---

## 1. POS Endpoints (`/api/v1/sim/stores/{store_id}/pos`)

- `GET /transactions` — List POS transactions with line items (optional `start_date`, `end_date`, `transaction_type`).
- `POST /transactions` — Record a POS `sale` or `return` with line items (uses store simulated clock if `occurred_at` omitted; validates SKUs belong to `store_id`).
- `GET /daily-summary` — Daily sales totals, returns, and sales target comparison (`actual_amount`, `target_amount`, `variance`, `shortfall_pct`) for `start_date`..`end_date` (aggregates Feature 001 `sales_records` + `pos_transactions`).
- `GET /sku-sales` — Product sales quantities and revenue by SKU/category for `start_date`..`end_date`.
- `PUT /targets/{target_date}` — Create/update daily sales target for `target_date`.

## 2. ERP Endpoints (`/api/v1/sim/stores/{store_id}/erp`)

- `GET /suppliers` — List store suppliers.
- `GET /requisitions` — List purchase requisitions (optional `status` filter).
- `POST /requisitions` — Create a purchase requisition (`sku_id`, `supplier_id`, `requested_quantity`, `reason`).
- `PATCH /requisitions/{requisition_id}/status` — Transition requisition status (`approved`, `rejected`, `converted`, `cancelled`) with state-machine validation.
- `GET /purchase-orders` — List purchase orders (optional `status`, `overdue_only` relative to simulated clock).
- `POST /purchase-orders` — Create purchase order (directly or from an approved requisition).
- `PATCH /purchase-orders/{po_id}/status` — Transition PO status (`in_transit`, `received`, `overdue`, `cancelled`). Receiving a PO atomically increments `inventory_balances` in the target warehouse and records a `receipt` `stock_movements` entry.

## 3. WMS Endpoints (`/api/v1/sim/stores/{store_id}/wms`)

- `GET /inventory` — Query warehouse inventory balances (`backroom_quantity`, `shelf_quantity`, `reserved_quantity`, `on_hand`, `available`) with optional `warehouse_id` or `sku_id` filter.
- `GET /movements` — Query immutable stock movement ledger (optional `sku_id`, `movement_type`).
- `POST /replenishments` — Move `quantity` from `backroom_quantity` to `shelf_quantity` within a warehouse (atomic, rejects insufficient backroom stock).
- `POST /transfers` — Transfer `quantity` from `from_warehouse_id` to `to_warehouse_id` for a SKU (atomic, rejects same-warehouse or insufficient available stock).
- `POST /adjustments` — Authorized inventory adjustment (`warehouse_id`, `sku_id`, `quantity_delta`, `location` [`backroom` | `shelf`], `reason`; rejects resulting negative stock).

## 4. HR Endpoints (`/api/v1/sim/stores/{store_id}/hr`)

- `GET /shifts` — List employee shifts for a date/window.
- `POST /shifts` — Schedule an employee shift (validates active same-store employee, `end_time > start_time`, no overlapping shift).
- `PATCH /shifts/{shift_id}/status` — Update shift status (`completed`, `absent`, `cancelled`).
- `GET /availability` — Query employee availability windows.
- `GET /coverage` — Deterministic shift coverage report for a date/window comparing scheduled active shifts against `shift_coverage_requirements`, returning `scheduled_count`, `required_count`, and `shortfall`.

## 5. Task & Service Desk Endpoints (`/api/v1/sim/stores/{store_id}/desk`)

- `GET /tasks` — List operational tasks (filter by `status`, `priority`, `overdue_only` relative to simulated clock).
- `POST /tasks` — Create operational task (validates optional `assigned_employee_id` belongs to `store_id`).
- `PATCH /tasks/{task_id}` — Update task status, assignee, priority, or escalate (`escalation_level += 1`, sets `escalated_at` from simulated clock).
- `GET /complaints` — List customer complaints.
- `POST /complaints` — Record customer complaint.
- `GET /tickets` — List service tickets (filter by `status`, `priority`).
- `POST /tickets` — Create service ticket (optionally linked to `complaint_id`).
- `PATCH /tickets/{ticket_id}` — Update service ticket status, priority, assignee, or queue.

## 6. Simulated Clock & Event Replay Endpoints (`/api/v1/sim/stores/{store_id}/simulation`)

- `GET /clock` — Read current simulated time and timezone for `store_id` (`Admin` or store-scoped `Manager`).
- `POST /clock/advance` — Advance simulated clock by `seconds` (> 0) or to `target_time` (> `current_sim_time`) (`Administrator` only; `403` for `Manager`).
- `POST /clock/reset` — Reset simulated clock to a specified timestamp for deterministic test setup (`Administrator` only).
- `GET /events` — List timestamped events and their processing status (`pending`, `processed`, `failed`, `is_out_of_order`) (`Admin` or store-scoped `Manager`).
- `POST /events` — Register one or more timestamped events (idempotent on `(store_id, event_key)`). (`Administrator` only).
- `POST /events/replay` — Replay pending events in chronological order (`scheduled_at ASC, created_at ASC, id ASC`), auto-advancing the store's simulated clock up to optional `target_time`, handling out-of-order events without moving the clock backward, and isolating per-event failures (`Administrator` only).

