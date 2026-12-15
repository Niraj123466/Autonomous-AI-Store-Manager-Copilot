# Research & Design Decisions: `002-simulated-systems`

**Feature**: Simulated Supermarket Operational Systems (`PLAT-04`, `PLAT-05`, `INT-01`)  
**Date**: 2026-12-16

---

## 1. Modular Adapter Pattern (`INT-01`, Constitution Principle II)

- **Decision**: Define typed Python `Protocol` interfaces for each of the five simulated systems (`POSAdapter`, `ERPAdapter`, `WMSAdapter`, `HRAdapter`, `TaskServiceDeskAdapter`) in `app/adapters/interfaces.py`, with PostgreSQL-backed implementations (`SimulatedPOSAdapter`, etc.) in `app/adapters/simulated/`.
- **Rationale**: Keeps domain logic independent of FastAPI route handlers and allows future features (`003-mcp-tool-registry`, `005-proactive-monitoring`, `006-autonomous-execution`) and future real-system integrations to depend only on the adapter contracts.
- **Alternatives Considered**: Direct repository calls from API routes (rejected: violates Constitution Principle II & X, couples transport to persistence).

## 2. Historical `sales_records` + Live POS Transactions

- **Decision**: Preserve Feature 001's `sales_records` table untouched for the 14-day historical seed data, and add `pos_transactions`, `pos_transaction_items`, and `sales_targets` for itemized POS sales, returns, and target comparisons. POS query methods aggregate both historical `sales_records` and new `pos_transactions`/`pos_transaction_items` (with returns subtracted from net totals).
- **Rationale**: Avoids modifying or duplicating Feature 001's `sales_records` table and keeps `seed_demo_data` 14-day counts intact (`SC-002`).
- **Alternatives Considered**: Migrating `sales_records` into `pos_transactions` (rejected: alters Feature 001 schema and risks breaking Feature 001 integration tests).

## 3. Per-Store Simulated Clock (`PLAT-05`)

- **Decision**: Store one `simulated_clocks` row per `store_id` (`UNIQUE (store_id)`), defaulting to a deterministic initial timestamp (e.g., `2026-12-16T08:00:00Z`) during demo seeding. All simulated services accept an optional `sim_now` override or read `SimulatedClockService.get_current_time(db, store_id)` rather than `datetime.now(UTC)`.
- **Rationale**: Guarantees multi-store isolation (`SEC-04`), deterministic tests, and restart persistence (`PLAT-02`).
- **Alternatives Considered**: In-memory clock singleton (rejected: lost on restart, breaks multi-store isolation); global single clock (rejected in `/speckit-clarify`).

## 4. Chronological, Idempotent Event Replay (`PLAT-05`)

- **Decision**: Persist `simulated_events` with `UNIQUE (store_id, event_key)` and `status` (`pending`, `processed`, `failed`). Replay queries `pending` events ordered by `(scheduled_at ASC, created_at ASC, id ASC)` up to an optional `target_time`, using `SAVEPOINT` (`db.begin_nested()`) per event so a single event failure rolls back only that event, marks it `failed` with `error_message`, and does not corrupt prior or subsequent valid events.
- **Rationale**: Guarantees deterministic ordering, duplicate-delivery safety, out-of-order handling (processes without moving clock backward, sets `is_out_of_order=True`), and atomic per-event isolation.
- **Alternatives Considered**: Single transaction for entire replay batch (rejected: one bad event would roll back all prior valid events).

## 5. PostgreSQL Runtime Role (`app_runtime`) Grants

- **Decision**: Include explicit `GRANT SELECT, INSERT, UPDATE, DELETE ON <new_tables> TO app_runtime;` (and `GRANT SELECT, INSERT ON stock_movements TO app_runtime;` for the immutable stock ledger) in Alembic migration `0002_simulated_systems.py`.
- **Rationale**: Feature 001 enforces a restricted `app_runtime` role in PostgreSQL; omitting grants would cause runtime `permission denied` errors.

