# Phase 1: Database & Versioning Design

> **Phase**: Phase 1 — Design & Planning Only (Zero Code or DB Modifications)
> **Status**: Proposed Design for Review
> **Verified Baseline**: 41 PostgreSQL tables across 8 Alembic migrations (`0001`–`0008`), SQLAlchemy 2.0, PostgreSQL 15+

---

## 1. Document Conventions & Verification Epistemology

This document strictly separates:
- **Verified Current Implementation**: Directly observed in `backend/src/app/models/`, `backend/alembic/versions/`, and `backend/src/app/services/`.
- **Proposed Future Design**: New tables, columns, constraints, and JSONB contracts proposed for Phase 1+.
- **Assumptions / Open Questions / Risks / Decisions Requiring Review**: Explicitly called out in Section 7.

---

## 2. Complete Existing Database Inventory (Verified — 41 Tables)

All 41 tables were verified against `backend/src/app/models/__init__.py` and `backend/alembic/versions/0001`–`0008`.

### 2.1 Platform, Auth, Reference & Governance (11 Tables — Migration `0001`)

| Table | Responsibility | Org/Store Scoping | Key FKs & Composite FKs | Unique / Check Constraints & Indexes | JSONB Columns | Phase 1+ Disposition |
|---|---|---|---|---|---|---|
| `organizations` | Root tenant entity | Root (`id`) | — | `uq_organizations_code(code)` | — | **Preserve** |
| `stores` | Storefront under an org | `organization_id` | `organization_id -> organizations.id` | `uq_stores_org_code(organization_id, code)`, `uq_stores_org_id(organization_id, id)` | — | **Preserve** |
| `users` | Auth principals (`Administrator`, `Manager`) | `organization_id`, nullable `store_id` | `(organization_id, store_id) -> stores(organization_id, id)` | `ck_users_role_valid`, `ck_users_manager_requires_store`, `ix_users_email` (UQ), `uq_users_id_org(id, organization_id)` (added in `0006`) | `preferences_json` | **Preserve** |
| `user_sessions` | Live session state for JWT validation | Via `user_id` | `user_id -> users.id` (CASCADE) | `ix_user_sessions_user_id_active`, `ix_user_sessions_expires_at` | — | **Preserve** |
| `refresh_tokens` | Single-use rotated refresh tokens | Via `session_id` | `session_id -> user_sessions.id` (CASCADE), `replaced_by_token_id -> refresh_tokens.id` | `ix_refresh_tokens_token_hash` (UQ), `ix_refresh_tokens_session_id` | — | **Preserve** |
| `warehouses` | Store backroom/sales-floor locations | `store_id` | `store_id -> stores.id` | `uq_warehouses_store_code(store_id, code)`, `uq_warehouses_store_id(store_id, id)` | — | **Preserve** |
| `skus` | Product catalog & reorder thresholds | `store_id` | `store_id -> stores.id` | `uq_skus_store_sku_code(store_id, sku_code)`, `uq_skus_store_id(store_id, id)`, non-neg price/reorder checks | — | **Preserve** |
| `employees` | Store staff directory | `store_id` | `store_id -> stores.id` | `uq_employees_store_employee_code`, `uq_employees_store_id(store_id, id)` | — | **Preserve** |
| `sales_records` | Historical daily SKU sales | `store_id` | `store_id -> stores.id`, `(store_id, sku_id) -> skus(store_id, id)` | `uq_sales_records_store_external_ref`, `ix_sales_records_store_date` | — | **Preserve** |
| `policy_records` | Org/store JSONB policy key-value store | `organization_id`, nullable `store_id` | `(organization_id, store_id) -> stores(organization_id, id)`, `updated_by_user_id -> users.id` | `uq_policy_records_scope_key(organization_id, store_id, policy_key)` (`NULLS NOT DISTINCT`) | `policy_value_json` | **Extend / Reuse** as execution & department policy store |
| `audit_logs` | Append-only security & ops audit trail | Nullable `organization_id`, `store_id` | `organization_id -> organizations.id`, `store_id -> stores.id`, `actor_user_id -> users.id` (`SET NULL`) | `trg_audit_logs_append_only` (`BEFORE UPDATE OR DELETE`), `REVOKE UPDATE, DELETE, TRUNCATE`, `app_runtime` has `SELECT, INSERT` only; `ix_audit_logs_store_visibility`, `ix_audit_logs_occurred_at`, `ix_audit_logs_event_type` | `details_json` | **Reuse** (add correlation/workflow metadata in `details_json` or optional nullable columns) |

### 2.2 Simulated Operational Systems (16 Tables — Migration `0002`)

