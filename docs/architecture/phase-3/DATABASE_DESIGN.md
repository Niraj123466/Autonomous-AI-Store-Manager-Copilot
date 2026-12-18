# Phase 3: Database Design & Migration Strategy

> **Phase**: Phase 3 — C.1 Architecture Only (Zero Migrations Created or Executed)  
> **Baseline**: Migrations `0001`–`0016` (including `activity_definitions`, `activity_versions`, `capability_definitions`, `capability_versions`, `capability_health`, `policy_definitions`, `policy_evaluation_logs`, `h_approval_requests`, `autonomous_execution_jobs`, `audit_logs`)

---

## 1. Existing Schema Reuse vs. Phase 3 Additions

Phase 3 **reuses** existing governance, identity, approval, and capability tables without duplication:
- **Reused as-is**: `activity_definitions`, `activity_versions` (from `0013`), `capability_definitions`, `capability_versions`, `capability_health`, `policy_definitions`, `policy_evaluation_logs` (from `0015`), `audit_logs`, `policy_records`, `autonomous_execution_states` (store pause fence), `simulated_clocks`, `simulated_events`.
- **Extended minimally**: `h_approval_requests` gets a nullable `workflow_execution_step_id` FK (so approvals can atomically resume a paused workflow step).
- **Added in Phase 3 (5 focused tables)**:
  1. `workflow_definitions` — Immutable-once-published DAG blueprints.
  2. `workflow_triggers` — Manager-configurable schedules, manual triggers, and business event subscriptions.
  3. `workflow_executions` — Store-scoped workflow run instances pinned to exact versions.
  4. `workflow_execution_steps` — Per-step state, lease, capability version pin, policy log link, and approval link.
  5. `generated_artifacts` — Structured outputs (reports, charts, NL activity drafts) produced by workflows or Copilot.

---

## 2. Entity-Relationship Diagram

```mermaid
erDiagram
    organizations ||--o{ workflow_definitions : "scopes_optional"
    stores ||--o{ workflow_definitions : "scopes_optional"
    activity_versions ||--o{ workflow_definitions : "binds_optional"

    organizations ||--o{ workflow_triggers : "scopes"
    stores ||--o{ workflow_triggers : "scopes_optional"
    activity_definitions ||--o{ workflow_triggers : "triggers_activity"

    stores ||--o{ workflow_executions : "runs_in"
    activity_versions ||--o{ workflow_executions : "pins_activity_ver"
    workflow_definitions ||--o{ workflow_executions : "pins_workflow_def"
    workflow_triggers ||--o{ workflow_triggers : "fired_by_optional"

    workflow_executions ||--o{ workflow_execution_steps : "contains"
    capability_versions ||--o{ workflow_execution_steps : "pins_capability_ver"
    policy_evaluation_logs ||--o| workflow_execution_steps : "audits_optional"
    h_approval_requests ||--o| workflow_execution_steps : "authorizes_optional"

    stores ||--o{ generated_artifacts : "owns"
    workflow_executions ||--o{ generated_artifacts : "produces_optional"
```

---

## 3. Detailed Table Specifications

### 3.1 `workflow_definitions`
- **Purpose**: Versioned, immutable-once-published DAG blueprint.
- **Primary Key**: `id` (`UUID`, `default=uuid.uuid4`)
- **Ownership**: `organization_id` (`UUID`, NULLABLE — `NULL` allowed only for system-seeded global templates), `store_id` (`UUID`, NULLABLE). Composite FK `(organization_id, store_id) -> stores(organization_id, id) ON DELETE RESTRICT` when `store_id IS NOT NULL`.
- **Important Columns**:
  - `workflow_key` (`VARCHAR(64)`, NOT NULL)
  - `version_number` (`INTEGER`, NOT NULL, CHECK `>= 1`)
  - `activity_version_id` (`UUID`, NULLABLE, FK `activity_versions.id ON DELETE RESTRICT`)
  - `status` (`VARCHAR(24)`, NOT NULL, default `'draft'`) — CHECK `IN ('draft', 'published', 'disabled', 'archived')`
  - `schema_version` (`INTEGER`, NOT NULL, default `1`)
  - `steps_spec_json` (`JSONB`, NOT NULL, default `'[]'`) — array of DAG step definitions (`step_key`, `step_type`, `capability_key`, `depends_on`, `when`, `join_mode`, `input_mapping`, `retry_policy`, `timeout_seconds`, `on_failure`, `fallback_step_key`)
  - `retry_policy_json` (`JSONB`, NOT NULL, default `'{}'`)
  - `max_parallel_steps` (`INTEGER`, NOT NULL, default `4`, CHECK `BETWEEN 1 AND 16`)
  - `spec_hash` (`VARCHAR(64)`, NOT NULL)
  - `created_by_user_id` (`UUID`, NULLABLE, FK `users.id ON DELETE SET NULL`)
  - `published_by_user_id` (`UUID`, NULLABLE, FK `users.id ON DELETE SET NULL`)
  - `published_at` (`TIMESTAMPTZ`, NULLABLE)
  - `created_at`, `updated_at` (`TIMESTAMPTZ`, NOT NULL, `server_default=now()`)
