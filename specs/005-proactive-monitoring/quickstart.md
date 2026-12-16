# Quickstart Validation Guide: Proactive Monitoring (Feature 005)

This guide defines the end-to-end verification scenarios for Feature 005 once implemented.

## Prerequisites

1. PostgreSQL 16 running with Alembic migrations applied through `0005_proactive_monitoring`:
   ```bash
   cd backend && alembic upgrade head
   ```
2. Demo dataset seeded (`1` org, `1` store, `2` warehouses, `20` SKUs, `7` employees, `14` days of sales) and `MONITORING_SCHEDULE_TOKEN` configured for scheduled-trigger tests.
3. Automated test environment (`pytest`) configured.

## Validation Scenarios

1. **Deterministic Detection (`MON-01`, `MON-05`, `MON-07`, `MON-09`)**:
   - Seed a sales shortfall (`full_day` and `prorated_intraday` modes), an out-of-stock SKU, a below-reorder SKU, an overdue PO + incoming supply risk PO, and an understaffed upcoming shift.
   - Trigger `POST /api/v1/stores/{store_id}/monitoring/runs` as an authenticated Manager.
   - Verify exact findings, severity levels, evidence payloads, and zero mutations in POS/WMS/ERP/HR/TaskDesk tables.

2. **Deduplication, Out-of-Order Replay & Auto-Resolution (`FR-011`, `FR-012`)**:
   - Re-run monitoring and replay duplicate events; verify zero duplicate active findings and preserved `first_detected_at`.
   - **Older Replay After Newer Evaluation**: Run a newer evaluation (`T2`), then replay an older event (`T1 < T2`) with stale/cleared data; verify `last_observed_at` does not move backwards, newer evidence is preserved, and the finding is **not** auto-resolved.
   - Acknowledge a finding, then clear the underlying condition at `T3 > T2`; run monitoring again and verify automatic transition to `resolved` with preserved acknowledgement attribution.
   - Simulate a failed/blocked adapter run or invalid `PolicyRecord` and verify existing findings for the affected activity are **not** auto-resolved while unrelated activities succeed.

3. **Concurrency & Serialization**:
   - Trigger concurrent monitoring runs for the same `store_id` (both with the same `idempotency_key` and with distinct keys); verify `monitoring_states` row-lock serialization produces zero duplicate findings, deterministic idempotent responses, and clean rollback on simulated failure.

3. **Deterministic Ranking (`MON-10`)**:
   - Call `GET /api/v1/stores/{store_id}/monitoring/priorities` with mixed findings and overdue TaskDesk tasks.
   - Verify deterministic ordering, score breakdowns, and dynamic re-ordering when `monitoring.prioritization` weights are updated.

4. **Pause/Resume & Scheduled Trigger (`FR-009`, `FR-013`)**:
   - Pause monitoring (`POST .../monitoring/pause`), invoke `POST /api/v1/monitoring/scheduled-runs` with `X-Monitoring-Schedule-Token` and `idempotency_key`, and verify `status == "skipped_paused"` with zero new findings.
   - Resume monitoring and re-invoke with a new `idempotency_key`; verify evaluation runs.

5. **Copilot Discussion & Security (`FR-015`, `FR-016`)**:
   - Ask Feature 004 Copilot about top store priorities as Store A Manager; verify accurate read-only response and `<untrusted_data>` wrapping.
   - Verify Store B Manager receives `403 Forbidden` on Store A monitoring endpoints.

## Running Automated Tests

```bash
cd backend
pytest tests/unit/test_monitoring_evaluators.py tests/unit/test_monitoring_prioritization.py
pytest tests/integration/test_monitoring_lifecycle.py tests/integration/test_monitoring_copilot_and_security.py
```

