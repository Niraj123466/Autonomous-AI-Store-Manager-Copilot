# Phase 2: Database Design for Capability Registry & Policy Engine

> **Phase**: Phase 2 — Design-Only Specification (Zero Migrations Created or Executed)
> **Status**: Proposed Design for Review
> **Baseline**: Phase 1 Design (41 baseline + 6 platform + `security_ctx.active_contexts` = 48 tables + 7 `analytics.v_*` views)

---

## 1. Evaluation of Phase 1 Schema vs. Phase 2 Needs

### Review of Phase 1 Tables
Phase 1 introduced 6 platform tables (`activity_definitions`, `activity_versions`, `workflow_definitions`, `workflow_executions`, `workflow_execution_steps`, `generated_artifacts`) plus `security_ctx.active_contexts` (and `security_ctx.analytics_tickets` for hash-only 30s single-use tickets), alongside existing `mcp_servers`, `mcp_tools`, `policy_records`, `h_approval_requests`, and `audit_logs`.

**Can Phase 1's 6 tables alone support the Universal Capability Registry and Policy Engine?**
**Partially, but not cleanly without dedicated registry and policy tables:**
- `mcp_tools` only represents **external MCP** tools—it cannot store `internal`, `analytics`, or `platform` capabilities, nor immutable version history (`v1`, `v2`) or per-capability health/circuit-breaker state.
- `policy_records` is a flat key-value JSONB store (`policy_key -> policy_value_json`), ideal for operational thresholds (`monitoring.sales_shortfall`, `autonomous.purchasing`), but lacks **structured policy rules**, **versioning**, and **per-evaluation auditability** (`policy_evaluation_logs`).
- `workflow_execution_steps` currently stores `capability_source` and `capability_identifier` as strings, without a FK to an immutable `capability_versions` snapshot.

### Minimal, Non-Duplicative Phase 2 Schema Additions
To avoid duplicating `mcp_tools` or `policy_records`, Phase 2 proposes **5 focused tables** (bringing the target schema from **48** to **53** tables, plus `analytics_tickets` in `security_ctx` = **54** if counted, or **53** public/security tables) and **2 lightweight column extensions**:

1. **`capability_definitions`**: Canonical capability identity across all 4 sources (`internal`, `mcp`, `analytics`, `platform`), optional `mcp_tool_id` FK (avoiding duplication of MCP transport/discovery columns), and `active_version_id`.
2. **`capability_versions`**: Immutable published capability contracts (`input_schema_json`, `output_schema_json`, `rw_classification`, `risk_level`, `autonomy_eligibility`, `required_permissions`, `spec_hash`), protected by a `BEFORE UPDATE OR DELETE` trigger.
3. **`capability_health`**: Mutable operational health & circuit-breaker state (`healthy`, `degraded`, `unavailable`, `circuit_open`), separated from immutable `capability_versions`.
4. **`policy_definitions`**: Versioned, structured authorization/threshold/hours/department policy rules (`Store > Org > Capability > Global`), complementing `policy_records` key-value operational configs.
5. **`policy_evaluation_logs`**: Append-only deterministic evaluation trace (`outcome`, `matched_rules_json`, `constraints_json`, `reason_code`) linked to `workflow_execution_steps` / `action_proposals`.

*Extensions to existing/Phase 1 tables*:
- `mcp_servers`: Add immutable `server_slug` (`VARCHAR(64)`, NOT NULL, unique per `(organization_id, store_id)` where `deleted_at IS NULL`) so `capability_key` (`mcp.<server_slug>.<tool_name>`) remains stable if `name` is renamed.
- `workflow_execution_steps`: Add nullable `capability_version_id` (`UUID`, FK `capability_versions.id ON DELETE RESTRICT`) and `policy_evaluation_id` (`UUID`, FK `policy_evaluation_logs.id ON DELETE SET NULL`), with tenant-consistent composite FKs.
- `action_proposals`: Add nullable `capability_version_id` (`UUID`, FK `capability_versions.id ON DELETE RESTRICT`) and `policy_evaluation_id` (`UUID`, FK `policy_evaluation_logs.id ON DELETE SET NULL`).
- `h_approval_requests`: Add nullable `capability_definition_id` (`UUID`), `capability_version_id` (`UUID`), `canonical_arguments_hash` (`VARCHAR(64)`), and `policy_evaluation_id` (`UUID`) to bind every approval cryptographically to exact capability, version, arguments, actor, tenant, and policy evaluation.

