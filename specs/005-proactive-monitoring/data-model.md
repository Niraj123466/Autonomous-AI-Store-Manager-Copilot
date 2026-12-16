# Data Model: Proactive Monitoring (Feature 005)

**Feature**: `005-proactive-monitoring` | **Date**: 2026-12-17 | **Migration**: `backend/alembic/versions/0005_proactive_monitoring.py`

---

## 1. Entity Overview

Feature 005 adds three PostgreSQL tables (`monitoring_states`, `monitoring_runs`, `monitoring_findings`) and reuses `policy_records` (Feature 001/002) and `audit_logs` (Feature 001). All new tables enforce composite tenant foreign keys (`["organization_id", "store_id"] -> ["stores.organization_id", "stores.id"]`).

```text
Store (001)
 ├── 1:1 ── MonitoringState (pause/resume control)
 ├── 1:N ── MonitoringRun (evaluation audit & per-activity status)
 └── 1:N ── MonitoringFinding (deduplicated alerts: MON-01, MON-05, MON-07, MON-09)
                └── MON-10 Projection combines active MonitoringFindings + TaskDesk tasks/tickets
```

---

## 2. Table Specifications

### 2.1 `monitoring_states`

Tracks per-store proactive monitoring pause/resume state (`DASH-02`).

| Column | Type | Constraints | Notes |
|---|---|---|---|
| `id` | `UUID` | PK, default `uuid4` | |
| `organization_id` | `UUID` | FK `organizations.id`, NOT NULL | Tenant org |
| `store_id` | `UUID` | UNIQUE, NOT NULL | Composite FK `(organization_id, store_id) -> stores` |
| `status` | `VARCHAR(16)` | NOT NULL, CHECK `status IN ('active', 'paused')`, default `'active'` | Operational state |
| `reason` | `TEXT` | NULL | Optional pause/resume reason |
| `paused_by_user_id` | `UUID` | FK `users.id` ON DELETE SET NULL, NULL | Actor who paused |
| `paused_at` | `TIMESTAMPTZ` | NULL | |
| `resumed_by_user_id` | `UUID` | FK `users.id` ON DELETE SET NULL, NULL | Actor who resumed |
| `resumed_at` | `TIMESTAMPTZ` | NULL | |
| `updated_at` | `TIMESTAMPTZ` | NOT NULL, `server_default=now()` | |

---

### 2.2 `monitoring_runs`

Records every monitoring evaluation run (manual, event_replay, or scheduled) and per-activity outcomes.

| Column | Type | Constraints | Notes |
|---|---|---|---|
| `id` | `UUID` | PK, default `uuid4` | |
| `organization_id` | `UUID` | FK `organizations.id`, NOT NULL | |
| `store_id` | `UUID` | NOT NULL | Composite FK `(organization_id, store_id) -> stores` |
| `trigger_type` | `VARCHAR(24)` | NOT NULL, CHECK `trigger_type IN ('manual', 'event_replay', 'scheduled')` | Invocation source |
| `idempotency_key` | `VARCHAR(128)` | NULL | Unique per `(store_id, idempotency_key)` when non-null |
| `triggered_by_user_id` | `UUID` | FK `users.id` ON DELETE SET NULL, NULL | Null for system/schedule token |
| `evaluated_at_sim_time` | `TIMESTAMPTZ` | NOT NULL | Store's `SimulatedClock.current_sim_time` |
| `status` | `VARCHAR(24)` | NOT NULL, CHECK `status IN ('running', 'completed', 'partial_failure', 'blocked', 'failed', 'skipped_paused')` | Overall run outcome |
| `activity_results_json` | `JSONB` | NOT NULL, default `{}` | Map of `MON-01`/`05`/`07`/`09` -> `{status, detected_count, resolved_count, error}` |
| `findings_created` | `INTEGER` | NOT NULL, default `0` | |
| `findings_updated` | `INTEGER` | NOT NULL, default `0` | |
| `findings_resolved` | `INTEGER` | NOT NULL, default `0` | |
| `error_summary` | `TEXT` | NULL | |
| `started_at` | `TIMESTAMPTZ` | NOT NULL, `server_default=now()` | |
| `completed_at` | `TIMESTAMPTZ` | NULL | |

