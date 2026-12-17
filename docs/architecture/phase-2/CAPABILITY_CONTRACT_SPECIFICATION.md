# Phase 2: Universal Capability Contract Specification

> **Phase**: Phase 2 — Design-Only Specification (Zero Code, SQL, Migration, or Git Changes)
> **Status**: Proposed Design for Review
> **Scope**: Standardized Capability Definition, Relational vs. JSONB Split, and Version Lifecycle

---

## 1. Overview & Design Goals

To evolve the Autonomous AI Store Manager into a plug-and-play supermarket operations platform across all 12+ departments, activities and workflows must **compose reusable capabilities** rather than embed hardcoded Python or adapter logic.

A **Capability** is the atomic, governed unit of operation (read, write, analytical query, or platform control) that the platform can discover, validate, authorize, execute, verify, and audit.

### Supported Supermarket Departments
Every capability is categorized into one of 12 canonical department slugs (matching `activity_definitions.department` from Phase 1):
1. `sales_revenue` — Sales and revenue
2. `inventory` — Inventory and stock
3. `warehouse_supply_chain` — Warehouse and supply chain
4. `procurement_suppliers` — Procurement and suppliers
5. `employee_hr` — Employees and HR
6. `expiry_waste` — Expiry and waste
7. `pricing_promotions` — Pricing and promotions
8. `finance_profitability` — Finance and profitability
9. `store_operations` — Store operations
10. `risk_anomaly` — Risk and anomaly detection
11. `reporting_bi` — Reporting and business intelligence
12. `custom` — Custom activities and automation

---

## 2. Standardized Universal Capability Contract

Every capability—whether backed by internal Python adapters, external MCP servers, curated `analytics_readonly` SQL views, or platform governance services—must conform to a single canonical `UniversalCapabilityContract` (versioned via `capability_versions`).

### 2.1 Complete Contract Field Reference (19 Core Dimensions)

