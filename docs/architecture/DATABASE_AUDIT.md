# Database Architecture Audit

> **Status**: Verified Phase 0 Audit (Existing Schema vs. Target Entities)
> **Database Engine**: PostgreSQL 15+ via synchronous SQLAlchemy 2.0 (`psycopg`) and Alembic

---

## 1. Migration History (Alembic)

All 8 migrations in `backend/alembic/versions/` are linear and strictly ordered:

| Revision | File | Scope & Key Additions |
|---|---|---|
| `0001_platform_foundation` | `0001_platform_foundation.py` | Core tenant/auth/reference tables (`organizations`, `stores`, `users`, `user_sessions`, `refresh_tokens`, `warehouses`, `skus`, `employees`, `sales_records`, `policy_records`, `audit_logs`), `trg_audit_logs_append_only` trigger, `app_runtime` role check & initial grants. |
| `0002_simulated_systems` | `0002_simulated_systems.py` | 16 simulated POS/ERP/WMS/HR/TaskDesk/Simulation tables (`pos_transactions`, `pos_transaction_items`, `sales_targets`, `suppliers`, `purchase_requisitions`, `purchase_orders`, `inventory_balances`, `stock_movements`, `employee_shifts`, `employee_availability`, `shift_coverage_requirements`, `operational_tasks`, `customer_complaints`, `service_tickets`, `simulated_clocks`, `simulated_events`) + `app_runtime` grants (`SELECT, INSERT` only on `stock_movements`). |
| `0003_mcp_tool_registry` | `0003_mcp_tool_registry.py` | `mcp_servers` and `mcp_tools` with `CHECK` constraints, `JSONB` schemas/policies, and soft-delete partial unique indexes. |
| `0004_conversational_copilot` | `0004_conversational_copilot.py` | `conversations`, `conversation_messages`, `h_approval_requests`, `action_proposals`, `transfer_requests`. |
| `0005_proactive_monitoring` | `0005_proactive_monitoring.py` | `monitoring_states`, `monitoring_runs`, `monitoring_findings`. |
| `0006_autonomous_execution` | `0006_autonomous_execution.py` | `autonomous_execution_states`, `autonomous_execution_jobs`, `simulated_notifications`, plus composite `UQ` keys on `users`, `operational_tasks`, `service_tickets`, `h_approval_requests`. |
| `0007_manager_store_memory` | `0007_manager_store_memory.py` | `store_memories` table for persistent store-scoped operational facts. |
| `0008_runtime_grants` | `0008_runtime_grants.py` | Grants `SELECT, INSERT, UPDATE, DELETE` to `app_runtime` on all 14 tables introduced in `0003`–`0007`. |

---

## 2. Existing Table Inventory (41 Tables)

### 2.1 Platform, Auth & Governance (11 Tables)
| Table | PK | Key FKs & Composite Isolation | JSONB Columns | Notable Constraints / Indexes |
|---|---|---|---|---|
| `organizations` | `id` (UUID) | — | — | `uq_organizations_code(code)` |
| `stores` | `id` | `organization_id -> organizations.id` | — | `uq_stores_org_code`, `uq_stores_org_id(organization_id, id)` |
| `users` | `id` | `(organization_id, store_id) -> stores` | `preferences_json` | `ck_users_role_valid`, `ck_users_manager_requires_store`, `ix_users_email` (UQ) |
| `user_sessions` | `id` | `user_id -> users.id` (CASCADE) | — | `ix_user_sessions_user_id_active`, `ix_user_sessions_expires_at` |
| `refresh_tokens` | `id` | `session_id -> user_sessions.id` (CASCADE), self-FK `replaced_by_token_id` | — | `ix_refresh_tokens_token_hash` (UQ) |
| `warehouses` | `id` | `store_id -> stores.id` | — | `uq_warehouses_store_code`, `uq_warehouses_store_id` |
| `skus` | `id` | `store_id -> stores.id` | — | `uq_skus_store_sku_code`, `uq_skus_store_id`, non-neg checks |
| `employees` | `id` | `store_id -> stores.id` | — | `uq_employees_store_employee_code`, `uq_employees_store_id` |
| `sales_records` | `id` | `store_id -> stores.id`, `(store_id, sku_id) -> skus` | — | `uq_sales_records_store_external_ref` |
| `policy_records` | `id` | `(organization_id, store_id) -> stores`, `updated_by_user_id -> users` | `policy_value_json` | `uq_policy_records_scope_key(org_id, store_id, policy_key)` (`NULLS NOT DISTINCT`) |
| `audit_logs` | `id` | `organization_id`, `store_id`, `actor_user_id` (`SET NULL`) | `details_json` | `trg_audit_logs_append_only`, `REVOKE UPDATE/DELETE/TRUNCATE`, `ix_audit_logs_store_visibility` |