- **Constraints & Immutability**:
  - `uq_workflow_defs_scope_key_ver`: Unique on `(COALESCE(organization_id, zero_uuid), COALESCE(store_id, zero_uuid), workflow_key, version_number)`.
  - `BEFORE UPDATE OR DELETE` trigger blocking any `DELETE` once `OLD.status != 'draft'`, and blocking any `UPDATE` to `steps_spec_json`, `retry_policy_json`, `max_parallel_steps`, `schema_version`, `spec_hash`, `activity_version_id`, `workflow_key`, or `version_number` once `OLD.status != 'draft'`. Disabling or archiving (`published -> disabled | archived`) only updates `status` and `updated_at`, never the DAG content or `spec_hash`.
  - `REVOKE DELETE ON workflow_definitions FROM app_runtime`.
- **RLS**: `ENABLE` + `FORCE ROW LEVEL SECURITY` (`organization_id IS NULL` readable by all tenants; writes restricted to matching `organization_id` and `store_id`).

### 3.2 `workflow_triggers`
- **Purpose**: Manager-configurable triggers (manual, scheduled cron/interval, or business event subscriptions) bound to an `activity_definition_id`.
- **Primary Key**: `id` (`UUID`)
- **Ownership**: `organization_id` (`UUID`, NOT NULL), `store_id` (`UUID`, NULLABLE — `NULL` means all stores in org), composite FK `(organization_id, store_id) -> stores(organization_id, id) ON DELETE RESTRICT`.
- **Important Columns**:
  - `activity_definition_id` (`UUID`, NOT NULL, FK `activity_definitions.id ON DELETE RESTRICT`)
  - `workflow_definition_id` (`UUID`, NULLABLE, FK `workflow_definitions.id ON DELETE RESTRICT`) — optional explicit published workflow version pin; when `NULL`, the trigger resolves the published `workflow_definitions` row bound to `activity_definitions.active_version_id`. Every fired execution pins the resolved `workflow_definition_id` and `activity_version_id`.
  - `trigger_type` (`VARCHAR(24)`, NOT NULL) — CHECK `IN ('manual', 'schedule', 'business_event')`
  - `is_enabled` (`BOOLEAN`, NOT NULL, default `True`)
  - `schedule_cron` (`VARCHAR(64)`, NULLABLE) — standard 5-field cron (e.g., `'0 6 * * *'`), evaluated in store timezone
  - `schedule_clock_mode` (`VARCHAR(16)`, NOT NULL, default `'simulated'`) — CHECK `IN ('simulated', 'wall_utc')`
  - `event_type` (`VARCHAR(64)`, NULLABLE) — e.g., `'monitoring.finding.created'`, `'inventory.below_reorder'`, `'pos.shift_closed'`
  - `event_filter_json` (`JSONB`, NOT NULL, default `'{}'`) — deterministic filter (e.g., `{"department": "expiry_waste", "severity": "high"}`)
  - `default_input_json` (`JSONB`, NOT NULL, default `'{}'`)
  - `cooldown_seconds` (`INTEGER`, NOT NULL, default `300`, CHECK `>= 0`) — prevents trigger storms
  - `last_fired_at` (`TIMESTAMPTZ`, NULLABLE)
  - `next_fire_at` (`TIMESTAMPTZ`, NULLABLE)
  - `created_by_user_id` (`UUID`, NULLABLE, FK `users.id ON DELETE SET NULL`)
  - `created_at`, `updated_at` (`TIMESTAMPTZ`, NOT NULL)
- **Constraints & Indexes**:
  - `ck_wf_triggers_schedule_requires_cron`: `(trigger_type != 'schedule') OR (schedule_cron IS NOT NULL)`
  - `ck_wf_triggers_event_requires_type`: `(trigger_type != 'business_event') OR (event_type IS NOT NULL)`
  - `ix_wf_triggers_due_schedule`: `(is_enabled, trigger_type, next_fire_at)` where `is_enabled = true AND trigger_type = 'schedule'`
  - `ix_wf_triggers_event_lookup`: `(organization_id, event_type, is_enabled)` where `is_enabled = true AND trigger_type = 'business_event'`
