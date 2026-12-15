# Data Model: Dynamic MCP Tool Registry

**Feature**: `003-mcp-tool-registry`  
**Date**: 2026-12-17  
**Database**: PostgreSQL 16 + SQLAlchemy 2.0 + Alembic

---

## 1. Entity Relationship Overview

```text
organizations (Feature 001)
  │ 1
  ├──< stores (Feature 001, optional scope on MCPServer/MCPTool)
  │
  └──< mcp_servers (1:N)
         │ 1
         └──< mcp_tools (1:N)
```

- An `MCPServer` belongs to an `Organization` (`organization_id`, NOT NULL) and optionally to a `Store` (`store_id`, nullable; `NULL` = organization-wide server).
- Tenant integrity is enforced at **both** the database level and application level:
  - Feature 001's `stores` table already defines `uq_stores_org_id` (`UNIQUE (organization_id, id)`). `mcp_servers` enforces `ForeignKeyConstraint(["organization_id", "store_id"], ["stores.organization_id", "stores.id"], ondelete="RESTRICT", name="fk_mcp_servers_org_store")` (PostgreSQL `MATCH SIMPLE`: when `store_id` is non-null, `(organization_id, store_id)` MUST exist in `stores`).
  - `mcp_servers` defines `uq_mcp_servers_id_org` (`UNIQUE (id, organization_id)`) and `uq_mcp_servers_id_org_store` (`UNIQUE (id, organization_id, store_id)`). `mcp_tools` enforces both `fk_mcp_tools_server_org` (`(server_id, organization_id) -> mcp_servers(id, organization_id)`) and `fk_mcp_tools_server_org_store` (`(server_id, organization_id, store_id) -> mcp_servers(id, organization_id, store_id)`), ensuring `mcp_tools` cannot diverge from its parent server's organization or non-null store scope. Application services also always derive `mcp_tools.organization_id` and `mcp_tools.store_id` directly from the parent `MCPServer`.
- Audit records are persisted in the existing `audit_logs` table (Feature 001) via `audit_service.record_event(...)`.

---

## 2. Table Definitions

### 2.1 `mcp_servers`

| Column | Type | Constraints | Description |
|---|---|---|---|
| `id` | `UUID` | `PK`, default `uuid4` | Stable server identifier |
| `organization_id` | `UUID` | `FK -> organizations.id (RESTRICT)`, `NOT NULL`, indexed | Owning organization |
| `store_id` | `UUID` | `NULL`, indexed; composite `FK (organization_id, store_id) -> stores(organization_id, id) (RESTRICT)` | Optional store scope (`NULL` = org-wide) |
| `name` | `VARCHAR(128)` | `NOT NULL` | Human-readable server name |
| `config_key` | `VARCHAR(128)` | `NULL` | Stable declarative sync key (defaults to `name` for config-synced servers) |
| `description` | `TEXT` | `NULL` | Optional server description (untrusted metadata, bounded) |
| `transport_type` | `VARCHAR(32)` | `NOT NULL`, `CHECK IN ('streamable_http', 'stdio')` | Transport protocol (`streamable_http` supported in 003) |
| `endpoint_url` | `VARCHAR(1024)` | `NULL` (required for `streamable_http`) | Remote MCP endpoint URL |
| `auth_config_json` | `JSONB` | `NOT NULL`, default `{}` | Encrypted credential envelope or `env_ref` metadata (never plaintext) |
| `timeout_seconds` | `FLOAT` | `NOT NULL`, default `15.0`, `CHECK (> 0 AND <= 60)` | Read timeout for MCP requests |
| `connect_timeout_seconds` | `FLOAT` | `NOT NULL`, default `5.0`, `CHECK (> 0 AND <= 30)` | Connect timeout |
| `max_retries` | `INTEGER` | `NOT NULL`, default `2`, `CHECK (>= 0 AND <= 3)` | Bounded retries for idempotent `initialize`/`tools/list` |
| `registration_source` | `VARCHAR(16)` | `NOT NULL`, `CHECK IN ('api', 'config')` | Origin of registration |
| `health_status` | `VARCHAR(32)` | `NOT NULL`, default `'pending'`, `CHECK IN ('pending', 'healthy', 'degraded', 'unreachable')` | Last observed connectivity/auth health |
| `health_message` | `VARCHAR(512)` | `NULL` | Sanitized last health/error summary (never contains secrets) |
| `is_active` | `BOOLEAN` | `NOT NULL`, default `true` | Admin activation toggle (independent of `health_status`) |
| `last_validated_at` | `TIMESTAMPTZ` | `NULL` | Timestamp of last connection validation |
| `last_discovered_at` | `TIMESTAMPTZ` | `NULL` | Timestamp of last tool discovery |
| `server_capabilities_json` | `JSONB` | `NULL` | Sanitized MCP `initialize` capabilities/serverInfo |
| `created_by_user_id` | `UUID` | `FK -> users.id (SET NULL)`, `NULL` | Admin who registered (if via API) |
| `deleted_at` | `TIMESTAMPTZ` | `NULL`, indexed | Soft-delete timestamp (`ADR-040`) |
| `created_at` | `TIMESTAMPTZ` | `NOT NULL`, `server_default=now()` | Creation timestamp |
| `updated_at` | `TIMESTAMPTZ` | `NOT NULL`, `server_default=now()` | Last update timestamp |