### 2.2 Simulated Operational Systems (16 Tables)
| Table | PK | Key FKs & Composite Isolation | JSONB Columns | Notable Constraints / Indexes |
|---|---|---|---|---|
| `pos_transactions` | `id` | `store_id -> stores.id` | — | `uq_pos_transactions_store_ref`, `ck_pos_transactions_type` |
| `pos_transaction_items` | `id` | `(store_id, transaction_id) -> pos_transactions` (CASCADE), `(store_id, sku_id) -> skus` | — | `ck_pos_items_quantity_positive` |
| `sales_targets` | `id` | `store_id -> stores.id` | — | `uq_sales_targets_store_date` |
| `suppliers` | `id` | `store_id -> stores.id` | — | `uq_suppliers_store_code`, `uq_suppliers_store_id` |
| `purchase_requisitions` | `id` | `(store_id, sku_id) -> skus`, `(store_id, supplier_id) -> suppliers` | — | `uq_purchase_req_store_ref`, `ck_purchase_req_status` |
| `purchase_orders` | `id` | `requisition_id -> purchase_requisitions`, `(store_id, sku_id)`, `(store_id, supplier_id)` | — | `uq_purchase_orders_store_po_number`, `ck_purchase_orders_status` |
| `inventory_balances` | `id` | `(store_id, warehouse_id) -> warehouses`, `(store_id, sku_id) -> skus` | — | `uq_inv_bal_store_wh_sku`, `ck_inv_bal_reserved_lte_on_hand` |
| `stock_movements` | `id` | `(store_id, sku_id) -> skus` | — | Append-only for `app_runtime` (`SELECT, INSERT` only) |
| `employee_shifts` | `id` | `(store_id, employee_id) -> employees` | — | `ck_employee_shifts_time_range`, `ck_employee_shifts_status` |
| `employee_availability` | `id` | `(store_id, employee_id) -> employees` | — | `ck_employee_avail_time_range` |
| `shift_coverage_requirements` | `id` | `store_id -> stores.id` | — | `uq_shift_cov_store_window_role` |
| `operational_tasks` | `id` | `(store_id, assigned_employee_id) -> employees` | — | `uq_operational_tasks_store_ref`, `uq_operational_tasks_store_id` |
| `customer_complaints` | `id` | `store_id -> stores.id` | — | `uq_customer_complaints_store_ref`, `uq_customer_complaints_store_id` |
| `service_tickets` | `id` | `(store_id, complaint_id) -> customer_complaints`, `(store_id, assigned_employee_id) -> employees` | — | `uq_service_tickets_store_ref`, `uq_service_tickets_store_id` |
| `simulated_clocks` | `id` | `store_id -> stores.id`, `last_advanced_by_user_id -> users` | — | `uq_simulated_clocks_store_id` |
| `simulated_events` | `id` | `store_id -> stores.id` | `payload_json` | `uq_simulated_events_store_key`, `ix_simulated_events_store_status_sched` |