| Table | Responsibility | Org/Store Scoping | Key FKs & Composite FKs | Notable Constraints / Indexes | JSONB | Disposition |
|---|---|---|---|---|---|---|
| `pos_transactions` | POS sale/return headers | `store_id` | `store_id -> stores.id` | `uq_pos_transactions_store_ref`, `ck_pos_transactions_type` | — | **Preserve** |
| `pos_transaction_items` | POS line items | `store_id` | `(store_id, transaction_id) -> pos_transactions`, `(store_id, sku_id) -> skus` | `ck_pos_items_quantity_positive` | — | **Preserve** |
| `sales_targets` | Daily store sales targets | `store_id` | `store_id -> stores.id` | `uq_sales_targets_store_date` | — | **Preserve** |
| `suppliers` | Store supplier master | `store_id` | `store_id -> stores.id` | `uq_suppliers_store_code`, `uq_suppliers_store_id` | — | **Preserve** |
| `purchase_requisitions` | Internal PRs before PO | `store_id` | `(store_id, sku_id) -> skus`, `(store_id, supplier_id) -> suppliers` | `uq_purchase_req_store_ref`, `ck_purchase_req_status` | — | **Preserve** |
| `purchase_orders` | Supplier POs | `store_id` | `requisition_id -> purchase_requisitions`, `(store_id, sku_id)`, `(store_id, supplier_id)` | `uq_purchase_orders_store_po_number`, `ck_purchase_orders_status` | — | **Preserve** |
| `inventory_balances` | Shelf/backroom/reserved qty per WH+SKU | `store_id` | `(store_id, warehouse_id) -> warehouses`, `(store_id, sku_id) -> skus` | `uq_inv_bal_store_wh_sku`, `ck_inv_bal_reserved_lte_on_hand` | — | **Preserve** |
| `stock_movements` | Immutable inventory ledger | `store_id` | `(store_id, sku_id) -> skus`, warehouse FKs | `app_runtime` has `SELECT, INSERT` only | — | **Preserve** |
| `employee_shifts` | Scheduled shifts | `store_id` | `(store_id, employee_id) -> employees` | `ck_employee_shifts_time_range`, `ck_employee_shifts_status` | — | **Preserve** |
| `employee_availability` | Staff availability windows | `store_id` | `(store_id, employee_id) -> employees` | `ck_employee_avail_time_range` | — | **Preserve** |
| `shift_coverage_requirements` | Minimum staff per role/window | `store_id` | `store_id -> stores.id` | `uq_shift_cov_store_window_role` | — | **Preserve** |
| `operational_tasks` | Floor tasks assigned to staff | `store_id` | `(store_id, assigned_employee_id) -> employees` | `uq_operational_tasks_store_ref`, `uq_operational_tasks_store_id` | — | **Preserve** |
| `customer_complaints` | Customer complaint intake | `store_id` | `store_id -> stores.id` | `uq_customer_complaints_store_ref`, `uq_customer_complaints_store_id` | — | **Preserve** |
| `service_tickets` | Customer service tickets | `store_id` | `(store_id, complaint_id) -> customer_complaints`, `(store_id, assigned_employee_id) -> employees` | `uq_service_tickets_store_ref`, `uq_service_tickets_store_id` | — | **Preserve** |
| `simulated_clocks` | Per-store deterministic sim clock | `store_id` | `store_id -> stores.id`, `last_advanced_by_user_id -> users` | `uq_simulated_clocks_store_id` | — | **Preserve** |
| `simulated_events` | Scheduled replayable sim events | `store_id` | `store_id -> stores.id` | `uq_simulated_events_store_key`, `ix_simulated_events_store_status_sched` | `payload_json` | **Preserve** |

### 2.3 MCP, Copilot, Monitoring, Autonomous Execution & Memory (14 Tables — Migrations `0003`–`0007`)