| # | Field / Dimension | Type / Format | Description & Constraints |
|---|---|---|---|
| **1** | `capability_key` | `VARCHAR(160)` | Scope-unique canonical identifier. Format: `<source>.<namespace>.<operation>` (e.g., `internal.wms.replenish_shelf`, `mcp.<server_slug>.<tool_name>`, `analytics.query.execute`, `platform.h_approval.request`). Globally unique for `organization_id IS NULL` platform built-ins; unique per `(organization_id, store_id)` scope for tenant/MCP capabilities. `server_slug` is immutable on `mcp_servers`. |
| **2** | `name` & `description` | `VARCHAR(160)` + `TEXT` | Human-readable display name and operational description. Untrusted external descriptions (e.g., MCP) are stored raw for audit and wrapped in `<untrusted_data>` before LLM exposure. |
| **3** | `department` & `category` | `VARCHAR(64)` + `VARCHAR(64)` | `department` constrained to the 12 canonical slugs; `category` provides finer grouping (e.g., `replenishment`, `pos_analytics`, `ticketing`, `notification`). |
| **4** | `capability_source` | `VARCHAR(24)` | Enum: `internal` (Python domain adapters), `mcp` (external MCP server tools), `analytics` (NL-to-SQL / curated views), `platform` (approvals, notifications, artifacts, workflow controls). |
| **5** | `version_number` & `version_status` | `INTEGER` + `VARCHAR(24)` | Monotonic integer version (`>= 1`). Strictly `'draft'` or `'published'` (immutable once `'published'`). Version publication freezes the contract; it does **not** authorize or enable execution. |
| **5b** | `lifecycle_status` & `is_enabled` | `VARCHAR(24)` + `BOOLEAN` | Definition-level governance/lifecycle state on `capability_definitions`: `'registered' \| 'validated' \| 'authorized' \| 'enabled' \| 'disabled' \| 'deprecated' \| 'retired'`. `is_enabled` is `True` **only** when `lifecycle_status = 'enabled'`. |
| **6** | `input_schema_json` | `JSONB` | JSON Schema (Draft 2020-12 or Draft-07), max 64 KiB, max nesting depth 16. Accompanied by `schema_hash` (SHA-256). |
| **7** | `output_schema_json` | `JSONB` (nullable) | JSON Schema describing expected structured output, max 64 KiB, max depth 16. Used for downstream workflow step mapping and verification. |
| **8** | `required_permissions` | `JSONB` / `TEXT[]` | Required RBAC roles (`Administrator`, `Manager`, `system_worker`) and fine-grained permission scopes (e.g., `["inventory:write", "wms:replenish"]`). |
| **9** | `scope_support` | `VARCHAR(24)` | Supported tenant/store scope: `store_required` (must have `store_id`), `org_or_store` (supports both store-scoped and Admin org-wide), `org_only` (org-level governance only). |
| **10** | `rw_classification` | `VARCHAR(16)` | `read_only` or `write`. Determines whether capability can run in Copilot's read-only loop or must pass write/approval gates. |
| **11** | `side_effect_class` | `VARCHAR(32)` | `none`, `internal_reversible` (e.g., shelf replenish, task creation), `internal_irreversible` (e.g., ledger commit), `external_mcp`, `notification`, `financial_commitment` (e.g., PO creation). |
| **12** | `idempotency_mode` | `VARCHAR(24)` | `native_idempotent` (supports `idempotency_key` / `reference_id` deduplication), `required_key` (platform-enforced key before dispatch), `non_idempotent` (retries strictly forbidden: `allow_retries=False`). |
| **13** | `timeout_retry_policy` | `JSONB` | `{ "timeout_seconds": 15.0, "connect_timeout_seconds": 5.0, "max_retries": 0..3, "retry_on_read_only_only": true }`. Write/non-idempotent capabilities force `max_retries = 0`. |
| **14** | `verification_mode` | `VARCHAR(32)` | `none` (reads), `db_read_back` (verify persisted `StockMovement`, `PurchaseOrder`, `ServiceTicket`, etc.), `mcp_verification_hook` (optional read-back tool), `operator_reconciliation` (requires manual reconciliation on indeterminate outcome). |
| **15** | `dependencies_json` | `JSONB` | Required integrations: `{ "mcp_server_id": uuid?, "adapter_key": str?, "requires_analytics_pool": bool, "required_tables": [...] }`. |
| **16** | `autonomy_eligibility` | `VARCHAR(32)` | Maximum autonomy allowed by the capability itself: `auto_eligible`, `confirm_only` (requires interactive confirmation), `h_approval_required` (always requires formal H-approval), `manual_only` (never autonomous). Policy Engine can restrict further, never loosen. |
| **17** | `approval_requirements` | `JSONB` | Default approval metadata: `{ "default_class": "none" | "A" | "H", "require_initiator_confirm": true, "h_approval_ttl_minutes": int? }`. |
| **18** | `risk_level` | `VARCHAR(16)` | `low`, `medium`, `high`, `critical`. Used by Policy Engine for threshold and role gating. |
| **19** | `audit_metadata_json` | `JSONB` | `{ "visibility_scope": "store_policy_permitted" | "admin_only", "redact_fields": [...], "audit_input_args": true, "audit_output_summary": true }`. |

---

## 3. Relational Columns vs. JSONB Split

Carrying forward Phase 1's strict boundary rule (**never store tenant ownership, RBAC roles, lifecycle state, or approval status exclusively in JSONB**), the contract is split cleanly:

