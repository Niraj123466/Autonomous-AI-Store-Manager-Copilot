# API Contracts: Proactive Monitoring (Feature 005)

**Base Prefix**: `/api/v1` | **Auth**: Bearer JWT (`AuthenticatedContext`, Feature 001) unless noted for scheduled trigger

---

## 1. Store Monitoring Runs & Status

### `POST /api/v1/stores/{store_id}/monitoring/runs`
Trigger an on-demand monitoring evaluation for `store_id` (`MON-01`, `MON-05`, `MON-07`, `MON-09`).
- **Auth**: `Administrator` (org scope) or `Manager` (assigned store scope).
- **Request Body** (optional):
  ```json
  {
    "activities": ["MON-01", "MON-05", "MON-07", "MON-09"],
    "idempotency_key": "manual-2026-12-17-01"
  }
  ```
  - Rejects excluded activity IDs (`MON-02`, `MON-03`, `MON-04`, `MON-06`, `MON-08`, etc.) with `422 Unprocessable Entity`.
- **Response (`200 OK` / `201 Created`)**: `MonitoringRunResponse` (`id`, `store_id`, `trigger_type`, `evaluated_at_sim_time`, `status`, `activity_results`, `findings_created`, `findings_updated`, `findings_resolved`, `started_at`, `completed_at`).

### `GET /api/v1/stores/{store_id}/monitoring/runs`
List monitoring runs for `store_id` (paginated, newest first).

### `GET /api/v1/stores/{store_id}/monitoring/state`
Return current `MonitoringState` (`active` | `paused`) and latest run summary.

### `POST /api/v1/stores/{store_id}/monitoring/pause`
Pause background/scheduled/event-driven monitoring for `store_id`.
- **Body**: `{"reason": "Inventory audit in progress"}`
- **Response (`200 OK`)**: `MonitoringStateResponse` (`status: "paused"`).

### `POST /api/v1/stores/{store_id}/monitoring/resume`
Resume proactive monitoring for `store_id`.
- **Body**: `{"reason": "Audit complete"}`
- **Response (`200 OK`)**: `MonitoringStateResponse` (`status: "active"`).

---

## 2. Authenticated Internal Scheduled Trigger

### `POST /api/v1/monitoring/scheduled-runs`
Invoked by an external CronJob, Kubernetes CronJob, or future Feature 006 worker.
- **Auth**: Distinct machine-trigger auth via `X-Monitoring-Schedule-Token` (constant-time `hmac.compare_digest` against `MONITORING_SCHEDULE_TOKEN` or `MONITORING_SCHEDULE_PREVIOUS_TOKEN` for zero-downtime rotation; recorded as `actor_role="system_scheduler"`, `triggered_by_user_id=None`), **or** an `Administrator` JWT (`AuthenticatedContext`, scoped to the Admin's `organization_id`). `Manager` JWTs are rejected (`403 Forbidden`). Tokens are never logged or returned.
- **Request Body**:
  ```json
  {
    "organization_id": "uuid",
    "store_id": "uuid",
    "idempotency_key": "cron-2026-12-17T12:00Z"
  }
  ```
  - Validates `Store(id=store_id, organization_id=organization_id, is_active=True)` ownership together and enforces optional `MONITORING_SCHEDULE_ALLOWED_ORG_IDS` / `MONITORING_SCHEDULE_ALLOWED_STORE_IDS` allowlists (`403`/`404` on mismatch).
  - Concurrent or duplicate `idempotency_key` for the same `store_id` serializes on the store's `monitoring_states` row lock and returns the existing `MonitoringRunResponse` idempotently without re-running.
  - If `MonitoringState.status == "paused"`, records/returns `status: "skipped_paused"` with zero new findings.

---

## 3. Monitoring Findings & Lifecycle

### `GET /api/v1/stores/{store_id}/monitoring/findings`
List monitoring findings for `store_id`.
- **Query Params**: `status` (`open`, `acknowledged`, `resolved`, `dismissed`), `activity_id` (`MON-01`, `MON-05`, `MON-07`, `MON-09`), `severity` (`critical`, `high`, `medium`, `low`), `limit`, `offset`.

### `GET /api/v1/stores/{store_id}/monitoring/findings/{finding_id}`
Get detailed finding record including `evidence_json`, `recommended_actions_json`, and acknowledgement/resolution history.

### `POST /api/v1/stores/{store_id}/monitoring/findings/{finding_id}/acknowledge`
Transition `open` → `acknowledged` with optional `note`.

### `POST /api/v1/stores/{store_id}/monitoring/findings/{finding_id}/dismiss`
Transition `open` | `acknowledged` → `dismissed` with optional `note`.

### `POST /api/v1/stores/{store_id}/monitoring/findings/{finding_id}/resolve`
Manually transition `open` | `acknowledged` → `resolved` with optional `note`.

---

## 4. Prioritized Issue Queue (`MON-10`)

### `GET /api/v1/stores/{store_id}/monitoring/priorities`
Compute and return the deterministic `MON-10` ranked list of:
- Unresolved `MonitoringFinding`s (`status IN ('open', 'acknowledged')`)
- Overdue `OperationalTask`s (`status IN ('open', 'in_progress')` and `due_at < sim_now`, all priorities)
- Unresolved/overdue `ServiceTicket`s (`status IN ('open', 'in_progress', 'escalated')` and (`sla_due_at < sim_now` or `status == 'escalated'` or `priority IN ('high', 'critical')`))
- **Query Params**: `limit` (default `50`), `include_tasks` (default `true`).
- **Response (`200 OK`)**:
  ```json
  {
    "store_id": "uuid",
    "evaluated_at_sim_time": "2026-12-17T12:00:00Z",
    "total_items": 5,
    "items": [
      {
        "rank": 1,
        "source_type": "monitoring_finding",
        "source_id": "uuid",
        "activity_id": "MON-05",
        "title": "Out of stock: SKU-004 (Shelf & Backroom)",
        "severity_or_priority": "critical",
        "urgency_score": 95.0,
        "impact_score": 100.0,
        "composite_priority_score": 97.0,
        "due_or_detected_at": "2026-12-17T09:00:00Z"
      }
    ]
  }
  ```

---

## 5. Monitoring Policy Endpoints

### `GET /api/v1/stores/{store_id}/monitoring/policies`
Return effective resolved monitoring policies (`monitoring.sales_shortfall`, `monitoring.stock_levels`, `monitoring.supply_risk`, `monitoring.shift_coverage`, `monitoring.prioritization`) with source (`store` | `organization` | `default`).

### `PUT /api/v1/stores/{store_id}/monitoring/policies/{policy_key}`
Update a monitoring policy (`Administrator` only) with strict Pydantic validation of numeric bounds and mode enums, persisted in `PolicyRecord` and audited.

---

## 6. Copilot Read-Only Tools (Feature 004 Integration)

Registered in `CopilotToolCatalog._simulated_read_tools()`:
- `monitoring_list_findings(store_id, status?, activity_id?, severity?)`
- `monitoring_get_prioritized_issues(store_id, limit?)`
- `monitoring_get_status_summary(store_id)`

All returned operational text fields are wrapped in `<untrusted_data>` (`SEC-02`). Zero write tools are registered for Feature 005.