**Indexes**:
- `uq_monitoring_runs_store_idempotency` on `(store_id, idempotency_key) WHERE idempotency_key IS NOT NULL`
- `ix_monitoring_runs_store_started` on `(store_id, started_at DESC)`

---

### 2.3 `monitoring_findings`

Persisted operational issues detected by `MON-01`, `MON-05`, `MON-07`, and `MON-09`.

| Column | Type | Constraints | Notes |
|---|---|---|---|
| `id` | `UUID` | PK, default `uuid4` | |
| `organization_id` | `UUID` | FK `organizations.id`, NOT NULL | |
| `store_id` | `UUID` | NOT NULL | Composite FK `(organization_id, store_id) -> stores` |
| `activity_id` | `VARCHAR(16)` | NOT NULL, CHECK `activity_id IN ('MON-01', 'MON-05', 'MON-07', 'MON-09')` | Selected monitoring activity |
| `dedup_key` | `VARCHAR(255)` | NOT NULL | Deterministic identity for deduplication |
| `target_entity_type` | `VARCHAR(64)` | NOT NULL | e.g., `sales_day`, `sku_inventory`, `purchase_order`, `shift_window` |
| `target_entity_id` | `VARCHAR(128)` | NOT NULL | Stringified UUID or date/window key |
| `severity` | `VARCHAR(16)` | NOT NULL, CHECK `severity IN ('critical', 'high', 'medium', 'low')` | Deterministic severity |
| `status` | `VARCHAR(16)` | NOT NULL, CHECK `status IN ('open', 'acknowledged', 'resolved', 'dismissed')` | Lifecycle state |
| `title` | `VARCHAR(255)` | NOT NULL | Short summary |
| `business_impact` | `TEXT` | NOT NULL | Impact description |
| `evidence_json` | `JSONB` | NOT NULL, default `{}` | Observed metrics, policy thresholds, source IDs |
| `recommended_actions_json` | `JSONB` | NOT NULL, default `[]` | Informational next steps (never auto-executed) |
| `first_detected_run_id` | `UUID` | FK `monitoring_runs.id`, NOT NULL | |
| `last_observed_run_id` | `UUID` | FK `monitoring_runs.id`, NOT NULL | |
| `first_detected_at` | `TIMESTAMPTZ` | NOT NULL | |
| `last_observed_at` | `TIMESTAMPTZ` | NOT NULL | |
| `acknowledged_by_user_id` | `UUID` | FK `users.id` ON DELETE SET NULL, NULL | Preserved on auto-resolve |
| `acknowledged_at` | `TIMESTAMPTZ` | NULL | Preserved on auto-resolve |
| `acknowledgement_note` | `TEXT` | NULL | Preserved on auto-resolve |
| `resolved_run_id` | `UUID` | FK `monitoring_runs.id` ON DELETE SET NULL, NULL | Set on auto-resolve or manual resolve |
| `resolved_at` | `TIMESTAMPTZ` | NULL | |
| `resolution_evidence_json` | `JSONB` | NULL | Evidence confirming condition cleared |
| `dismissed_by_user_id` | `UUID` | FK `users.id` ON DELETE SET NULL, NULL | |
| `dismissed_at` | `TIMESTAMPTZ` | NULL | |
| `dismissal_note` | `TEXT` | NULL | |

**Indexes & State Transitions**:
- **Partial Unique Index**: `uq_monitoring_findings_active_dedup` on `(store_id, dedup_key) WHERE status IN ('open', 'acknowledged')`.
- **Query Index**: `ix_monitoring_findings_store_status_sev` on `(store_id, status, severity, last_observed_at DESC)`.
- **Valid Transitions**:
  - `open` → `acknowledged` (Manager/Admin)
  - `open` → `dismissed` (Manager/Admin)
  - `open` → `resolved` (Auto-resolve on successful clearing run, or manual resolve)
  - `acknowledged` → `resolved` (Auto-resolve on successful clearing run, or manual resolve; preserves `acknowledged_*` fields)
  - `acknowledged` → `dismissed` (Manager/Admin)