### 2.3 MCP, Copilot, Monitoring, Execution & Memory (14 Tables)
| Table | PK | Key FKs & Composite Isolation | JSONB Columns | Notable Constraints / Indexes |
|---|---|---|---|---|
| `mcp_servers` | `id` | `(organization_id, store_id) -> stores` | `auth_config_json`, `server_capabilities_json` | Partial UQs on `(org, store, name)` and `(org, store, config_key)` where `deleted_at IS NULL` |
| `mcp_tools` | `id` | `(server_id, organization_id) -> mcp_servers`, `(server_id, org_id, store_id)` | `input_schema_json`, `output_schema_json`, `action_policy_json` | `ck_mcp_tools_active_requires_approved_valid`, `uq_mcp_tools_server_name` |
| `conversations` | `id` | `(organization_id, store_id) -> stores`, `user_id -> users` | — | `ix_conversations_user_scope`, `ix_conversations_retention` |
| `conversation_messages` | `id` | `conversation_id -> conversations.id` (CASCADE) | `evidence_json` | Partial UQ `uq_conv_messages_conv_idem` |
| `h_approval_requests` | `id` | `(organization_id, store_id) -> stores`, `requested/decided_by -> users` | `payload_json`, `decision_evidence_json` | `uq_h_approval_requests_idempotency_key`, `ck_h_approvals_exec_requires_approved` |
| `action_proposals` | `id` | `conversation_id -> conversations`, `mcp_tool_id -> mcp_tools`, `h_approval_request_id -> h_approval_requests` | `validated_arguments_json`, `verification_evidence_json` | `idempotency_key` UQ, `ck_action_proposals_status` |
| `transfer_requests` | `id` | `(store_id, from/to_warehouse_id)`, `(store_id, sku_id)` | — | `ck_transfer_req_distinct_warehouses`, `uq_transfer_req_store_ref` |
| `monitoring_states` | `id` | `(organization_id, store_id) -> stores` | — | `uq_monitoring_states_store_id` |
| `monitoring_runs` | `id` | `(organization_id, store_id) -> stores` | `activity_results_json` | Partial UQ `uq_monitoring_runs_store_idempotency` |
| `monitoring_findings` | `id` | `(organization_id, store_id) -> stores`, `first/last/resolved_run_id -> monitoring_runs` | `evidence_json`, `recommended_actions_json`, `resolution_evidence_json` | Partial UQ `uq_monitoring_findings_active_dedup`, `ck_monitoring_findings_activity_id` (`MON-01,05,07,09`) |
| `autonomous_execution_states` | `id` | `(organization_id, store_id) -> stores` | — | `uq_auto_exec_states_store_id` |
| `autonomous_execution_jobs` | `id` | `(org_id, store_id) -> stores`, `(org_id, store_id, h_approval_request_id)`, `(store_id, linked_task/ticket_id)` | `payload_json`, `verification_evidence_json` | `uq_auto_exec_jobs_tenant_idem`, `uq_auto_exec_jobs_active_shortage_scope`, `ix_auto_exec_jobs_claim`, `ck_auto_exec_jobs_activity` (`AUT-11,12,13,22,30`) |
| `simulated_notifications` | `id` | `(org_id, store_id)`, `(store_id, task_id)`, `(store_id, recipient_employee_id)`, `(org_id, recipient_user_id)` | — | `uq_sim_notifications_tenant_idem`, `ck_sim_notifications_single_recipient` |
| `store_memories` | `id` | `(organization_id, store_id) -> stores` | — | `ix_store_memories_org_store_active` |

---

## 3. Existing Database ER Diagram

```mermaid
erDiagram
    organizations ||--o{ stores : "owns"
    organizations ||--o{ users : "contains"
    stores ||--o{ users : "assigns_manager"
    users ||--o{ user_sessions : "authenticates"
    user_sessions ||--o{ refresh_tokens : "rotates"

    stores ||--o{ warehouses : "has"
    stores ||--o{ skus : "stocks"
    stores ||--o{ employees : "employs"
    stores ||--o{ policy_records : "configures"
    stores ||--o{ store_memories : "remembers"
    stores ||--o{ audit_logs : "audits"

    stores ||--o{ mcp_servers : "scopes"
    mcp_servers ||--o{ mcp_tools : "exposes"

    stores ||--o{ conversations : "hosts"
    users ||--o{ conversations : "initiates"
    conversations ||--o{ conversation_messages : "contains"
    conversations ||--o{ action_proposals : "proposes"
    mcp_tools ||--o{ action_proposals : "targets"
    h_approval_requests ||--o| action_proposals : "authorizes"

    stores ||--|| monitoring_states : "controls"
    stores ||--o{ monitoring_runs : "executes"
    monitoring_runs ||--o{ monitoring_findings : "detects"

    stores ||--|| autonomous_execution_states : "controls"
    stores ||--o{ autonomous_execution_jobs : "queues"
    h_approval_requests ||--o{ autonomous_execution_jobs : "authorizes"
    operational_tasks ||--o{ autonomous_execution_jobs : "links"
    service_tickets ||--o{ autonomous_execution_jobs : "links"
    operational_tasks ||--o{ simulated_notifications : "notifies"
```

---

## 4. Store / Tenant Isolation Mechanisms

- **PostgreSQL Row-Level Security (RLS)**: **Not implemented.** No `CREATE POLICY` or `ENABLE ROW LEVEL SECURITY` statements exist in any migration.
- **Composite Foreign Keys**: The schema enforces strong relational isolation via composite FKs such as `(organization_id, store_id) -> stores(organization_id, id)` and `(store_id, sku_id) -> skus(store_id, id)`.
- **Application-Layer Enforcement**: `deps.py` (`require_store_access`, `require_store_scope`) and service/repository queries filter by `organization_id` and `store_id`.
- **Database Role Separation**: `migration_database_url` (owner/migrator) vs `database_url` (`app_runtime` role with `SELECT, INSERT` only on `audit_logs` and `stock_movements`).

---

## 5. Comparison Against Proposed Target Entities

