# Phase 2: Universal Capability Registry Design

> **Phase**: Phase 2 — Design-Only Specification (Zero Code, SQL, Migration, or Git Changes)
> **Status**: Proposed Design for Review
> **Scope**: Unified Discovery, Normalization, Validation, Collision Detection, Health Tracking, and Planner Exposure

---

## 1. Current Implementation Gaps Addressed

Inspection of the current codebase (`backend/src/app/services/copilot_tool_catalog.py`, `copilot_tool_executor.py`, `mcp_tool_service.py`, `schemas/mcp.py`) revealed four concrete gaps that the Universal Capability Registry resolves:
1. **Hardcoded Internal Routing**: `CopilotToolCatalog` hardcodes 14 read tools and 5 write tools (`sim.aut_11..30`), while 15+ simulated adapter methods (`wms.adjust_inventory`, `hr.create_shift`, `task_desk.send_notification`, etc.) are REST-only.
2. **Silent MCP Tool Name Collisions**: `CopilotToolCatalog.build_catalog` keys MCP tools as `f"mcp.{tool.name}"`. Two healthy MCP servers exposing the same `tool.name` in the same org/store silently overwrite each other.
3. **Unenforced `allowed_roles` & Missing `requires_h_approval` Input**: `MCPTool.action_policy_json` stores `allowed_roles`, but `CopilotToolCatalog` and `MCPToolRepository.list_tools` never filter by it. Furthermore, `MCPActionPolicyInput` (`schemas/mcp.py`) omits `requires_h_approval`, even though `copilot_graph.py:467` reads it.
4. **Autonomous Engine Isolation**: `AutonomousExecutionService` cannot discover or invoke MCP or dynamic capabilities.

---

## 2. Overall Capability Registry Architecture

```mermaid
flowchart TB
    subgraph Sources["Capability Sources"]
        Int["Internal Adapters\n(POS, WMS, ERP, HR, TaskDesk)"]
        MCP["External MCP Servers\n(Streamable HTTP)"]
        Ana["Analytics Engine\n(analytics_readonly + curated views)"]
        Plat["Platform Services\n(H-Approval, Notifications, Artifacts)"]
    end

    subgraph Registry["Universal Capability Registry"]
        Norm["Source Normalizer\n(UniversalCapabilityContract)"]
        Val["Schema & Metadata Validator\n(Draft 2020-12/07, Depth<=16, Size<=64KiB)"]
        Coll["Collision & Version Manager\n(Canonical Key + spec_hash)"]
        Health["Health & Circuit Breaker\n(healthy / degraded / unreachable)"]
        Store[("capability_definitions\ncapability_versions\ncapability_health\n+ mcp_tools")]
    end

    subgraph Consumers["Authorized Consumers"]
        Planner["Autonomous Planner\n(Evolved CopilotGraph)"]
        Builder["Activity & Workflow Builder\n(NL & Visual)"]
        WF["Workflow Engine\n(AutonomousWorkerService)"]
        Policy["Deterministic Policy Engine"]
    end

    Int & MCP & Ana & Plat --> Norm
    Norm --> Val --> Coll --> Store
    Health --> Store
    Store --> Policy
    Policy --> Planner & Builder & WF
```

---

## 3. Five-State Capability Trust & Readiness Model

**Core Principle**: MCP discovery **never** implies trust or executability. Every capability passes through five strictly separated states:

| State | Backing DB State | Executable? | Visible to Planner? |
|---|---|---|---|
| **1. Discovered** | Ephemeral MCP `tools/list` or manifest payload (pre-insert) | **No** | **No** |
| **2. Registered** | `lifecycle_status = 'registered'`, `version_status = 'draft'`, `is_enabled = False` | **No** | **No** |
| **3. Validated** | `lifecycle_status = 'validated'`, schema/SSRF checks passed, `is_enabled = False` | **No** | **No** (Admin governance UI only) |
| **4. Authorized** | `lifecycle_status = 'authorized'`, `version_status = 'published'`, `approved_by_user_id` set, `is_enabled = False` | **No** | **No** |
| **5. Enabled** | `lifecycle_status = 'enabled'`, `is_enabled = True`, `active_version_id` published, `health_status IN ('healthy', 'degraded')` | **Yes** (Policy-gated) | **Yes** (RBAC & scope filtered) |

*Note*: Version publication (`version_status = 'published'`) freezes the contract snapshot and is **never** conflated with capability authorization (`lifecycle_status = 'authorized'`) or activation (`is_enabled = True`). Post-enabled states (`disabled`, `deprecated`, `retired`) remove the capability from the Planner catalog while preserving pinned in-flight `workflow_execution_steps`.

### Capability Registration Lifecycle

```mermaid
flowchart LR
    D["1. Discovered\n(Untrusted Raw Metadata)"] -->|"Normalize & Assign Canonical Key"| R["2. Registered\n(Pending Validation)"]
    R -->|"JSON Schema + Metadata + SSRF Check"| V["3. Validated\n(Pending Admin Approval)"]
    V -->|"Admin Approval + Policy Binding\n(or Verified Built-in Seed)"| A["4. Authorized\n(Approved, is_enabled=False)"]
    A -->|"Explicit Activation + Healthy Check"| E["5. Enabled\n(Discoverable & Policy-Gated)"]
    E -->|"Schema Hash Drift / Unhealthy"| V
```