---

### 3. PolicyRecord Keys, Precedence & Validation (`ADR-036`)

Stored in existing `policy_records` table. Precedence: **Store-level `PolicyRecord` > Organization-level `PolicyRecord` > Documented Default**. Invalid persisted policies block only the affected activity (`invalid_policy_configuration`) without falling back silently or auto-resolving existing findings.

- **`monitoring.sales_shortfall`**:
  - Defaults: `{"mode": "full_day", "shortfall_threshold_pct": 10.0, "high_severity_pct": 20.0, "critical_severity_pct": 30.0, "operating_start_hour": 8, "operating_end_hour": 22, "min_elapsed_hours": 2.0}`
  - Field Bounds:
    - `mode`: enum `{'full_day', 'prorated_intraday'}`
    - `shortfall_threshold_pct`: float, `0.0 < value <= 100.0`
    - `high_severity_pct`: float, `0.0 < value <= 100.0`
    - `critical_severity_pct`: float, `0.0 < value <= 100.0`
    - `operating_start_hour`: int, `0 <= value <= 23`
    - `operating_end_hour`: int, `1 <= value <= 24`
    - `min_elapsed_hours`: float, `0.25 <= value <= 24.0`
  - Cross-Field Rules:
    - `shortfall_threshold_pct <= high_severity_pct <= critical_severity_pct`
    - `operating_start_hour < operating_end_hour`
    - `min_elapsed_hours <= (operating_end_hour - operating_start_hour)`
- **`monitoring.stock_levels`**:
  - Defaults: `{"out_of_stock_severity": "critical", "below_reorder_severity": "high", "shelf_low_severity": "medium", "include_warehouse_breakdown": true}`
  - Field Bounds:
    - `out_of_stock_severity`, `below_reorder_severity`, `shelf_low_severity`: enum `{'critical', 'high', 'medium', 'low'}`
    - `include_warehouse_breakdown`: boolean
- **`monitoring.supply_risk`**:
  - Defaults: `{"risk_lookahead_hours": 48, "overdue_high_hours": 24, "overdue_critical_hours": 48}`
  - Field Bounds:
    - `risk_lookahead_hours`: int, `1 <= value <= 720`
    - `overdue_high_hours`: int, `1 <= value <= 720`
    - `overdue_critical_hours`: int, `1 <= value <= 720`
  - Cross-Field Rule: `overdue_high_hours <= overdue_critical_hours`
- **`monitoring.shift_coverage`**:
  - Defaults: `{"lookahead_days": 3, "critical_deficit_ratio": 0.5}`
  - Field Bounds:
    - `lookahead_days`: int, `1 <= value <= 30`
    - `critical_deficit_ratio`: float, `0.0 < value <= 1.0`
- **`monitoring.prioritization`**:
  - Defaults: `{"severity_weights": {"critical": 100.0, "high": 75.0, "medium": 50.0, "low": 25.0}, "urgency_weight": 0.6, "impact_weight": 0.4, "overdue_task_base_urgency": 70.0, "overdue_hour_boost": 1.5, "max_urgency_score": 100.0}`
  - Field Bounds:
    - `severity_weights`: exact keys `{'critical', 'high', 'medium', 'low'}`, each float `0.0 <= value <= 100.0`
    - `urgency_weight`: float, `0.0 <= value <= 1.0`
    - `impact_weight`: float, `0.0 <= value <= 1.0`
    - `overdue_task_base_urgency`: float, `0.0 <= value <= 100.0`
    - `overdue_hour_boost`: float, `0.0 <= value <= 20.0`
    - `max_urgency_score`: float, `1.0 <= value <= 100.0`
  - Cross-Field Rule: `abs((urgency_weight + impact_weight) - 1.0) <= 1e-6`