- **RLS**: `ENABLE` + `FORCE ROW LEVEL SECURITY` scoped to `organization_id` and `store_id`.

### 3.3 `workflow_executions`
- **Purpose**: Persistent, lease-recoverable runtime instance of a workflow run in a specific store.
- **Primary Key**: `id` (`UUID`)
- **Ownership**: `organization_id` (`UUID`, NOT NULL), `store_id` (`UUID`, NOT NULL), composite FK `(organization_id, store_id) -> stores(organization_id, id) ON DELETE RESTRICT`.
- **Important Columns**:
  - `activity_definition_id` (`UUID`, NULLABLE, FK `activity_definitions.id ON DELETE RESTRICT`)
  - `activity_version_id` (`UUID`, NULLABLE, FK `activity_versions.id ON DELETE RESTRICT`)
  - `workflow_definition_id` (`UUID`, NOT NULL, FK `workflow_definitions.id ON DELETE RESTRICT`)
  - `workflow_trigger_id` (`UUID`, NULLABLE, FK `workflow_triggers.id ON DELETE SET NULL`)
  - `trigger_type` (`VARCHAR(24)`, NOT NULL) — CHECK `IN ('manual', 'schedule', 'business_event', 'copilot', 'event_replay')`
  - `triggered_by_user_id` (`UUID`, NULLABLE, FK `users.id ON DELETE SET NULL`)
  - `idempotency_key` (`VARCHAR(128)`, NOT NULL)
  - `concurrency_key` (`VARCHAR(128)`, NULLABLE) — optional mutual-exclusion key (e.g., `wf:low_stock:sku:<uuid>`) to prevent overlapping runs for the same entity
  - `status` (`VARCHAR(32)`, NOT NULL, default `'queued'`) — CHECK `IN ('queued', 'running', 'awaiting_approval', 'paused_blocked', 'completed', 'failed', 'cancelled', 'reconciliation_required')`
  - `input_context_json` (`JSONB`, NOT NULL, default `'{}'`)
  - `output_result_json` (`JSONB`, NULLABLE)
  - `error_code` (`VARCHAR(64)`, NULLABLE), `error_summary` (`TEXT`, NULLABLE)
  - `triggered_at_sim_time` (`TIMESTAMPTZ`, NOT NULL)
  - `started_at`, `completed_at`, `created_at`, `updated_at` (`TIMESTAMPTZ`)
- **Constraints & Indexes**:
  - `uq_workflow_execs_tenant_idem`: `UNIQUE (organization_id, store_id, idempotency_key)`
  - `uq_workflow_execs_active_concurrency`: Partial unique index on `(organization_id, store_id, concurrency_key)` where `concurrency_key IS NOT NULL AND status IN ('queued', 'running', 'awaiting_approval', 'paused_blocked')`
  - `uq_workflow_execs_id_org_store`: `UNIQUE (id, organization_id, store_id)` — target for `workflow_execution_steps` composite FK so steps cannot cross tenants.
  - `ix_workflow_execs_store_status`: `(organization_id, store_id, status, created_at DESC)`
- **RLS**: `ENABLE` + `FORCE ROW LEVEL SECURITY` scoped to `organization_id` and `store_id`.