| Proposed Target Entity | 1. Equivalent Table Exists? | 2. Can Existing Table Be Extended? | 3. New Table Genuinely Necessary? | 4. JSONB Representation Strategy | 5. Required Migration |
|---|---|---|---|---|---|
| `activity_definitions` | **No** (activities are hardcoded in `monitoring_evaluators.py` & `autonomous_execution_service.py`) | No | **Yes** | `trigger_config_json`, `condition_spec_json`, `action_spec_json`, `metadata_json` | Create `activity_definitions` with `(organization_id, store_id)` composite FK, `activity_code`, `department`, `status`; grant `app_runtime`. |
| `activity_versions` | **No** | No | **Yes** | `definition_snapshot_json` (full immutable versioned activity spec + schema) | Create `activity_versions` referencing `activity_definitions.id` with `(activity_definition_id, version_number)` UQ. |
| `workflow_definitions` | **No** | No | **Yes** | `dag_spec_json` (nodes, edges, retry/timeout policies, input/output mappings) | Create `workflow_definitions` with `(organization_id, store_id)` scope, `is_active`, `version`. |
| `workflow_executions` | **Partial** (`autonomous_execution_jobs` & `monitoring_runs` cover fixed single-activity runs) | **Yes** (could coexist or supersede `autonomous_execution_jobs` for multi-step flows, while keeping `autonomous_execution_jobs` for backward compatibility) | **Yes** (for generic multi-step DAGs) | `input_context_json`, `output_result_json`, `state_snapshot_json` | Create `workflow_executions` referencing `workflow_definitions.id` with lease/idempotency columns modeled on `autonomous_execution_jobs`. |
| `workflow_execution_steps` | **No** (only coarse `lifecycle_stage` string on `autonomous_execution_jobs`) | No | **Yes** | `input_json`, `output_json`, `verification_evidence_json` | Create `workflow_execution_steps` referencing `workflow_executions.id`, `step_key`, `status`, `attempt_count`, `h_approval_request_id`. |
| `capability_registry` | **Partial** (`mcp_tools` + `mcp_servers` cover MCP tools; internal tools are hardcoded in `copilot_tool_catalog.py`) | **Yes** — `mcp_tools` could be unified or supplemented by an `internal_capabilities` / unified `capability_registry` view or table | **Recommended** (or extend `mcp_tools` -> `capabilities` with `source_type` `'mcp'|'internal'|'sql_query'`) | `input_schema_json`, `output_schema_json`, `policy_json`, `adapter_config_json` | Either create `capability_registry` (linking optional `mcp_tool_id`) or generalize `mcp_tools`; keep `mcp_tools` intact during incremental migration. |
| `execution_policies` | **Partial** (`policy_records` stores org/store key-value JSONB policies; `mcp_tools.action_policy_json` stores per-tool policies) | **Yes** — `policy_records` already has `(organization_id, store_id, policy_key)` with `NULLS NOT DISTINCT` and `policy_value_json` JSONB! | **No** (extend `policy_records` with `policy_type` / `target_ref` or keep `policy_records` as the backing store for `execution_policies`) | `policy_value_json` (thresholds, cooldowns, autonomy tier, approval rules, SLA) | Optional `ALTER TABLE policy_records` to add `scope_target_type`/`scope_target_id` or structured policy keys. |
| `generated_artifacts` | **No** (Copilot responses & reports are plain text/JSONB in `conversation_messages.evidence_json`) | No | **Yes** (if NL-to-SQL / report / chart / draft artifacts are persisted) | `artifact_payload_json`, `metadata_json` | Create `generated_artifacts` with `(organization_id, store_id)`, `artifact_type`, `source_type`, `source_id`. |
| `approval_records` | **Yes** (`h_approval_requests` + `action_proposals`) | **Yes** — `h_approval_requests` already models `source_channel`, `activity_code`, `target_type`, `target_id`, `payload_json`, `approval_status`, `execution_status` | **No** | `payload_json`, `decision_evidence_json` | Extend `h_approval_requests` (e.g., relax/generalize `activity_code` if needed, add `workflow_execution_step_id` nullable FK). |
| `audit_events` | **Yes** (`audit_logs`) | **Yes** — `audit_logs` is already append-only with `trg_audit_logs_append_only`, `details_json`, `visibility_scope`, `target_type`, `target_id` | **No** | `details_json` | No structural migration needed; add new `event_type` values and optionally `correlation_id` / `workflow_execution_id` in `details_json` or column. |

> **Important Constraint Note**: Existing `monitoring_findings` (`ck_monitoring_findings_activity_id`) and `autonomous_execution_jobs` (`ck_auto_exec_jobs_activity`) have hardcoded SQL `CHECK` constraints restricting `activity_id` / `activity_code` to `'MON-01','MON-05','MON-07','MON-09'` and `'AUT-11','AUT-12','AUT-13','AUT-22','AUT-30'`. Any generic activity engine reusing those tables must drop/replace those `CHECK` constraints via Alembic migration.