---

## 2. Entity-Relationship Diagram

```mermaid
erDiagram
    organizations ||--o{ capability_definitions : "scopes_optional"
    stores ||--o{ capability_definitions : "scopes_optional"
    mcp_tools ||--o| capability_definitions : "backs_mcp_optional"
    capability_definitions ||--o{ capability_versions : "versions"
    capability_definitions ||--o| capability_versions : "active_version"
    capability_definitions ||--o| capability_health : "tracks_health"

    capability_versions ||--o{ workflow_execution_steps : "pins_version"
    capability_versions ||--o{ action_proposals : "pins_version"

    organizations ||--o{ policy_definitions : "scopes_optional"
    stores ||--o{ policy_definitions : "scopes_optional"
    capability_definitions ||--o{ policy_definitions : "targets_optional"

    organizations ||--o{ policy_evaluation_logs : "scopes"
    stores ||--o{ policy_evaluation_logs : "scopes_optional"
    capability_versions ||--o{ policy_evaluation_logs : "evaluated_against"
    workflow_execution_steps ||--o{ policy_evaluation_logs : "audits_optional"
    action_proposals ||--o{ policy_evaluation_logs : "audits_optional"
```

---

## 3. Detailed Table Specifications

### 3.1 `capability_definitions`
- **Purpose**: Stable logical identity, ownership, and lifecycle state for any capability.
- **Primary Key**: `id` (`UUID`, `default=uuid.uuid4`)
- **Organization / Store Ownership**: `organization_id` (`UUID`, NULLABLE — `NULL` = platform-global built-in template, non-NULL = org/store owned), `store_id` (`UUID`, NULLABLE). Composite FK `(organization_id, store_id) -> stores(organization_id, id) ON DELETE RESTRICT` when `store_id IS NOT NULL`.
- **Important Columns**:
  - `capability_key` (`VARCHAR(160)`, NOT NULL) — e.g., `internal.wms.replenish_shelf`, `mcp.pos_ext.get_receipt`
  - `name` (`VARCHAR(160)`, NOT NULL), `description` (`TEXT`, NULLABLE)
  - `capability_source` (`VARCHAR(24)`, NOT NULL) — CHECK `IN ('internal', 'mcp', 'analytics', 'platform')`
  - `department` (`VARCHAR(64)`, NOT NULL) — CHECK against the 12 department slugs
  - `category` (`VARCHAR(64)`, NOT NULL)
  - `mcp_tool_id` (`UUID`, NULLABLE, FK `mcp_tools.id ON DELETE RESTRICT`) — CHECK `(capability_source = 'mcp' AND mcp_tool_id IS NOT NULL) OR (capability_source != 'mcp' AND mcp_tool_id IS NULL)`
  - `lifecycle_status` (`VARCHAR(24)`, NOT NULL, default `'registered'`) — CHECK `IN ('registered', 'validated', 'authorized', 'enabled', 'disabled', 'deprecated', 'retired')`
  - `is_enabled` (`BOOLEAN`, NOT NULL, default `False`) — CHECK `NOT is_enabled OR lifecycle_status = 'enabled'`
  - `active_version_id` (`UUID`, NULLABLE, FK `capability_versions.id ON DELETE SET NULL`)
  - `deprecated_at` (`TIMESTAMPTZ`, NULLABLE), `sunset_at` (`TIMESTAMPTZ`, NULLABLE), `replacement_capability_key` (`VARCHAR(160)`, NULLABLE)
  - `created_at`, `updated_at` (`TIMESTAMPTZ`, NOT NULL)