| Table | Responsibility | Org/Store Scoping | Key FKs & Composite FKs | Notable Constraints / Indexes | JSONB | Disposition |
|---|---|---|---|---|---|---|
| `mcp_servers` | External MCP server registry | `organization_id`, nullable `store_id` | `(organization_id, store_id) -> stores` | Partial UQs on `(org, store, name)` and `(org, store, config_key)` where `deleted_at IS NULL`; `uq_mcp_servers_id_org`, `uq_mcp_servers_id_org_store` | `auth_config_json`, `server_capabilities_json` | **Extend** (add `tenant_context_mode` in Phase 1/2) |
| `mcp_tools` | Discovered & governed MCP tools | `organization_id`, nullable `store_id` | `(server_id, organization_id) -> mcp_servers`, `(server_id, org_id, store_id) -> mcp_servers` | `ck_mcp_tools_active_requires_approved_valid`, `uq_mcp_tools_server_name` | `input_schema_json`, `output_schema_json`, `action_policy_json` | **Reuse** (links into capability governance) |
| `conversations` | Copilot chat sessions | `organization_id`, nullable `store_id` | `(organization_id, store_id) -> stores`, `user_id -> users` | `ck_conversations_status`, `ix_conversations_user_scope` | — | **Preserve** |
| `conversation_messages` | Chat turns & tool evidence | Via `conversation_id` | `conversation_id -> conversations.id` (CASCADE) | Partial UQ `uq_conv_messages_conv_idem` | `evidence_json` | **Preserve** |
| `h_approval_requests` | Formal H-type human approvals | `organization_id`, `store_id` | `(organization_id, store_id) -> stores`, `requested/decided_by -> users` | `uq_h_approval_requests_idempotency_key`, `ck_h_approvals_exec_requires_approved`; **`activity_code` is `VARCHAR(32)` with NO hardcoded CHECK** | `payload_json`, `decision_evidence_json` | **Extend / Reuse** (add optional `workflow_execution_step_id`) |
| `action_proposals` | Chat-initiated write proposals | `organization_id`, nullable `store_id` | `(organization_id, store_id) -> stores`, `conversation_id -> conversations`, `mcp_tool_id -> mcp_tools`, `h_approval_request_id -> h_approval_requests` | `idempotency_key` UQ, `ck_action_proposals_status`, `ck_action_proposals_tool_source` | `validated_arguments_json`, `verification_evidence_json` | **Preserve** |
| `transfer_requests` | Inter-warehouse stock transfers | `store_id` | `(store_id, from/to_warehouse_id)`, `(store_id, sku_id)` | `ck_transfer_req_distinct_warehouses`, `uq_transfer_req_store_ref` | — | **Preserve** |
| `monitoring_states` | Store monitoring pause/resume fence | `organization_id`, `store_id` | `(organization_id, store_id) -> stores` | `uq_monitoring_states_store_id`, `ck_monitoring_states_status` | — | **Preserve** |
| `monitoring_runs` | Monitoring evaluation run log | `organization_id`, `store_id` | `(organization_id, store_id) -> stores` | Partial UQ `uq_monitoring_runs_store_idempotency` | `activity_results_json` | **Preserve / Extend** |
| `monitoring_findings` | Deduplicated monitoring issues | `organization_id`, `store_id` | `(organization_id, store_id) -> stores`, `first/last/resolved_run_id -> monitoring_runs` | Partial UQ `uq_monitoring_findings_active_dedup`; **`ck_monitoring_findings_activity_id` restricts to `'MON-01','MON-05','MON-07','MON-09'`** | `evidence_json`, `recommended_actions_json`, `resolution_evidence_json` | **Extend** (drop/relax hardcoded `ck_monitoring_findings_activity_id` in Phase 2+ after parity) |
| `autonomous_execution_states` | Store autonomous exec pause fence | `organization_id`, `store_id` | `(organization_id, store_id) -> stores` | `uq_auto_exec_states_store_id` | — | **Preserve** |
| `autonomous_execution_jobs` | Single-step AUT job queue | `organization_id`, `store_id` | `(org_id, store_id) -> stores`, `(org_id, store_id, h_approval_request_id) -> h_approval_requests`, `(store_id, linked_task/ticket_id)` | `uq_auto_exec_jobs_tenant_idem`, `uq_auto_exec_jobs_active_shortage_scope`, `ix_auto_exec_jobs_claim`; **`ck_auto_exec_jobs_activity` restricts to `'AUT-11','AUT-12','AUT-13','AUT-22','AUT-30'`** | `payload_json`, `verification_evidence_json` | **Preserve during transition; eventually supersede** by `workflow_executions` |
| `simulated_notifications` | Task reminders & escalations | `organization_id`, `store_id` | `(org_id, store_id)`, `(store_id, task_id)`, `(store_id, recipient_employee_id)`, `(org_id, recipient_user_id)` | `uq_sim_notifications_tenant_idem`, `ck_sim_notifications_single_recipient` | — | **Preserve** |
| `store_memories` | Persistent store operational notes | `organization_id`, `store_id` | `(organization_id, store_id) -> stores` | `ix_store_memories_org_store_active`, nonempty CHECKs | — | **Preserve** |

### 2.4 Verified Blockers Preventing Generic Activity Definitions

1. **`ck_monitoring_findings_activity_id`** (`models/monitoring.py:143-146`): `activity_id IN ('MON-01', 'MON-05', 'MON-07', 'MON-09')` blocks any dynamic monitoring activity from persisting findings in `monitoring_findings`.
2. **`ck_auto_exec_jobs_activity`** (`models/autonomous_execution.py:78-81`): `activity_code IN ('AUT-11', 'AUT-12', 'AUT-13', 'AUT-22', 'AUT-30')` blocks any new autonomous activity from using `autonomous_execution_jobs`.
3. **Single-step `AutonomousExecutionJob`**: Has a single `lifecycle_stage` column (`detection`..`completion`), a single `h_approval_request_id`, and hardcoded `linked_task_id` / `linked_ticket_id` FKs—cannot represent multi-step workflows, branching, or arbitrary capability invocations.
4. **Hardcoded Python evaluators & rule engine**: `monitoring_evaluators.py` and `autonomous_rule_engine.py` are pure Python functions rather than data-driven specs.