**Unique & Partial Unique Indexes**:
- `uq_mcp_servers_id_org`: `UNIQUE (id, organization_id)` (composite FK target for `mcp_tools`)
- `uq_mcp_servers_id_org_store`: `UNIQUE (id, organization_id, store_id)` (composite FK target for `mcp_tools`)
- `uq_mcp_servers_org_store_name_active`: `UNIQUE (organization_id, COALESCE(store_id, '00000000-0000-0000-0000-000000000000'), name) WHERE deleted_at IS NULL`
- `uq_mcp_servers_org_store_config_key_active`: `UNIQUE (organization_id, COALESCE(store_id, '00000000-0000-0000-0000-000000000000'), config_key) WHERE deleted_at IS NULL AND config_key IS NOT NULL`

---

### 2.2 `mcp_tools`

| Column | Type | Constraints | Description |
|---|---|---|---|
| `id` | `UUID` | `PK`, default `uuid4` | Stable tool identifier |
| `server_id` | `UUID` | `FK -> mcp_servers.id (RESTRICT)`, `NOT NULL`, indexed | Parent MCP server |
| `organization_id` | `UUID` | `FK -> organizations.id (RESTRICT)`, `NOT NULL`, indexed | Denormalized org scope |
| `store_id` | `UUID` | `FK -> stores.id (RESTRICT)`, `NULL`, indexed | Denormalized optional store scope |
| `name` | `VARCHAR(128)` | `NOT NULL` | MCP tool name |
| `description` | `TEXT` | `NULL` | Untrusted tool description (bounded to 4000 chars) |
| `input_schema_json` | `JSONB` | `NOT NULL` | Validated JSON Schema for tool arguments |
| `output_schema_json` | `JSONB` | `NULL` | Optional validated JSON Schema for tool output |
| `schema_hash` | `VARCHAR(64)` | `NOT NULL` | SHA-256 hash of canonical `(input_schema, output_schema)` |
| `discovered_classification` | `VARCHAR(32)` | `NOT NULL`, `CHECK IN ('read_only', 'write')` | Untrusted hint from server (`readOnlyHint` + `!destructiveHint`), or `write` |
| `effective_classification` | `VARCHAR(32)` | `NOT NULL`, default `'write'`, `CHECK IN ('read_only', 'write')` | Authoritative classification; defaults to `'write'` on discovery until Admin confirms `'read_only'` |
| `classification_override_reason` | `VARCHAR(512)` | `NULL` | Admin justification if overridden |
| `validation_status` | `VARCHAR(32)` | `NOT NULL`, `CHECK IN ('valid', 'invalid_schema', 'unavailable')` | Schema/availability status |
| `validation_error` | `VARCHAR(512)` | `NULL` | Diagnostic if `invalid_schema` |
| `approval_status` | `VARCHAR(32)` | `NOT NULL`, default `'pending_approval'`, `CHECK IN ('pending_approval', 'approved', 'rejected')` | Admin governance approval state |
| `is_active` | `BOOLEAN` | `NOT NULL`, default `false` | Admin activation flag (MUST be `false` unless `approved`) |
| `action_policy_json` | `JSONB` | `NOT NULL`, default `{}` | Policy metadata (e.g., `allowed_roles`, `require_confirmation`, `max_calls_per_minute`) |
| `approved_by_user_id` | `UUID` | `FK -> users.id (SET NULL)`, `NULL` | Admin who approved/rejected |
| `approved_at` | `TIMESTAMPTZ` | `NULL` | Approval/rejection timestamp |
| `last_discovered_at` | `TIMESTAMPTZ` | `NOT NULL` | Timestamp of last discovery observation |
| `created_at` | `TIMESTAMPTZ` | `NOT NULL`, `server_default=now()` | Creation timestamp |
| `updated_at` | `TIMESTAMPTZ` | `NOT NULL`, `server_default=now()` | Last update timestamp |