- **Unique Constraints & Composite Integrity Indexes**:
  - `uq_cap_defs_scope_key`: Unique on `(COALESCE(organization_id, '00000000-0000-0000-0000-000000000000'::uuid), COALESCE(store_id, '00000000-0000-0000-0000-000000000000'::uuid), capability_key)` where `lifecycle_status != 'retired'`.
  - `uq_cap_defs_id_org_store`: `UNIQUE NULLS NOT DISTINCT (id, organization_id, store_id)` (PostgreSQL 15+) — target for child `capability_versions` and `capability_health` composite FKs so children **cannot** cross tenant boundaries.
  - `fk_cap_defs_active_version_same_def`: Composite FK `(id, active_version_id) -> capability_versions(capability_definition_id, id) DEFERRABLE INITIALLY DEFERRED` — guarantees `active_version_id` **must** belong to this exact `capability_definition_id`.
  - `ix_cap_defs_planner_lookup`: `(organization_id, store_id, is_enabled, department, capability_source)`
- **RLS Requirements**: `ENABLE` + `FORCE ROW LEVEL SECURITY`. `SELECT` allows `organization_id IS NULL` (global built-ins) OR `organization_id = security_ctx.current_org_id()` (with `store_id IS NULL OR store_id = security_ctx.current_store_id()`). `INSERT/UPDATE/DELETE` restricted to matching `organization_id` (and non-NULL `organization_id`, preventing tenants from mutating global built-ins).

### 3.2 `capability_versions`
- **Purpose**: Immutable contract snapshots (`input_schema_json`, `output_schema_json`, permissions, risk, verification).
- **Primary Key**: `id` (`UUID`)
- **Organization / Store Ownership**: `organization_id` (`UUID`, NULLABLE), `store_id` (`UUID`, NULLABLE).
- **Important Columns**:
  - `capability_definition_id` (`UUID`, NOT NULL, FK `capability_definitions.id ON DELETE RESTRICT`)
  - `version_number` (`INTEGER`, NOT NULL, CHECK `>= 1`)
  - `version_status` (`VARCHAR(24)`, NOT NULL, default `'draft'`) — CHECK `IN ('draft', 'published')`
  - `rw_classification` (`VARCHAR(16)`, NOT NULL) — CHECK `IN ('read_only', 'write')`
  - `side_effect_class` (`VARCHAR(32)`, NOT NULL)
  - `risk_level` (`VARCHAR(16)`, NOT NULL) — CHECK `IN ('low', 'medium', 'high', 'critical')`
  - `autonomy_eligibility` (`VARCHAR(32)`, NOT NULL) — CHECK `IN ('auto_eligible', 'confirm_only', 'h_approval_required', 'manual_only')`
  - `scope_support` (`VARCHAR(24)`, NOT NULL) — CHECK `IN ('store_required', 'org_or_store', 'org_only')`
  - `idempotency_mode` (`VARCHAR(24)`, NOT NULL) — CHECK `IN ('native_idempotent', 'required_key', 'non_idempotent')`
  - `verification_mode` (`VARCHAR(32)`, NOT NULL)
  - `required_permissions_json` (`JSONB`, NOT NULL, default `'{}'`)
  - `input_schema_json` (`JSONB`, NOT NULL), `output_schema_json` (`JSONB`, NULLABLE)
  - `timeout_retry_policy_json` (`JSONB`, NOT NULL, default `'{}'`)
  - `dependencies_json` (`JSONB`, NOT NULL, default `'{}'`)
  - `approval_requirements_json` (`JSONB`, NOT NULL, default `'{}'`)
  - `audit_metadata_json` (`JSONB`, NOT NULL, default `'{}'`)
  - `schema_hash` (`VARCHAR(64)`, NOT NULL), `spec_hash` (`VARCHAR(64)`, NOT NULL)
  - `approved_by_user_id` (`UUID`, NULLABLE, FK `users.id ON DELETE SET NULL`), `approved_at` (`TIMESTAMPTZ`, NULLABLE)
  - `created_at` (`TIMESTAMPTZ`, NOT NULL)