---

## 3. Proposed Minimum Dynamic Platform Schema

### 3.1 Design Principles

- **Zero per-department or per-activity tables**: All 12+ supermarket departments (`sales_revenue`, `inventory`, `warehouse_supply_chain`, `procurement_suppliers`, `employee_hr`, `expiry_waste`, `pricing_promotions`, `finance_profitability`, `store_operations`, `risk_anomaly`, `reporting_bi`, `custom`) are represented as data in `activity_definitions.department`.
- **Reuse existing governance & audit tables**:
  - **Approval records**: Reuse `h_approval_requests` (already has `activity_code VARCHAR(32)` without hardcoded `CHECK`, `source_channel`, `target_type`, `target_id`, `payload_json`, `approval_status`, `execution_status`, and composite org/store FK). Add only a nullable `workflow_execution_step_id` FK.
  - **Audit events**: Reuse `audit_logs` (already append-only with `trg_audit_logs_append_only`, `details_json`, `visibility_scope`, `actor_role`). Add new `event_type` values and store `workflow_execution_id` / `activity_definition_id` in `details_json`.
  - **Execution policies**: Reuse `policy_records` (already has `(organization_id, store_id, policy_key)` with `NULLS NOT DISTINCT` and `policy_value_json`) for org/store/activity policy overrides, alongside `mcp_tools.action_policy_json` for per-tool governance.
  - **MCP capability metadata**: Reuse `mcp_servers` + `mcp_tools` for external MCP tools; represent internal/SQL capabilities via a lightweight `capability_registry` (or unified catalog service backed by `mcp_tools` + `capability_registry` metadata) only if needed in Phase 2, avoiding duplication of `mcp_tools`.
- **6 Proposed New Platform Tables**:
  1. `activity_definitions`
  2. `activity_versions`
  3. `workflow_definitions`
  4. `workflow_executions`
  5. `workflow_execution_steps`
  6. `generated_artifacts`
- **Database Inventory Count Progression**:
  - **Starting baseline (`0008`)**: **41 tables**
  - **After `0009` (6 new platform tables)**: **47 tables**
  - **After `0012` (adding `security_ctx.active_contexts`)**: **48 tables**
  - **Curated Analytics Views (`analytics.v_*`)**: **7 views** (counted separately from tables)

### 3.2 Entity-Relationship Diagram (Proposed + Reused Core)

```mermaid
erDiagram
    organizations ||--o{ activity_definitions : "scopes"
    stores ||--o{ activity_definitions : "scopes_optional"
    activity_definitions ||--o{ activity_versions : "versions"
    activity_definitions ||--o| activity_versions : "active_version"

    organizations ||--o{ workflow_definitions : "scopes"
    stores ||--o{ workflow_definitions : "scopes_optional"
    activity_versions ||--o{ workflow_definitions : "binds_optional"

    stores ||--o{ workflow_executions : "runs_in"
    activity_versions ||--o{ workflow_executions : "executes_exact_version"
    workflow_definitions ||--o{ workflow_executions : "instantiates"

    workflow_executions ||--o{ workflow_execution_steps : "contains"
    h_approval_requests ||--o| workflow_execution_steps : "authorizes_optional"

    stores ||--o{ generated_artifacts : "owns"
    workflow_executions ||--o{ generated_artifacts : "produces_optional"
    conversations ||--o{ generated_artifacts : "produces_optional"
```

### 3.3 Detailed Table Specifications

