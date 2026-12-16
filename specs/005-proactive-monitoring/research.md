# Research & Design Decisions: Proactive Monitoring (Feature 005)

**Feature**: `005-proactive-monitoring` | **Date**: 2026-12-17 | **Spec**: [spec.md](file:///Users/nirajvaijinathmore/Desktop/autonomous-store-manager/specs/005-proactive-monitoring/spec.md)

---

## 1. Execution, Scheduling Boundary & Scheduled Endpoint Security (Q2 + Review #3)

- **Decision**: Support three invocation paths for monitoring evaluations—(1) on-demand Manager/Administrator API trigger, (2) `SimulatedClock` / `SimulatedEvent` replay hook in `event_replay_service.py`, and (3) an authenticated internal scheduled-trigger endpoint (`POST /api/v1/monitoring/scheduled-runs`) invokable by an external CronJob, Kubernetes CronJob, or future Feature 006 worker. Do **not** introduce a permanent background scheduler, Celery, or Redis worker in Feature 005.
- **Scheduled Endpoint Security**:
  - **Machine Auth vs. Administrator JWT**: Machine callers authenticate via `X-Monitoring-Schedule-Token` (constant-time `hmac.compare_digest` against `MONITORING_SCHEDULE_TOKEN` or `MONITORING_SCHEDULE_PREVIOUS_TOKEN` for zero-downtime rotation), resulting in `triggered_by_user_id = None` and `actor_role = "system_scheduler"` in `AuditLog`. Human `Administrator` callers may alternatively use an `Administrator` JWT (`AuthenticatedContext`), scoped strictly to their `organization_id`. `Manager` JWTs are denied (`403 Forbidden`) on `/api/v1/monitoring/scheduled-runs`.
  - **Org/Store Ownership & Allowlist**: Every scheduled request MUST specify both `organization_id` and `store_id`. The backend verifies `Store(id=store_id, organization_id=organization_id, is_active=True)` and checks optional `MONITORING_SCHEDULE_ALLOWED_ORG_IDS` / `MONITORING_SCHEDULE_ALLOWED_STORE_IDS` allowlists.
  - **Secret Redaction**: Schedule tokens are never written to logs, `AuditLog`, or API responses.
- **Rationale**: Keeps Feature 005 stateless between invocations, avoids duplicate runs across web pods, and supports zero-downtime token rotation and strict tenant isolation.

---

## 2. Concurrent Monitoring Runs & Transaction Serialization (Review #2)

- **Decision**: Serialize all monitoring evaluations, pause/resume transitions, and finding mutations per store using a PostgreSQL transaction-scoped row lock (`SELECT ... FOR UPDATE` on the store's 1:1 `monitoring_states` row, ensured via `INSERT ... ON CONFLICT DO NOTHING` before locking).
- **Transaction Boundaries & Lock Hygiene**:
  - `MonitoringRepository` methods **must not** call `db.commit()` (they only `flush()` within the service-managed transaction), ensuring the `monitoring_states` row lock is never released prematurely before run finalization and finding persistence/resolution complete.
  - `MonitoringService` owns the single transaction boundary: acquire `monitoring_states` `FOR UPDATE` lock → check `idempotency_key` (`uq_monitoring_runs_store_idempotency`) → create `MonitoringRun` → evaluate local PostgreSQL Feature 002 adapters → upsert/auto-resolve `MonitoringFinding`s → finalize `MonitoringRun` → record `AuditLog` → commit (releasing lock).
  - **No DB locks across external network I/O**: Core Feature 005 evaluators (`MON-01`, `MON-05`, `MON-07`, `MON-09`) read exclusively from local PostgreSQL adapters. Any optional remote MCP read enrichment MUST be fetched **before** acquiring the `monitoring_states` `FOR UPDATE` lock.
  - On unhandled DB/runtime failure, the transaction rolls back cleanly, releasing the lock with zero partial mutations or orphaned `running` runs. Individual adapter timeouts/errors are caught in-process, recorded as `failed`/`blocked` in `activity_results_json`, and commit without auto-resolving that activity's findings.

---

## 3. MON-01 Daily Sales Shortfall & Timezone-Aware Evaluation (Q1 + Review #5)

- **Decision**: Support configurable `mode` (`"full_day"` default, or `"prorated_intraday"`) in `PolicyRecord` (`monitoring.sales_shortfall`), with default `shortfall_threshold_pct = 10.0` and configurable `operating_start_hour` (`8`), `operating_end_hour` (`22`), and `min_elapsed_hours` (`2.0`).
- **Authoritative Store Timezone**: `Store.timezone` (IANA timezone string validated via `zoneinfo.ZoneInfo`) is the single authoritative timezone for all store date and operating-hour calculations. Server local time is **never** used.
  - Convert `sim_now` (UTC `TIMESTAMPTZ`) to `sim_local = sim_now.astimezone(ZoneInfo(store.timezone))`.
  - **`full_day` mode**: Evaluates `sim_local.date() - timedelta(days=1)` using `Store.timezone` midnight-to-midnight bounds converted to UTC for POS transaction aggregation.
  - **`prorated_intraday` mode**: Constructs timezone-aware `open_dt` and `close_dt` for `sim_local.date()` in `ZoneInfo(store.timezone)`. If `sim_local <= open_dt`, elapsed hours = `0.0` (no shortfall flagged). If `open_dt < sim_local < close_dt`, computes elapsed seconds in UTC (`(sim_local.astimezone(UTC) - open_dt.astimezone(UTC))`) over total operating seconds in UTC—handling **DST transitions** accurately—and evaluates only when `elapsed_hours >= min_elapsed_hours`. If `sim_local >= close_dt`, `elapsed_fraction = 1.0`.
  - Missing `SalesTarget` or unavailable/incomplete POS data marks `MON-01` as `blocked` without inventing targets or flagging misleading shortfalls.

---

## 4. Finding Deduplication, Out-of-Order Replay & Auto-Resolution (Q3 + Review #1)

- **Decision**:
  - Deterministic `dedup_key` per `(store_id, activity_id, target_entity_type, target_entity_id, window_key)`:
    - `MON-01`: `MON-01:store:{store_id}:{evaluation_date}`
    - `MON-05`: `MON-05:sku:{sku_id}:{scope}` (`shelf` | `total` | `warehouse:{warehouse_id}`)
    - `MON-07`: `MON-07:po:{po_id}` or `MON-07:supply_risk:{sku_id}:{po_id}`
    - `MON-09`: `MON-09:shift:{shift_date}:{role_required}`
  - Enforced by PostgreSQL partial unique index `uq_monitoring_findings_active_dedup` on `(store_id, dedup_key) WHERE status IN ('open', 'acknowledged')`.
  - **Out-of-Order Replay & Equal Simulated Timestamp Handling**:
    - `first_detected_at` and `first_detected_run_id` are immutable once created.
    - Deterministically compare incoming `(run.evaluated_at_sim_time, run.started_at)` against `(finding.last_observed_at, last_observed_run.started_at)` (where `started_at` / run sequence is strictly monotonic under the per-store `FOR UPDATE` lock):
      - **Older simulated time** (`run.evaluated_at_sim_time < finding.last_observed_at`) OR **out-of-order replay** (`is_out_of_order_replay=True`): **STALE** — never move `last_observed_at` backwards, never overwrite newer evidence, and never auto-resolve findings.
      - **Newer simulated time** (`run.evaluated_at_sim_time > finding.last_observed_at`): **FRESH** — update evidence / auto-resolve.
      - **Equal simulated time** (`run.evaluated_at_sim_time == finding.last_observed_at`, not an out-of-order/duplicate replay): if `run.started_at > last_observed_run.started_at`, it is a later successful evaluation at the same simulated timestamp (e.g., manual re-check after stock replenishment without advancing `SimulatedClock`) and **is permitted** to update evidence or auto-resolve cleared findings. Duplicate replays are blocked prior to evaluation by `idempotency_key` / `uq_simulated_events_store_key`.
    - Auto-resolution (`open`/`acknowledged` → `resolved`) occurs **only** when `activity_status == "completed"` **and** the evaluation is fresh (not stale/out-of-order) **and** `dedup_key` is absent from current detections. `blocked`/`failed`/`skipped_paused` runs **never** auto-resolve findings.
    - Auto-resolution preserves `acknowledged_by_user_id`, `acknowledged_at`, and `acknowledgement_note` while recording `resolved_at`, `resolved_run_id`, and `resolution_evidence_json`.

---

## 5. MON-07 Overdue Deliveries & Incoming Supply Risk

- **Decision**: `MON-07` evaluates two deterministic conditions via `ERPAdapter.list_purchase_orders` and `WMSAdapter.list_inventory`:
  1. **Overdue Delivery**: Open PO (`status in ('ordered', 'in_transit', 'partially_received')`) with `expected_delivery_at < sim_now`.
  2. **Incoming Supply Risk**: Open PO due within `risk_lookahead_hours` (`sim_now <= expected_delivery_at <= sim_now + risk_lookahead_hours`) for a SKU whose current total available stock is `<= reorder_level`, OR an open PO from a supplier with another active overdue PO.

---

## 6. MON-10 Deterministic Prioritization & Task/Ticket Consistency (Review #4)

- **Decision**: `MON-10` ranks three unified item sources deterministically:
  1. **Unresolved `MonitoringFinding`s**: `status IN ('open', 'acknowledged')`.
  2. **Overdue `OperationalTask`s**: `status IN ('open', 'in_progress')` AND `due_at < sim_now` (all priorities: `low`, `medium`, `high`, `critical`).
  3. **Unresolved / Overdue `ServiceTicket`s**: `status IN ('open', 'in_progress', 'escalated')` AND (`sla_due_at < sim_now` OR `status == 'escalated'` OR `priority IN ('high', 'critical')`).
- **Scoring**: Configurable `PolicyRecord` (`monitoring.prioritization`) computes `urgency_score` (0–100), `impact_score` (0–100), and `composite_priority_score = round(urgency_weight * urgency_score + impact_weight * impact_score, 2)` with deterministic tie-breaking `(-composite_priority_score, -urgency_score, -impact_score, source_type, source_id)`.

---

## 7. Policy Validation, Precedence & Invalid Policy Isolation (Review #6)

- **Decision**:
  - **Precedence**: `Store-level PolicyRecord` > `Organization-level PolicyRecord` > `Documented Default`.
  - **Validation**: Strict Pydantic v2 schemas validate all numeric bounds and enums on `PUT .../policies/{policy_key}` AND when resolving policies at evaluation time.
  - **Invalid Policy Isolation**: If a persisted `PolicyRecord` fails validation at evaluation time, the system does **not** silently fall back to defaults; it marks **only** the affected activity as `blocked` (`error_reason = "invalid_policy_configuration"`), preserves all existing findings for that activity (no auto-resolution), and allows unrelated valid activities to complete normally.

---

## 8. Copilot Integration & Untrusted-Data Safety

- **Decision**: Register three read-only tools in `CopilotToolCatalog._simulated_read_tools()`: `monitoring_list_findings`, `monitoring_get_prioritized_issues`, and `monitoring_get_status_summary`. Wrap all operational/finding text fields with `wrap_untrusted_data(..., source="monitoring_finding")` (`SEC-02`). Zero write tools are added.
