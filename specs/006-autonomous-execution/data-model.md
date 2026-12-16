# Data Model: Feature 006 — Autonomous Execution

**Branch**: `006-autonomous-execution` | **Date**: 2026-12-17 | **Migration**: `0006_autonomous_execution.py`

---

## 1. Additive Unique Constraints on Referenced Existing Tables (Migration `0006`)

To support strict composite tenant-aware foreign keys without modifying Features 001–005 runtime code, migration `0006_autonomous_execution.py` adds supporting unique constraints where absent:
- `uq_h_approval_requests_org_store_id` on `h_approval_requests(organization_id, store_id, id)`
- `uq_operational_tasks_store_id` on `operational_tasks(store_id, id)`
- `uq_service_tickets_store_id` on `service_tickets(store_id, id)`
- `uq_employees_store_id` on `employees(store_id, id)` *(if not already present in PostgreSQL)*
- `uq_users_org_id` on `users(organization_id, id)`

---

## 2. New Tables & Entities

### 2.1 `autonomous_execution_states` (`AutonomousExecutionState`)
Per-store pause/resume control (`DASH-02`), independent of `monitoring_states`.

| Column | Type | Constraints / Notes |
|---|---|---|
| `id` | `UUID` | PK |
| `organization_id` | `UUID` | FK `organizations.id` (`RESTRICT`), not null |
| `store_id` | `UUID` | Unique, composite FK `(organization_id, store_id) -> stores(organization_id, id)` (`RESTRICT`) |
| `status` | `VARCHAR(16)` | `CHECK (status IN ('active', 'paused'))`, default `'active'` |
| `reason` | `TEXT` | Nullable |
| `paused_by_user_id` | `UUID` | FK `users.id` (`SET NULL`), nullable |
| `paused_at` | `TIMESTAMPTZ` | Nullable |
| `resumed_by_user_id` | `UUID` | FK `users.id` (`SET NULL`), nullable |
| `resumed_at` | `TIMESTAMPTZ` | Nullable |
| `updated_at` | `TIMESTAMPTZ` | Not null, `server_default=now()` |

### 2.2 `autonomous_execution_jobs` (`AutonomousExecutionJob`)
PostgreSQL-backed persistent execution queue and lifecycle state machine (`ADR-031`).

| Column | Type | Constraints / Notes |
|---|---|---|
| `id` | `UUID` | PK |
| `organization_id` | `UUID` | FK `organizations.id` (`RESTRICT`), not null |
| `store_id` | `UUID` | Composite FK `(organization_id, store_id) -> stores(organization_id, id)` (`RESTRICT`) |
| `activity_code` | `VARCHAR(16)` | `CHECK (activity_code IN ('AUT-11', 'AUT-12', 'AUT-13', 'AUT-22', 'AUT-30'))` |
| `classification` | `VARCHAR(4)` | `CHECK (classification IN ('A', 'H'))` |
| `trigger_type` | `VARCHAR(24)` | `CHECK (trigger_type IN ('scheduled', 'event_replay', 'monitoring_finding', 'manual'))` |
| `source_ref_type` | `VARCHAR(64)` | e.g., `'monitoring_finding'`, `'sku'`, `'customer_complaint'`, `'operational_task'` |
| `source_ref_id` | `VARCHAR(128)` | Stable entity/finding identifier |
| `shortage_scope_key` | `VARCHAR(128)` | Nullable; set for `AUT-12`/`AUT-13` (`sku:<sku_id>`) to enforce unique active shortage-resolution scope |
| `idempotency_key` | `VARCHAR(128)` | Unique per tenant: `UNIQUE (organization_id, store_id, idempotency_key)` |
| `status` | `VARCHAR(32)` | `CHECK (status IN ('queued', 'evaluating', 'awaiting_task_completion', 'awaiting_h_approval', 'executing', 'verifying', 'completed', 'blocked', 'failed', 'rejected', 'expired', 'reconciliation_required'))` *(Note: `skipped_paused` is a scan outcome, not a job status)* |
| `lifecycle_stage` | `VARCHAR(32)` | `'detection'`, `'eligibility'`, `'preparation'`, `'authorization'`, `'execution'`, `'verification'`, `'completion'` |
| `attempt_count` | `INTEGER` | `CHECK (attempt_count >= 0)`, default `0` |
| `max_retries` | `INTEGER` | `CHECK (max_retries >= 0)`, default `3` |
| `next_retry_at` | `TIMESTAMPTZ` | Nullable; bounded backoff schedule |
| `lease_owner` | `VARCHAR(128)` | Nullable; worker instance ID |
| `lease_expires_at` | `TIMESTAMPTZ` | Nullable; UTC wall-clock lease expiration |
| `h_approval_request_id` | `UUID` | Nullable; composite FK `(organization_id, store_id, h_approval_request_id) -> h_approval_requests(organization_id, store_id, id)` (`RESTRICT`, `MATCH SIMPLE`) |
| `linked_task_id` | `UUID` | Nullable; composite FK `(store_id, linked_task_id) -> operational_tasks(store_id, id)` (`RESTRICT`, `MATCH SIMPLE`) |
| `linked_ticket_id` | `UUID` | Nullable; composite FK `(store_id, linked_ticket_id) -> service_tickets(store_id, id)` (`RESTRICT`, `MATCH SIMPLE`) |
| `payload_json` | `JSONB` | Validated deterministic parameters & evidence snapshot |
| `verification_evidence_json` | `JSONB` | Nullable; source-system read-back verification proof |
| `error_code` | `VARCHAR(64)` | Nullable; sanitized error code |
| `error_summary` | `TEXT` | Nullable; sanitized error description |
| `triggered_at_sim_time` | `TIMESTAMPTZ` | Not null |
| `started_at` | `TIMESTAMPTZ` | Nullable |
| `completed_at` | `TIMESTAMPTZ` | Nullable |
| `created_at` | `TIMESTAMPTZ` | Not null, `server_default=now()` |
| `updated_at` | `TIMESTAMPTZ` | Not null, `server_default=now()` |