#### 1. `activity_definitions`
- **Purpose**: Stable logical identity and metadata for any business activity (e.g., `MON-01`, `custom_expiry_markdown_check`), independent of version edits.
- **Primary Key**: `id` (`UUID`, `default=uuid.uuid4`)
- **Organization / Store Ownership**: `organization_id` (`UUID`, NOT NULL, FK `organizations.id`), `store_id` (`UUID`, NULLABLE; `NULL` = org-wide template/activity, non-NULL = store-specific). Composite FK `(organization_id, store_id) -> stores(organization_id, id) ON DELETE RESTRICT`.
- **Important Columns**:
  - `activity_code` (`VARCHAR(64)`, NOT NULL) — stable slug/code (e.g., `MON-01`, `expiry_dairy_alert`)
  - `name` (`VARCHAR(160)`, NOT NULL)
  - `description` (`TEXT`, NULLABLE)
  - `department` (`VARCHAR(64)`, NOT NULL) — CHECK against the 12 department slugs
  - `activity_kind` (`VARCHAR(24)`, NOT NULL) — CHECK `IN ('monitoring', 'autonomous', 'reporting', 'hybrid')`
  - `creation_source` (`VARCHAR(24)`, NOT NULL) — CHECK `IN ('system_seed', 'visual_builder', 'natural_language', 'api')`
  - `status` (`VARCHAR(24)`, NOT NULL, default `'draft'`) — CHECK `IN ('draft', 'published', 'disabled', 'archived')`
  - `active_version_id` (`UUID`, NULLABLE, FK `activity_versions.id ON DELETE SET NULL`, DEFERRABLE/INITIALLY DEFERRED or set post-insert)
  - `legacy_code` (`VARCHAR(16)`, NULLABLE) — maps legacy `MON-*`/`AUT-*` during migration
  - `created_by_user_id`, `updated_by_user_id` (`UUID`, NULLABLE, FK `users.id ON DELETE SET NULL`)
  - `created_at`, `updated_at` (`TIMESTAMPTZ`, NOT NULL, `server_default=now()`)
- **Unique Constraints & Indexes**:
  - `uq_activity_defs_org_store_code`: Unique index on `(organization_id, COALESCE(store_id, '00000000-0000-0000-0000-000000000000'::uuid), activity_code)` where `status != 'archived'`
  - `uq_activity_defs_id_org_store`: `UNIQUE (id, organization_id, store_id)` (supports composite FKs if needed)
  - `ix_activity_defs_org_store_status`: `(organization_id, store_id, status, department)`

#### 2. `activity_versions`
- **Purpose**: Immutable versioned snapshots of an activity's trigger, conditions, parameters, and workflow binding. Once `version_status = 'published'`, rows are **permanently immutable** (enforced by application service, `REVOKE DELETE` from `app_runtime`, and PostgreSQL `BEFORE UPDATE OR DELETE` trigger).
- **Primary Key**: `id` (`UUID`)
- **Organization / Store Ownership**: `organization_id` (`UUID`, NOT NULL), `store_id` (`UUID`, NULLABLE), composite FK to `stores(organization_id, id)`.
- **Important Columns**:
  - `activity_definition_id` (`UUID`, NOT NULL, FK `activity_definitions.id ON DELETE RESTRICT`)
  - `version_number` (`INTEGER`, NOT NULL, CHECK `version_number >= 1`)
  - `version_status` (`VARCHAR(24)`, NOT NULL, default `'draft'`) — CHECK `IN ('draft', 'published')` (strictly separates version lifecycle from activation history; published versions remain `'published'` permanently and are never updated or deleted)
  - `schema_version` (`INTEGER`, NOT NULL, default `1`) — JSONB schema version for `spec_json`
  - `autonomy_tier` (`VARCHAR(24)`, NOT NULL) — CHECK `IN ('read_only', 'auto_execute', 'confirm_required', 'h_approval_required')`
  - `spec_json` (`JSONB`, NOT NULL, default `'{}'`) — trigger, conditions, parameters, schedule, retry, and step/workflow references
  - `spec_hash` (`VARCHAR(64)`, NOT NULL) — SHA-256 of canonical `spec_json` for integrity & drift detection
  - `change_summary` (`TEXT`, NULLABLE)
  - `published_by_user_id` (`UUID`, NULLABLE, FK `users.id ON DELETE SET NULL`)
  - `published_at` (`TIMESTAMPTZ`, NULLABLE)
  - `created_by_user_id` (`UUID`, NULLABLE, FK `users.id ON DELETE SET NULL`)
  - `created_at` (`TIMESTAMPTZ`, NOT NULL, `server_default=now()`)
- **Unique Constraints & Indexes**:
  - `uq_activity_versions_def_num`: `UNIQUE (activity_definition_id, version_number)`
  - `ix_activity_versions_def_status`: `(activity_definition_id, version_status)`