| Belongs in Relational Columns (SQL-Enforced & Indexed) | Belongs in JSONB (`contract_json` / `input_schema_json` / `output_schema_json`) |
|---|---|
| `id`, `organization_id`, `store_id` (tenant/store ownership & RLS) | `input_schema_json` & `output_schema_json` (JSON Schema AST) |
| `capability_key`, `capability_source`, `department`, `category` | `timeout_retry_policy` (backoff multipliers, jitter) |
| `mcp_tool_id` / `mcp_server_id` (FK integrity to MCP registry) | `dependencies_json` (required tables, adapter hints, feature flags) |
| `version_number`, `version_status` (`draft` \| `published`), `spec_hash` | `audit_metadata_json` (redaction field lists, summary templates) |
| `lifecycle_status` (`registered`..`retired`), `is_enabled` | `approval_requirements` (parameterized threshold hints) |
| `rw_classification`, `side_effect_class`, `risk_level`, `autonomy_eligibility` | `ui_metadata_json` (display icon, form hints for Phase 5 Builder) |
| `scope_support`, `idempotency_mode`, `verification_mode` | `required_permissions` (fine-grained scope strings alongside relational role checks) |
| `approved_by_user_id`, `approved_at`, `deprecated_at`, `sunset_at` | — |

---

## 4. Capability Versioning & Lifecycle Management

### 4.1 Version Publication vs. Definition Lifecycle & Authorization
Phase 2 strictly separates three distinct concerns:
1. **Version Publication (`capability_versions.version_status`)**: `'draft' -> 'published'`. Publishing freezes `input_schema_json`, `output_schema_json`, and `spec_hash` (protected by `BEFORE UPDATE OR DELETE` trigger + `REVOKE DELETE FROM app_runtime`). **Publishing a version does NOT authorize or enable it for execution.**
2. **Definition Lifecycle (`capability_definitions.lifecycle_status`)**:
   - `'registered'` -> `'validated'` -> `'authorized'` -> `'enabled'` <-> `'disabled'` -> `'deprecated'` -> `'retired'`.
   - Transitioning `'validated' -> 'authorized'` requires explicit Administrator governance approval (`approved_by_user_id`, `approved_at`) or verified `system_seed` status.
   - Transitioning `'authorized' -> 'enabled'` sets `is_enabled = True` and requires `active_version_id` to reference a `'published'` version belonging to the same `capability_definition_id`.
3. **In-Flight Pinning**: `workflow_execution_steps` and `action_proposals` pin `capability_version_id` and `spec_hash` at creation time.

### 4.2 Registration, Update, Deprecation, and Retirement Without Breaking In-Flight Workflows

```mermaid
stateDiagram-v2
    [*] --> registered: Built-in sync or MCP discovery (v1 draft)
    registered --> validated: Schema & metadata validation passes
    validated --> authorized: Admin governance approval (v1 published)
    authorized --> enabled: Explicit activation (is_enabled=True)
    enabled --> disabled: Admin pauses capability (is_enabled=False)
    disabled --> enabled: Re-activated
    enabled --> deprecated: Marked deprecated (sunset_at set)
    disabled --> deprecated: Marked deprecated
    deprecated --> retired: Sunset reached & 0 active workflows
    retired --> [*]
```

1. **New Version Registration (`v1` -> `v2`)**:
   - Updating a capability's schema, risk level, or timeout creates `v2` (`version_status = 'draft'`), validates it, and upon approval publishes `v2` and updates `capability_definitions.active_version_id = v2.id`.
   - For MCP tools, if `tools/list` detects a `schema_hash` change, the Registry creates a new `draft` version, **automatically disables** the capability (`is_enabled = False`), and reverts governance approval to `pending_approval` until an Administrator re-approves `v2`.
2. **In-Flight Workflow Pinning**:
   - `workflow_definitions` and `workflow_execution_steps` pin `capability_version_id` (and `spec_hash`) at instantiation/step creation time.
   - If `v1` is deprecated or `v2` is published while a `workflow_executions` run is `running` or `awaiting_approval`, the in-flight step continues using its pinned `v1` contract (unless `v1` was emergency-disabled for a security incident).
3. **Deprecation & Retirement**:
   - **Deprecated**: `deprecated_at` and optional `sunset_at` + `replacement_capability_key` are set. New `activity_definitions` / `workflow_definitions` emit a validation warning and cannot bind to deprecated capabilities once `sunset_at` passes; existing workflows continue running until `retired`.
   - **Retired**: Capability cannot be discovered by the Planner or bound to new workflows. Existing completed/audited records retain their FK to the immutable `capability_versions` row.