### 3.4 `workflow_execution_steps`
- **Purpose**: Per-step DAG node state, worker lease, idempotency, capability version pin, policy evaluation link, and H-approval linkage.
- **Primary Key**: `id` (`UUID`)
- **Ownership**: `organization_id` (`UUID`, NOT NULL), `store_id` (`UUID`, NOT NULL).
- **Important Columns**:
  - `workflow_execution_id` (`UUID`, NOT NULL)
  - `step_key` (`VARCHAR(64)`, NOT NULL)
  - `step_type` (`VARCHAR(24)`, NOT NULL) — CHECK `IN ('capability', 'condition')`
  - `capability_key` (`VARCHAR(160)`, NULLABLE)
  - `capability_version_id` (`UUID`, NULLABLE, FK `capability_versions.id ON DELETE RESTRICT`)
  - `policy_evaluation_id` (`UUID`, NULLABLE, FK `policy_evaluation_logs.id ON DELETE SET NULL`)
  - `h_approval_request_id` (`UUID`, NULLABLE, FK `h_approval_requests.id ON DELETE RESTRICT`)
  - `status` (`VARCHAR(32)`, NOT NULL, default `'pending'`) — CHECK `IN ('pending', 'queued', 'running', 'awaiting_approval', 'completed', 'skipped', 'failed', 'reconciliation_required', 'cancelled')`
  - `attempt_count` (`INTEGER`, NOT NULL, default `0`, CHECK `>= 0`)
  - `max_retries` (`INTEGER`, NOT NULL, default `0`, CHECK `>= 0`)
  - `next_retry_at` (`TIMESTAMPTZ`, NULLABLE)
  - `lease_owner` (`VARCHAR(128)`, NULLABLE)
  - `lease_expires_at` (`TIMESTAMPTZ`, NULLABLE)
  - `idempotency_key` (`VARCHAR(128)`, NOT NULL)
  - `step_spec_snapshot_json` (`JSONB`, NOT NULL, default `'{}'`) — immutable declarative snapshot of the step's configuration from `workflow_definitions.steps_spec_json` at execution creation time
  - `input_json` (`JSONB`, NOT NULL, default `'{}'`)
  - `output_json` (`JSONB`, NULLABLE)
  - `verification_evidence_json` (`JSONB`, NULLABLE)
  - `error_code` (`VARCHAR(64)`, NULLABLE), `error_summary` (`TEXT`, NULLABLE)
  - `started_at`, `completed_at`, `created_at`, `updated_at` (`TIMESTAMPTZ`)
- **Constraints & Indexes**:
  - `fk_wf_exec_steps_parent_scope`: Composite FK `(workflow_execution_id, organization_id, store_id) -> workflow_executions(id, organization_id, store_id) ON DELETE CASCADE`
  - `uq_wf_exec_steps_exec_key`: `UNIQUE (workflow_execution_id, step_key)`
  - `uq_wf_exec_steps_tenant_idem`: `UNIQUE (organization_id, store_id, idempotency_key)`
  - `ix_wf_exec_steps_claim`: `(status, next_retry_at, lease_expires_at, created_at)` where `status IN ('queued', 'running')`
  - `ix_wf_exec_steps_h_approval`: `(h_approval_request_id)` where `h_approval_request_id IS NOT NULL`
- **RLS**: `ENABLE` + `FORCE ROW LEVEL SECURITY` scoped to `organization_id` and `store_id`.

### 3.5 `generated_artifacts` & `h_approval_requests` Extension
- **`generated_artifacts`**: Stores structured workflow/Copilot outputs (`sql_query_result`, `report`, `chart_spec`, `activity_draft`, `export`) with `organization_id`, `store_id`, `source_type`, `source_id`, `artifact_payload_json`, and `FORCE ROW LEVEL SECURITY`.
- **`h_approval_requests` extension**: Add nullable `workflow_execution_step_id` (`UUID`, FK `workflow_execution_steps.id ON DELETE SET NULL`) so `HApprovalService.approve_and_execute()` can immediately locate and resume the waiting step and workflow execution.

---

## 4. Migration and Backward-Compatibility Strategy

### 4.1 Strictly Additive Migrations
Phase 3 migrations (`0017+`) will be **100% additive**:
- Create `workflow_definitions`, `workflow_triggers`, `workflow_executions`, `workflow_execution_steps`, `generated_artifacts`.
- Add `workflow_execution_step_id` to `h_approval_requests`.
- Add `security_ctx.worker_claim_next_workflow_step(...)` and `security_ctx.worker_recover_expired_workflow_leases(...)` functions.
- **Do not** alter or drop `autonomous_execution_jobs`, `monitoring_findings`, `ck_auto_exec_jobs_activity`, or `ck_monitoring_findings_activity_id` during C.2/C.3.

### 4.2 Legacy `MON`/`AUT` Coexistence
- Existing `MON-01`, `MON-05`, `MON-07`, `MON-09`, `MON-10` and `AUT-11`, `AUT-12`, `AUT-13`, `AUT-22`, `AUT-30` continue running through `MonitoringService` and `AutonomousWorkerService` (`autonomous_execution_jobs`) with **zero behavioral changes**.
- `AutonomousWorkerService.run_loop()` can poll both `worker_claim_next_job()` (legacy `AUT-*`) and `worker_claim_next_workflow_step()` (Phase 3 workflows) in the same worker process, or run as a dedicated worker loop, sharing the same PostgreSQL connection pool and `security_ctx` pattern.
- **Future cutover (optional, post-Phase 3)**: Once workflow parity is proven, legacy `AUT-*` activities can be backed by seeded `workflow_definitions` without breaking any API or `h_approval_requests` contracts.