#### 3. `workflow_definitions`
- **Purpose**: Structured, versioned multi-step workflow blueprint (ordered step list in Phase 1/5, extensible to DAG edges without schema changes). Can be bound to an `activity_version_id` or invoked standalone.
- **Primary Key**: `id` (`UUID`)
- **Organization / Store Ownership**: `organization_id` (`UUID`, NOT NULL), `store_id` (`UUID`, NULLABLE), composite FK to `stores(organization_id, id)`.
- **Important Columns**:
  - `workflow_key` (`VARCHAR(64)`, NOT NULL)
  - `version_number` (`INTEGER`, NOT NULL, CHECK `version_number >= 1`)
  - `activity_version_id` (`UUID`, NULLABLE, FK `activity_versions.id ON DELETE RESTRICT`)
  - `status` (`VARCHAR(24)`, NOT NULL, default `'draft'`) — CHECK `IN ('draft', 'published', 'disabled', 'archived')`
  - `schema_version` (`INTEGER`, NOT NULL, default `1`)
  - `steps_spec_json` (`JSONB`, NOT NULL, default `'[]'`) — ordered list of step definitions (step_key, capability_ref, input_mapping, condition, approval_rule, retry_policy, verification_rule)
  - `retry_policy_json` (`JSONB`, NOT NULL, default `'{}'`)
  - `spec_hash` (`VARCHAR(64)`, NOT NULL)
  - `created_by_user_id` (`UUID`, NULLABLE, FK `users.id ON DELETE SET NULL`)
  - `created_at`, `updated_at` (`TIMESTAMPTZ`, NOT NULL)
- **Unique Constraints & Indexes**:
  - `uq_workflow_defs_scope_key_ver`: Unique on `(organization_id, COALESCE(store_id, '00000000-0000-0000-0000-000000000000'::uuid), workflow_key, version_number)`
  - `ix_workflow_defs_activity_ver`: `(activity_version_id)`

#### 4. `workflow_executions`
- **Purpose**: Persistent, lease-recoverable runtime instance of a workflow run in a specific store, pinned to exact `activity_version_id` and `workflow_definition_id`.
- **Primary Key**: `id` (`UUID`)
- **Organization / Store Ownership**: `organization_id` (`UUID`, NOT NULL), `store_id` (`UUID`, NOT NULL — every execution runs in a concrete store), composite FK `(organization_id, store_id) -> stores(organization_id, id) ON DELETE RESTRICT`.
- **Important Columns**:
  - `activity_definition_id` (`UUID`, NULLABLE, FK `activity_definitions.id ON DELETE RESTRICT`)
  - `activity_version_id` (`UUID`, NULLABLE, FK `activity_versions.id ON DELETE RESTRICT`)
  - `workflow_definition_id` (`UUID`, NOT NULL, FK `workflow_definitions.id ON DELETE RESTRICT`)
  - `trigger_type` (`VARCHAR(24)`, NOT NULL) — CHECK `IN ('scheduled', 'event_replay', 'monitoring_finding', 'manual', 'copilot')`
  - `triggered_by_user_id` (`UUID`, NULLABLE, FK `users.id ON DELETE SET NULL`)
  - `idempotency_key` (`VARCHAR(128)`, NOT NULL)
  - `status` (`VARCHAR(32)`, NOT NULL, default `'queued'`) — CHECK `IN ('queued', 'running', 'awaiting_approval', 'verifying', 'completed', 'failed', 'blocked', 'cancelled', 'reconciliation_required')`
  - `current_step_key` (`VARCHAR(64)`, NULLABLE)
  - `attempt_count` (`INTEGER`, NOT NULL, default `0`, CHECK `attempt_count >= 0`)
  - `max_retries` (`INTEGER`, NOT NULL, default `3`, CHECK `max_retries >= 0`)
  - `next_retry_at` (`TIMESTAMPTZ`, NULLABLE)
  - `lease_owner` (`VARCHAR(128)`, NULLABLE)
  - `lease_expires_at` (`TIMESTAMPTZ`, NULLABLE)
  - `input_context_json` (`JSONB`, NOT NULL, default `'{}'`)
  - `state_snapshot_json` (`JSONB`, NOT NULL, default `'{}'`)
  - `output_result_json` (`JSONB`, NULLABLE)
  - `error_code` (`VARCHAR(64)`, NULLABLE), `error_summary` (`TEXT`, NULLABLE)
  - `triggered_at_sim_time` (`TIMESTAMPTZ`, NOT NULL)
  - `started_at`, `completed_at`, `created_at`, `updated_at` (`TIMESTAMPTZ`)
- **Unique Constraints & Indexes**:
  - `uq_workflow_execs_tenant_idem`: `UNIQUE (organization_id, store_id, idempotency_key)`
  - `ix_workflow_execs_claim`: `(status, next_retry_at, lease_expires_at, created_at)` where `status IN ('queued', 'running', 'verifying')`
  - `ix_workflow_execs_store_created`: `(organization_id, store_id, created_at DESC)`