---

## 4. Core Registry Responsibilities

### 4.1 Registering Built-In Capabilities (`internal`, `analytics`, `platform`)
- Built-in capabilities are declared in structured Python/YAML manifests alongside their Pydantic input/output schemas and adapter bindings.
- On startup or seed migration, `CapabilityRegistryService.sync_builtin_capabilities()` upserts `capability_definitions` (`organization_id` scoped or global platform catalog) and immutable `capability_versions` (`version_status = 'published'`, `creation_source = 'system_seed'`).
- **Scope**: Includes the existing 14 read + 5 write tools, plus newly exposed adapter operations (e.g., `wms.adjust_inventory`, `wms.receive_stock`, `hr.create_shift`, `task_desk.send_notification`), `analytics.query.execute`, and `platform.h_approval.request`.

### 4.2 Discovering & Normalizing MCP Capabilities (`mcp`)
- `MCPServerService.discover_tools` fetches `tools/list` (bounded: <= 20 pages, <= 500 tools).
- `CapabilityNormalizer` maps each `MCPTool` into a `UniversalCapabilityContract`:
  - **Stable MCP Server Identity & Canonical Key**: `mcp.<server_slug>.<tool_name>`, where `server_slug` is an immutable slug assigned when `mcp_servers` is created (derived from `config_key` or normalized `name` + `-{server_id[:8]}`). Renaming `mcp_servers.name` never mutates `server_slug` or breaks `capability_key` references.
  - **Default-Deny Defaults**: `rw_classification = 'write'`, `risk_level = 'high'`, `autonomy_eligibility = 'h_approval_required'`, `is_enabled = False`, `approval_status = 'pending_approval'`.
  - **Untrusted Description**: Stored raw in DB for audit; wrapped in `<untrusted_data source="mcp_desc">` whenever exposed to the LLM Planner.

### 4.3 Schema & Metadata Validation
- Enforces JSON Schema Draft 2020-12 or Draft-07 validity, `<= 64 KiB` serialized size, `<= 16` nesting depth, and valid JSON Schema types.
- Computes canonical `schema_hash` and `spec_hash` (SHA-256).
- Rejects capabilities that declare `scope_support = 'org_only'` while targeting store-only operational tables, or MCP capabilities whose server has `tenant_context_mode = 'unconfigured'`.

### 4.4 Scope Coexistence, Duplicate & Conflict Detection
- **Coexistence Model**:
  1. **Platform-Global Built-Ins** (`organization_id IS NULL, store_id IS NULL`): Globally unique `capability_key` (e.g., `internal.*`, `analytics.*`, `platform.*`). Tenants cannot register `organization_id IS NULL` rows or shadow built-in keys.
  2. **Organization-Wide Capabilities** (`organization_id = org, store_id IS NULL`): Unique within `(organization_id, store_id IS NULL, capability_key)`.
  3. **Store-Scoped Capabilities** (`organization_id = org, store_id = store`): Unique within `(organization_id, store_id, capability_key)`.
- **Conflict Handling**: `capability_definitions` enforces uniqueness on `(COALESCE(organization_id, zero_uuid), COALESCE(store_id, zero_uuid), capability_key)` where `lifecycle_status != 'retired'`. Any attempt to claim a built-in key at tenant scope or register a duplicate key within the same scope raises `CapabilityConflictError` and records `capability.conflict_detected` in `audit_logs`.

### 4.5 Health & Availability Tracking
- `capability_health` tracks mutable runtime health separately from immutable `capability_versions`:
  - `health_status`: `healthy`, `degraded`, `unavailable`, `circuit_open`.
  - `consecutive_failures`, `last_checked_at`, `last_success_at`, `last_error_code`.
- For `mcp` capabilities, health inherits from `mcp_servers.health_status` plus per-tool circuit-breaker state (e.g., 5 consecutive timeouts open the circuit for 60s).
- `unavailable` or `circuit_open` capabilities are excluded from Planner discovery and fail closed at execution time.

### 4.6 Tenant/Store Ownership & Exposure to Planner / Activity Builder
- **Ownership**: Capabilities are either platform-global (`organization_id IS NULL` for built-in templates), organization-wide (`store_id IS NULL`), or store-specific (`store_id IS NOT NULL`). Managers only see capabilities enabled for their `store_id` or org-wide capabilities permitted for `Manager` role.
- **Planner Exposure**: `CapabilityRegistryService.list_for_planner(ctx, department?, rw_classification?)` returns **only** `Enabled` capabilities where:
  1. `version_status == 'published'` and `is_enabled == True`.
  2. `health_status IN ('healthy', 'degraded')`.
  3. Caller's `role` is permitted by `required_permissions` (fixing the unenforced `allowed_roles` bug!).
  4. Capability `scope_support` matches caller's `scope_mode`.
- **Activity Builder Exposure**: Exposes input/output schemas, `autonomy_eligibility`, `risk_level`, and `verification_mode` so the Visual Activity Builder and NL Activity Draft generator can type-check step-to-step parameter mappings before saving an `activity_versions` draft.

