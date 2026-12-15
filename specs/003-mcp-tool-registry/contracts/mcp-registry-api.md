# API Contracts: Dynamic MCP Tool Registry (`/api/v1/mcp`)

**Feature**: `003-mcp-tool-registry`  
**Date**: 2026-12-17  
**Base Prefix**: `/api/v1/mcp`  
**Error Format**: Standard `ErrorResponse(error=ErrorDetail(code, message, details))` matching Feature 001/002.

---

## 1. Common Security & Redaction Rules

- **Authentication**: All endpoints require a valid Bearer JWT + active PostgreSQL `UserSession` (`get_current_context`).
- **RBAC**:
  - Server registration, update, soft-delete, validation, discovery, config-sync, tool approval/rejection, tool classification override, and tool activation/deactivation are **strictly `Administrator`-only** (`require_admin`). Any `Manager` call returns `403 Forbidden` and records an `audit_logs` denial event.
  - `GET /api/v1/mcp/tools` and `GET /api/v1/mcp/tools/{tool_id}`:
    - `Administrator`: can view all tools within their organization (optionally filtered by `store_id`, `server_id`, `approval_status`, `is_active`, `healthy_only`).
    - `Manager`: can **only** view tools matching the **Healthy Active Catalog** (`approved` + `is_active=true` + `valid` + parent server `is_active=true`, `deleted_at IS NULL`, `health_status='healthy'`) within their own `organization_id` and (`store_id IS NULL` OR `store_id == manager.store_id`). Attempting to query another store or non-active/unapproved tools returns `403` or empty/404 without leaking cross-tenant metadata.
- **Secret Redaction**: Responses for `MCPServerRead` NEVER return `ciphertext`, raw tokens, API keys, or resolved env-var values. Instead they return `auth_summary`:
  ```json
  {
    "auth_type": "bearer",
    "secret_mode": "encrypted_db",
    "key_version": "v1",
    "env_var_name": null,
    "header_name": "Authorization",
    "has_secret": true
  }
  ```

---

## 2. MCP Server Endpoints

### `POST /api/v1/mcp/servers` (Admin only — `201 Created`)