#### 5. `workflow_execution_steps`
- **Purpose**: Per-step state, idempotency, approval linkage, and read-back verification evidence for a `workflow_executions` run.
- **Primary Key**: `id` (`UUID`)
- **Organization / Store Ownership**: `organization_id` (`UUID`, NOT NULL), `store_id` (`UUID`, NOT NULL), composite FK to `stores(organization_id, id)`.
- **Important Columns**:
  - `workflow_execution_id` (`UUID`, NOT NULL, FK `workflow_executions.id ON DELETE CASCADE`)
  - `step_key` (`VARCHAR(64)`, NOT NULL)
  - `step_order` (`INTEGER`, NOT NULL, CHECK `step_order >= 0`)
  - `capability_source` (`VARCHAR(24)`, NOT NULL) — CHECK `IN ('internal', 'mcp_tool', 'sql_query', 'notification', 'condition')`
  - `capability_identifier` (`VARCHAR(200)`, NOT NULL)
  - `status` (`VARCHAR(32)`, NOT NULL, default `'pending'`) — CHECK `IN ('pending', 'running', 'awaiting_approval', 'verifying', 'completed', 'failed', 'skipped', 'reconciliation_required')`
  - `attempt_count` (`INTEGER`, NOT NULL, default `0`)
  - `h_approval_request_id` (`UUID`, NULLABLE, FK `h_approval_requests.id ON DELETE RESTRICT`)
  - `idempotency_key` (`VARCHAR(128)`, NOT NULL)
  - `input_json` (`JSONB`, NOT NULL, default `'{}'`)
  - `output_json` (`JSONB`, NULLABLE)
  - `verification_evidence_json` (`JSONB`, NULLABLE)
  - `error_code` (`VARCHAR(64)`, NULLABLE), `error_summary` (`TEXT`, NULLABLE)
  - `started_at`, `completed_at`, `created_at`, `updated_at` (`TIMESTAMPTZ`)
- **Unique Constraints & Indexes**:
  - `uq_wf_exec_steps_exec_key`: `UNIQUE (workflow_execution_id, step_key)`
  - `uq_wf_exec_steps_tenant_idem`: `UNIQUE (organization_id, store_id, idempotency_key)`
  - `ix_wf_exec_steps_h_approval`: `(h_approval_request_id)` where `h_approval_request_id IS NOT NULL`

#### 6. `generated_artifacts`
- **Purpose**: Persist structured outputs produced by NL-to-SQL queries, BI reports, charts, or Copilot/workflow summaries without bloating `conversation_messages` or `workflow_executions`.
- **Primary Key**: `id` (`UUID`)
- **Organization / Store Ownership**: `organization_id` (`UUID`, NOT NULL), `store_id` (`UUID`, NULLABLE), composite FK to `stores(organization_id, id)`.
- **Important Columns**:
  - `artifact_type` (`VARCHAR(32)`, NOT NULL) — CHECK `IN ('sql_query_result', 'report', 'chart_spec', 'activity_draft', 'export')`
  - `source_type` (`VARCHAR(32)`, NOT NULL) — CHECK `IN ('copilot_message', 'workflow_execution', 'monitoring_run', 'manual')`
  - `source_id` (`UUID`, NOT NULL)
  - `title` (`VARCHAR(200)`, NOT NULL)
  - `artifact_payload_json` (`JSONB`, NOT NULL, default `'{}'`)
  - `metadata_json` (`JSONB`, NOT NULL, default `'{}'`)
  - `created_by_user_id` (`UUID`, NULLABLE, FK `users.id ON DELETE SET NULL`)
  - `expires_at` (`TIMESTAMPTZ`, NULLABLE)
  - `created_at` (`TIMESTAMPTZ`, NOT NULL, `server_default=now()`)
- **Indexes**:
  - `ix_generated_artifacts_scope_source`: `(organization_id, store_id, source_type, source_id)`
  - `ix_generated_artifacts_expires`: `(expires_at)` where `expires_at IS NOT NULL`

---

## 4. Activity and Workflow Versioning Design

### 4.1 Activity State Machine

```mermaid
stateDiagram-v2
    [*] --> draft: Created via NL or Visual Builder
    draft --> published: Validated + Published (pins active_version_id)
    published --> disabled: Manager/Admin pauses activity
    disabled --> published: Re-enabled
    published --> archived: Retired (cannot be executed)
    disabled --> archived: Retired
    draft --> archived: Discarded
```

### 4.2 Immutable Published Versions, Rollback & Activation History
1. **Separation of Version Lifecycle vs. Activation History**:
   - **Version lifecycle (`activity_versions.version_status`)**: Strictly `'draft'` or `'published'`. Once a version transitions from `'draft'` to `'published'`, it is **permanently immutable**—it can never be updated or deleted.
   - **Activation history (`activity_definitions.active_version_id` + `audit_logs`)**: Tracks which published version is currently active. Every publish, activation, and rollback emits an append-only `audit_logs` event (`activity.version.published`, `activity.version.activated`, `activity.version.rolled_back`) with `from_version_id`, `to_version_id`, `actor_user_id`, and `reason`.