- **Unique Constraints, Composite FKs & Triggers**:
  - `uq_cap_versions_def_num`: `UNIQUE (capability_definition_id, version_number)`
  - `uq_cap_versions_def_id`: `UNIQUE (capability_definition_id, id)` (target for `capability_definitions.fk_cap_defs_active_version_same_def`).
  - `fk_cap_versions_parent_scope`: Composite FK `(capability_definition_id, organization_id, store_id) -> capability_definitions(id, organization_id, store_id) ON DELETE RESTRICT` (with `NULLS NOT DISTINCT` target) — enforces that every version **must** share the exact ownership scope of its parent definition.
  - `BEFORE UPDATE OR DELETE` trigger blocking any mutation when `OLD.version_status = 'published'`, plus `REVOKE DELETE ON capability_versions FROM app_runtime`.
- **RLS Requirements**: `FORCE ROW LEVEL SECURITY` matching `capability_definitions`.

### 3.3 `capability_health`
- **Purpose**: Mutable operational health & circuit-breaker state per `capability_definition_id` (and optional `store_id`).
- **Primary Key**: `id` (`UUID`)
- **Important Columns**: `capability_definition_id` (`UUID`, NOT NULL, FK `capability_definitions.id ON DELETE CASCADE`), `organization_id` (`UUID`, NULLABLE), `store_id` (`UUID`, NULLABLE), `health_status` (`VARCHAR(24)`, NOT NULL, default `'healthy'` — CHECK `IN ('healthy', 'degraded', 'unavailable', 'circuit_open')`), `consecutive_failures` (`INTEGER`, NOT NULL, default `0`), `circuit_open_until` (`TIMESTAMPTZ`, NULLABLE), `last_checked_at` (`TIMESTAMPTZ`, NULLABLE), `last_success_at` (`TIMESTAMPTZ`, NULLABLE), `last_error_code` (`VARCHAR(64)`, NULLABLE).
- **Unique Constraints & Tenant Integrity**:
  - `uq_cap_health_def_scope` on `(capability_definition_id, COALESCE(organization_id, zero_uuid), COALESCE(store_id, zero_uuid))`.
  - Composite FK `(organization_id, store_id) -> stores(organization_id, id) ON DELETE RESTRICT` when `store_id IS NOT NULL`, plus `BEFORE INSERT OR UPDATE` check/FK ensuring if parent `capability_definitions.organization_id IS NOT NULL`, `capability_health.organization_id` **must** equal parent's `organization_id` (and `store_id` if parent is store-bound), preventing cross-tenant health records.
- **RLS Requirements**: `FORCE ROW LEVEL SECURITY`.

### 3.4 `policy_definitions`
- **Purpose**: Structured, versioned policy rules (financial limits, quantity caps, working hours, department/role overrides) evaluated by `PolicyEngine`.
- **Primary Key**: `id` (`UUID`)
- **Organization / Store Ownership**: `organization_id` (`UUID`, NOT NULL, FK `organizations.id ON DELETE RESTRICT`), `store_id` (`UUID`, NULLABLE), composite FK to `stores(organization_id, id)`.
- **Important Columns**:
  - `policy_key` (`VARCHAR(128)`, NOT NULL), `version_number` (`INTEGER`, NOT NULL, CHECK `>= 1`)
  - `status` (`VARCHAR(24)`, NOT NULL, default `'draft'`) — CHECK `IN ('draft', 'published', 'disabled', 'archived')`
  - `target_department` (`VARCHAR(64)`, NULLABLE), `target_capability_key` (`VARCHAR(160)`, NULLABLE)
  - `priority` (`INTEGER`, NOT NULL, default `100`)
  - `rules_json` (`JSONB`, NOT NULL) — deterministic condition predicates, thresholds, `allow_store_relaxation` flag, and resulting outcome (`ALLOW` | `DENY` | `REQUIRE_APPROVAL` | `ALLOW_WITH_CONSTRAINTS`)
  - `spec_hash` (`VARCHAR(64)`, NOT NULL)
  - `created_by_user_id` (`UUID`, NULLABLE), `published_by_user_id` (`UUID`, NULLABLE), `created_at`, `updated_at` (`TIMESTAMPTZ`)