**Composite Foreign Keys & Indexes**:
- `fk_mcp_tools_server_org`: `FOREIGN KEY (server_id, organization_id) REFERENCES mcp_servers(id, organization_id) ON DELETE RESTRICT`
- `fk_mcp_tools_server_org_store`: `FOREIGN KEY (server_id, organization_id, store_id) REFERENCES mcp_servers(id, organization_id, store_id) ON DELETE RESTRICT`
- `uq_mcp_tools_server_name`: `UNIQUE (server_id, name)`
- `ix_mcp_tools_active_catalog`: `INDEX (organization_id, store_id, approval_status, is_active, validation_status)`

---

## 3. State Machines & Invariants

### 3.1 Tool Lifecycle Invariants

1. **Discovery**: New tools always start as `approval_status = 'pending_approval'`, `is_active = false`, and `effective_classification = 'write'` (default-deny, regardless of untrusted `discovered_classification` hint).
2. **Activation Guard**: `is_active = true` is **forbidden** unless `approval_status == 'approved'` AND `validation_status == 'valid'` AND parent `server.deleted_at IS NULL`.
3. **Schema or Classification Drift**: On re-discovery, if `new_schema_hash != old_schema_hash` OR `new_discovered_classification != old_discovered_classification` (e.g., server hint escalated from `read_only` to `write`):
   - Set `approval_status = 'pending_approval'`
   - Set `is_active = false`
   - Reset `effective_classification = 'write'` if `new_discovered_classification == 'write'`
   - Clear `approved_by_user_id` / `approved_at`
4. **Admin Effect Classification Override (`ADR-041`)**:
   - Promoting `effective_classification` to `'read_only'` requires explicit Administrator confirmation during approval or via `PATCH /classification`.
   - If an Admin changes `effective_classification` on an already-`approved` tool, automatically revert `approval_status = 'pending_approval'` and `is_active = false`.
5. **Disappeared & Rediscovered Tool**:
   - If a tool is absent in a successful discovery run for its server, set `validation_status = 'unavailable'` and `is_active = false`.
   - If a previously `unavailable` tool reappears in a later discovery run: re-validate its schema and set `validation_status = 'valid'` (keeping `is_active = false`; never auto-reactivate). If `schema_hash` or `discovered_classification` changed (or server identity changed), reset `approval_status = 'pending_approval'`; otherwise preserve prior `approval_status` and audit `mcp.tool.rediscovered`.
6. **Server Identity Change**: If `endpoint_url` or `transport_type` changes on `mcp_servers`:
   - Server `health_status = 'pending'`, `last_validated_at = NULL`, `server_capabilities_json = NULL`.
   - All tools on that server: `is_active = false`, and any `approved` tool reverts to `approval_status = 'pending_approval'`.
7. **Server Deactivation, Reactivation & Soft Delete (`ADR-040`)**:
   - Deactivating a server (`is_active = false`) immediately sets `is_active = false` on all associated tools.
   - Reactivating a server (`is_active = true`) restores server `is_active = true` while leaving its tools `is_active = false` until explicitly activated by an Administrator.
   - Soft-deleting a server sets `deleted_at = now()`, `is_active = false`, and sets `is_active = false` on all associated tools. Soft-deleted servers cannot be reactivated.
8. **Healthy Active Catalog Eligibility (`FR-012`)**:
   A tool is eligible for downstream agent exposure **if and only if**:
   - `tool.approval_status == 'approved'`
   - `tool.is_active == true`
   - `tool.validation_status == 'valid'`
   - `server.deleted_at IS NULL`
   - `server.is_active == true`
   - `server.health_status == 'healthy'`