2. **Editing a published activity**: Never mutates any existing `'published'` `activity_versions` row. Instead, the service creates a new `activity_versions` row with `version_number = max + 1` and `version_status = 'draft'` (even after a rollback, a subsequent edit creates `v3`, preserving `v1` and `v2` intact).
3. **Immutability & Runtime Grant Enforcement**:
   - **Application layer**: Rejects `PATCH`/`PUT`/`DELETE` on any `activity_versions` row where `version_status = 'published'`.
   - **Database trigger**: `BEFORE UPDATE OR DELETE` trigger on `activity_versions` raises an exception whenever `OLD.version_status = 'published'` (blocking **all** updates and **all** deletes of published versions, with zero exceptions).
   - **Runtime grants & draft policy**: `app_runtime` is granted `SELECT, INSERT, UPDATE` on `activity_versions` with **`REVOKE DELETE ON activity_versions FROM app_runtime`** (preventing runtime deletion of published versions at the privilege layer as well). Draft versions are **not** physically deleted by `app_runtime`; unused drafts remain inert or are retired by archiving the parent `activity_definitions` (`status = 'archived'`), or may only be pruned in-place while `'draft'` if an explicit `draft`-only `UPDATE` overwrites the draft before publishing.
4. **Activation & Rollback**:
   - Publishing `v2` atomically (inside one transaction) sets `v2.version_status = 'published'`, updates `activity_definitions.active_version_id = v2.id`, and records `activity.version.published` in `audit_logs`.
   - **Rolling back** from `v2` to `v1` verifies `v1.version_status = 'published'`, updates `activity_definitions.active_version_id = v1.id`, preserves both `v1` and `v2` untouched as `'published'`, and records `activity.version.rolled_back` in `audit_logs`.
5. **In-Flight Execution Safety**:
   - `workflow_executions` stores `activity_version_id` and `workflow_definition_id` at instantiation time.
   - If an activity is edited, disabled, or rolled back while a `workflow_executions` row is `running` or `awaiting_approval`, the in-flight execution **continues using its pinned `activity_version_id` and `workflow_definition_id`** until completion, cancellation, or expiration.

### 4.3 Unifying Natural Language & Visual Activity Builder
Both creation paths produce the **exact same** `activity_definitions` + `activity_versions` + `workflow_definitions` rows:
- **Natural Language**: Copilot parses manager intent into a Pydantic-validated `ActivitySpecV1` JSON object, stores a `draft` (`creation_source = 'natural_language'`), and returns a preview/draft for confirmation or Visual Builder refinement.
- **Visual Activity Builder**: Structured form/step-list UI (Phase 5) edits the same `ActivitySpecV1` JSON schema (`creation_source = 'visual_builder'`).
- Both paths pass identical schema validation, policy/autonomy-tier validation, and capability allowlist checks before `published` activation.

---

## 5. JSONB Configuration Strategy

### 5.1 Relational Columns vs. JSONB Split

| Belongs in Relational Columns (SQL-enforced) | Belongs in JSONB (`spec_json`, `steps_spec_json`, `policy_value_json`) |
|---|---|
| `organization_id`, `store_id` (tenant/store ownership & RLS) | Trigger configuration (cron expression, event types, cooldowns) |
| `status`, `version_status`, `autonomy_tier` (state & authorization) | Condition predicates / thresholds / comparison operators |
| `activity_code`, `department`, `version_number` (identity & indexing) | Ordered workflow step list, parameter mappings, branch conditions |
| `idempotency_key`, `lease_owner`, `lease_expires_at` (concurrency) | Retry backoff overrides & notification templates |
| Foreign keys (`h_approval_request_id`, `activity_version_id`) | Visualization / form layout hints |

**Hard Rule**: Never store tenant ownership (`organization_id`, `store_id`), RBAC roles, or approval status exclusively inside JSONB.

### 5.2 JSONB Validation & Schema Versioning
- Every JSONB spec column has a companion `schema_version` integer column (`default = 1`).
- Backend validates every write with strict Pydantic v2 models (`ActivitySpecV1`, `WorkflowStepsSpecV1`) with `extra="forbid"` before persisting.
- `spec_hash` (SHA-256 of canonical `json.dumps(..., sort_keys=True)`) is computed on write and verified before execution.

---

## 6. Assumptions, Open Questions, Risks & Decisions Requiring Review

- **Assumptions**: PostgreSQL 15+ is used in all environments (already required by `policy_records` `NULLS NOT DISTINCT`).
- **Open Questions**:
  1. Should `generated_artifacts` have a default retention TTL (e.g., 30 days matching `conversation_retention_days`)?
- **Risks**: Unbounded `spec_json` or `steps_spec_json` size; mitigated by Pydantic size/step-count limits (e.g., max 25 steps per workflow).
- **Decisions Requiring Review**: Approve the 6 new tables + reuse of `h_approval_requests`, `audit_logs`, `policy_records`, and `mcp_tools`.