**Indexes**:
- `uq_auto_exec_jobs_tenant_idem`: `UNIQUE (organization_id, store_id, idempotency_key)`
- `uq_auto_exec_jobs_active_shortage_scope`: `UNIQUE (organization_id, store_id, shortage_scope_key) WHERE shortage_scope_key IS NOT NULL AND activity_code IN ('AUT-12', 'AUT-13') AND status IN ('queued', 'evaluating', 'awaiting_h_approval', 'executing', 'verifying', 'reconciliation_required')` *(enforces `AUT-13`/`AUT-12` mutual exclusion per SKU at DB level, including uncertain `reconciliation_required` outcomes)*
- `ix_auto_exec_jobs_claim`: `(status, next_retry_at, lease_expires_at, created_at) WHERE status IN ('queued', 'evaluating', 'executing', 'verifying')` *(supports `SKIP LOCKED` claiming and expired-lease recovery across `evaluating`, `executing`, `verifying`)*
- `ix_auto_exec_jobs_h_approval`: `(h_approval_request_id) WHERE h_approval_request_id IS NOT NULL`
- `ix_auto_exec_jobs_linked_task`: `(linked_task_id) WHERE linked_task_id IS NOT NULL`

### 2.3 `simulated_notifications` (`SimulatedNotification`)
Dedicated operational notification store for `AUT-30` reminders and escalations, supporting both `employee` and `manager` recipients.

| Column | Type | Constraints / Notes |
|---|---|---|
| `id` | `UUID` | PK |
| `organization_id` | `UUID` | FK `organizations.id` (`RESTRICT`), not null |
| `store_id` | `UUID` | Composite FK `(organization_id, store_id) -> stores(organization_id, id)` (`RESTRICT`), not null |
| `task_id` | `UUID` | Composite FK `(store_id, task_id) -> operational_tasks(store_id, id)` (`RESTRICT`), not null |
| `recipient_type` | `VARCHAR(16)` | `CHECK (recipient_type IN ('employee', 'manager'))`, not null |
| `recipient_employee_id` | `UUID` | Nullable; composite FK `(store_id, recipient_employee_id) -> employees(store_id, id)` (`RESTRICT`, `MATCH SIMPLE`) |
| `recipient_user_id` | `UUID` | Nullable; composite FK `(organization_id, recipient_user_id) -> users(organization_id, id)` (`RESTRICT`, `MATCH SIMPLE`) |
| `notification_type` | `VARCHAR(24)` | `CHECK (notification_type IN ('reminder', 'escalation'))`, not null |
| `escalation_level` | `INTEGER` | `CHECK (escalation_level >= 0)`, default `0` |
| `idempotency_key` | `VARCHAR(128)` | `UNIQUE (organization_id, store_id, idempotency_key)` |
| `message` | `TEXT` | Not null |
| `sent_at_sim_time` | `TIMESTAMPTZ` | Not null |
| `created_at` | `TIMESTAMPTZ` | Not null, `server_default=now()` |

**Check Constraint (`ck_sim_notifications_single_recipient`)**:
`(recipient_type = 'employee' AND recipient_employee_id IS NOT NULL AND recipient_user_id IS NULL) OR (recipient_type = 'manager' AND recipient_user_id IS NOT NULL AND recipient_employee_id IS NULL)`

---

## 3. State Transitions

- **Standard A-type (`AUT-22`, `AUT-30`)**: `queued` → `evaluating` → `executing` → `verifying` → `completed`
- **Two-Phase `AUT-11`**: `queued` → `evaluating` → `awaiting_task_completion` *(on `desk.task_completed`)* → `executing` → `verifying` → `completed`
- **H-type (`AUT-12`, `AUT-13`)**: `queued` → `evaluating` → `awaiting_h_approval` → *(when `HApprovalService` records approval, unleased, preserving `lifecycle_stage` and `idempotency_key`)* `queued` → *(worker atomic claim establishes `lease_owner` + `lease_expires_at`)* `executing` → `verifying` → `completed` | `rejected` | `expired` | `failed` | `blocked` | `reconciliation_required` *(Only the worker transitions jobs to `executing` with an atomic lease; approval never creates an unleased `executing` job.)*
- **Pause/Resume**: Existing `queued`, `awaiting_task_completion`, and `awaiting_h_approval` jobs retain their states when `AutonomousExecutionState.status == 'paused'`; no new scans enqueue jobs (`skipped_paused` scan outcome); worker skips claiming paused stores; resume makes `queued` jobs claimable again.
- **Expired-Lease Recovery**:
  - `evaluating` (expired lease): reclaim → `queued` (`attempt_count += 1`, `next_retry_at` backoff) if `attempt_count < max_retries`, else `failed`.
  - `executing` (expired lease or ambiguous timeout): → `reconciliation_required` (never blindly retried).
  - `verifying` (expired lease): reclaim and re-run idempotent source-system read-back verification → `completed` or `reconciliation_required`.
