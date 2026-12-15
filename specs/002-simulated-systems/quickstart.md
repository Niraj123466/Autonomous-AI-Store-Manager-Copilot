# Quickstart Validation Guide: `002-simulated-systems`

**Feature**: Simulated Supermarket Operational Systems (`PLAT-04`, `PLAT-05`, `INT-01`)

---

## 1. Prerequisites

- Feature 001 PostgreSQL database (`store_manager`) running with `app_runtime` and migration credentials configured in `backend/.env`.
- Python environment managed via `uv` inside `backend/`.

## 2. Database Migration & Deterministic Seed

From `backend/`:

```bash
uv run alembic upgrade head
uv run python -m app.cli seed-demo
```

Expected:
- Migration `0002_simulated_systems` applies cleanly and grants runtime permissions to `app_runtime`.
- `seed-demo` remains idempotent across repeated runs, preserving Feature 001 counts (1 store, 2 warehouses, 20 SKUs, 7 employees, 14 days of `sales_records`) and populating initial POS targets, suppliers, inventory balances across both warehouses, shifts/coverage requirements, tasks/tickets, store simulated clock, and sample replay events.

## 3. Automated Test Suite

From `backend/`:

```bash
uv run pytest
uv run ruff check src tests
uv run mypy src
```

Expected:
- All Feature 001 tests continue to pass without regression.
- Unit tests (`tests/unit/test_simulated_rules.py`) verify deterministic calculations (target variance, coverage shortfalls, stock invariants, state transitions).
- Integration tests verify:
  - POS transactions, returns, daily summaries, and SKU aggregations (`test_sim_pos.py`).
  - ERP requisitions/POs and WMS replenishments, transfers, adjustments, and negative-stock rejection (`test_sim_erp_wms.py`).
  - HR shifts, availability, coverage gaps, and Task/Service Desk lifecycle (`test_sim_hr_task_desk.py`).
  - Per-store Simulated Clock advancement, chronological Event Replay, duplicate `event_key` idempotency, out-of-order handling, and per-event rollback on failure (`test_sim_clock_replay.py`).
  - Cross-store isolation (`403`) and `Manager` denial on Admin-only clock/replay mutations (`test_sim_isolation_rbac.py`).

## 4. End-to-End Verification Flow (Simulated Day)

1. Authenticate as `Administrator` and query `GET /api/v1/sim/stores/{store_id}/simulation/clock`.
2. Register timestamped events (`pos.sale`, `wms.stock_adjustment`, `desk.customer_complaint`) and invoke `POST /api/v1/sim/stores/{store_id}/simulation/events/replay`.
3. Verify the simulated clock advanced to the last processed event's `scheduled_at`, operational balances/tickets updated deterministically, and re-running replay produces 0 duplicate mutations.
4. Authenticate as Demo `Manager` and verify read/write access to store POS/ERP/WMS/HR/Task endpoints, read-only access to `/simulation/clock` and `/simulation/events`, and `403` denial on `/simulation/clock/advance` and `/simulation/events/replay`.