**Request (`MCPServerCreate`)**:
- `name`: `str` (1..128)
- `store_id`: `UUID | None` (optional; if set, must belong to Admin's `organization_id`)
- `description`: `str | None` (max 1000)
- `transport_type`: `"streamable_http"` (future `"stdio"` rejected with `422` / `MCP_UNSUPPORTED_TRANSPORT`)
- `endpoint_url`: `HttpUrl` (required for `streamable_http`; validated against SSRF rules: no embedded credentials, HTTPS required in production, restricted destinations/private IP blocking unless explicitly allowlisted)
- `auth_config`: `MCPAuthConfigInput` (validated matrix):
  - `auth_type`: `"none" | "bearer" | "api_key" | "custom_headers"`
  - `secret_mode`: `"none" | "encrypted_db" | "env_ref"`
  - `secret_value`: `str | None` (required if `secret_mode == "encrypted_db"`, write-only)
  - `env_var_name`: `str | None` (required if `secret_mode == "env_ref"`, must match `^[A-Z][A-Z0-9_]{1,127}$`)
  - `header_name`: `str | None` (required for `"api_key"` / `"custom_headers"`; rejects hop-by-hop/forbidden headers like `Host`, `Content-Length`, `Connection`, `Transfer-Encoding`)
  - **Combination Rules**: `auth_type == "none"` requires `secret_mode == "none"` with no `secret_value`/`env_var_name`; `auth_type in ("bearer", "api_key", "custom_headers")` requires `secret_mode in ("encrypted_db", "env_ref")`.
- `connect_timeout_seconds`: `float = 5.0` (`1.0..30.0`)
- `timeout_seconds`: `float = 15.0` (`1.0..60.0`)
- `max_retries`: `int = 2` (`0..3`)

**Response (`MCPServerRead`)**: Server record with `health_status="pending"`, `is_active=true`, and redacted `auth_summary`.

### `GET /api/v1/mcp/servers` (Admin only — `200 OK`)

Query params: `store_id`, `health_status`, `is_active`, `limit` (default 50), `offset` (default 0). Excludes soft-deleted servers (`deleted_at IS NULL`).

### `GET /api/v1/mcp/servers/{server_id}` (Admin only — `200 OK`)

Returns `MCPServerRead` (404 if not found, soft-deleted, or outside Admin's organization).

### `PATCH /api/v1/mcp/servers/{server_id}` (Admin only — `200 OK`)

**Request (`MCPServerUpdate`)**: Optional `name`, `description`, `endpoint_url` (same SSRF validation), `transport_type` (restricted to implemented transports: `"streamable_http"` only; `"stdio"` rejected with `422` / `MCP_UNSUPPORTED_TRANSPORT`), `auth_config` (same combination validation), `connect_timeout_seconds`, `timeout_seconds`, `max_retries` (`0..3`), `is_active`.
- **Identity-Change Rule**: If `endpoint_url` or `transport_type` changes, resets `health_status="pending"`, deactivates all tools (`is_active=false`), reverts `approved` tools to `pending_approval`, and audits `mcp.server.identity_changed`.
- **Deactivation & Reactivation Rule**: Setting `is_active=false` immediately deactivates all associated tools (`is_active=false`). Reactivating a server (`is_active=true`) restores server `is_active=true` while keeping all tools `is_active=false` until explicitly re-activated by an Administrator. Soft-deleted servers cannot be updated (`404`).

### `DELETE /api/v1/mcp/servers/{server_id}` (Admin only — `200 OK`)

Soft-deletes the server (`deleted_at=now()`, `is_active=false`), immediately deactivates all associated tools, preserves audit/tool history, and returns `MCPServerDeleteResponse(id, deleted_at, deactivated_tools_count)`.

### `POST /api/v1/mcp/servers/{server_id}/validate` (Admin only — `200 OK`)

On-demand connection validation (no scheduled background polling in Feature 003). Connects via `MCPTransport.validate_connection()` using stateless Streamable HTTP (`MCP-Protocol-Version: 2026-07-28`), updates `health_status` (`healthy`, `degraded`, or `unreachable`), `health_message`, `last_validated_at`, `server_capabilities_json`, records audit event, and returns `MCPServerValidationResponse`. Never revokes tool `approval_status` or `is_active` on failure.

### `POST /api/v1/mcp/servers/{server_id}/discover` (Admin only — `200 OK`)

Connects via `MCPTransport.list_tools()` (stateless `2026-07-28` `tools/list`), validates metadata & JSON schemas, computes `schema_hash`, records untrusted `discovered_classification` while defaulting `effective_classification="write"` for new tools, reconciles new/existing/drifted/disappeared/rediscovered tools, updates `last_discovered_at`, records audit event, and returns `MCPDiscoveryResponse(server_id, discovered_count, new_count, drifted_count, invalid_count, unavailable_count, rediscovered_count, tools)`. Never executes any tool and never auto-approves/auto-activates.

---

## 3. MCP Config Sync Endpoint

### `POST /api/v1/mcp/config/sync` (Admin only — `200 OK`)

Triggers `MCPConfigSyncService.sync_from_file()` using `Settings.mcp_servers_config_path` for the Admin's organization scope, returning `MCPConfigSyncResponse(created, updated, unchanged, failed, errors)` (sanitized errors only).

---

## 4. MCP Tool Governance & Catalog Endpoints

### `GET /api/v1/mcp/tools` (Admin or scoped Manager — `200 OK`)

Query params: `server_id`, `store_id`, `approval_status`, `is_active`, `effective_classification`, `healthy_only` (bool), `limit`, `offset`.
- For `Manager`, server-side forces `healthy_only=true`, `approval_status='approved'`, `is_active=true`, `validation_status='valid'`, and filters to `manager.organization_id` + (`store_id IS NULL` or `store_id == manager.store_id`).

### `GET /api/v1/mcp/tools/{tool_id}` (Admin or scoped Manager for active healthy tool — `200 OK`)

Returns `MCPToolRead` (includes `input_schema_json`, `output_schema_json`, `schema_hash`, `discovered_classification`, `effective_classification`, `validation_status`, `approval_status`, `is_active`, `action_policy_json`).

### `POST /api/v1/mcp/tools/{tool_id}/approve` (Admin only — `200 OK`)

**Request (`MCPToolApproveRequest`)**:
- `action_policy`: `MCPActionPolicyInput` (`allowed_roles: list[Literal["Administrator", "Manager"]] = ["Administrator"]`, `require_confirmation: bool = True`, `notes: str | None = None`)
- `effective_classification`: `Literal["read_only", "write"] | None = None` (to set `effective_classification = "read_only"`, Admin must explicitly confirm it here even if the server hinted `readOnlyHint=True`; defaults to existing `effective_classification`, which is `"write"` for newly discovered tools)
- `classification_reason`: `str | None = None` (required if `effective_classification` is set to `"read_only"` or differs from `discovered_classification`)

Transitions `approval_status` to `"approved"` (keeping `is_active=false` until explicitly activated). Rejects (`409 Conflict`) if `validation_status != "valid"` or parent server is soft-deleted.

### `POST /api/v1/mcp/tools/{tool_id}/reject` (Admin only — `200 OK`)

**Request (`MCPToolRejectRequest`)**: `reason: str`. Sets `approval_status="rejected"` and `is_active=false`.

### `PATCH /api/v1/mcp/tools/{tool_id}/classification` (Admin only — `200 OK`)

**Request (`MCPToolClassificationUpdate`)**: `effective_classification: Literal["read_only", "write"]`, `reason: str`.
- If `effective_classification` changes while `approval_status == "approved"`, automatically reverts `approval_status="pending_approval"` and `is_active=false` (`ADR-041`), and records an audit event.

### `POST /api/v1/mcp/tools/{tool_id}/activate` (Admin only — `200 OK`)

Requires `approval_status == "approved"`, `validation_status == "valid"`, and parent server `deleted_at IS NULL`. Sets `is_active = true` and records audit event. Rejects unapproved/rejected/invalid tools with `409 Conflict` (`MCP_TOOL_NOT_APPROVED`).

### `POST /api/v1/mcp/tools/{tool_id}/deactivate` (Admin only — `200 OK`)

Sets `is_active = false` and records audit event.