- **Unique Constraints**: `uq_policy_defs_scope_key_ver` on `(organization_id, COALESCE(store_id, zero_uuid), policy_key, version_number)`.
- **RLS Requirements**: `FORCE ROW LEVEL SECURITY` scoped to `organization_id` and `store_id`.

### 3.5 `policy_evaluation_logs`
- **Purpose**: Immutable, append-only record of every `PolicyEngine.evaluate()` decision for compliance, debugging, and replay.
- **Primary Key**: `id` (`UUID`)
- **Organization / Store Ownership**: `organization_id` (`UUID`, NOT NULL), `store_id` (`UUID`, NULLABLE).
- **Important Columns**:
  - `capability_version_id` (`UUID`, NULLABLE, FK `capability_versions.id ON DELETE RESTRICT`)
  - `capability_key` (`VARCHAR(160)`, NOT NULL)
  - `actor_user_id` (`UUID`, NULLABLE), `actor_role` (`VARCHAR(32)`, NOT NULL), `channel` (`VARCHAR(24)`, NOT NULL — `'copilot' | 'autonomous_worker' | 'api'`)
  - `outcome` (`VARCHAR(32)`, NOT NULL) — CHECK `IN ('ALLOW', 'DENY', 'REQUIRE_APPROVAL', 'ALLOW_WITH_CONSTRAINTS')`
  - `reason_code` (`VARCHAR(64)`, NOT NULL)
  - `canonical_arguments_hash` (`VARCHAR(64)`, NOT NULL)
  - `financial_evidence_json` (`JSONB`, NOT NULL, default `'{}'`) — stores `resolved_amount`, `currency`, `valuation_basis`, `authoritative_source`, `resolved_at`, `calculation_inputs`
  - `matched_policy_ids_json` (`JSONB`, NOT NULL, default `'[]'`)
  - `constraints_json` (`JSONB`, NOT NULL, default `'{}'`)
  - `evaluated_at` (`TIMESTAMPTZ`, NOT NULL, `server_default=now()`)
- **Tenant Integrity & Immutability**: Composite FK `(organization_id, store_id) -> stores(organization_id, id) ON DELETE RESTRICT` when `store_id IS NOT NULL`; `BEFORE UPDATE OR DELETE` trigger + `REVOKE UPDATE, DELETE, TRUNCATE FROM app_runtime` (matching `audit_logs`).
- **RLS Requirements**: `FORCE ROW LEVEL SECURITY` (`SELECT` & `INSERT` only).

---

## 4. Migration & Rollback Implications (Carrying Forward Phase 1 Criteria)

- **Zero Migrations Created Now**: All migrations remain design-only.
- **Phase 1 Mandatory Criterion #3 (Rollback Preservation)**:
  - Future Phase 2 migrations (`0015_capability_registry_schema`, `0016_policy_engine_schema`, `0017_seed_builtin_capabilities`) must be **strictly additive** and **never** delete seeded `activity_definitions` (`0013`) or workflow-referenced `capability_versions` / `activity_versions` during rollback unless explicitly downgrading the entire Phase 2 schema when zero `workflow_executions` reference them.
  - Downgrading `0017` (seed capabilities) must only remove `creation_source = 'system_seed'` rows that have zero references in `workflow_execution_steps` or `action_proposals`, preserving all workflow-referenced and seeded `activity_definitions` records intact.

