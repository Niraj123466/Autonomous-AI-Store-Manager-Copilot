# Phase 0 Research & Planning Decisions: Dynamic MCP Tool Registry

**Feature**: `003-mcp-tool-registry`  
**Date**: 2026-12-17  
**Purpose**: Resolve all planning-level technical decisions before implementation, recording rationale and alternatives considered.

---

## 1. Credential Encryption, Key Versioning, and Rotation (`ADR-038`)

### Decision

- Use authenticated symmetric encryption (`cryptography.fernet.Fernet` / `MultiFernet`, AES-128-CBC + HMAC-SHA256) via a dedicated `CredentialVault` service in `app/services/mcp_credentials.py`.
- Store credentials in PostgreSQL as a structured JSONB envelope (never plaintext):
  ```json
  {
    "auth_type": "bearer" | "api_key" | "custom_headers" | "none",
    "secret_mode": "encrypted_db" | "env_ref" | "none",
    "key_version": "v1",
    "ciphertext": "<fernet-token>",
    "env_var_name": null,
    "header_name": "Authorization",
    "has_secret": true
  }
  ```
  (For `env_ref` mode, `ciphertext` and `key_version` are `null`, and `env_var_name` holds the environment variable name; for `none`, no secret is stored.)
- Configure encryption keys via environment variables:
  - `MCP_CREDENTIALS_ENCRYPTION_KEY` (active primary key, e.g. `v1:<fernet_key>` or bare `<fernet_key>` defaulting to `v1`).
  - `MCP_CREDENTIALS_PREVIOUS_KEYS` (optional comma-separated `v0:<key>,...` for zero-downtime key rotation).
- **Rotation Workflow**:
  - `MultiFernet` decrypts tokens encrypted with either the active key or any listed previous key, and encrypts all new/updated tokens with the active primary key.
  - Provide an idempotent CLI/service operation `rotate-mcp-credentials` (`python -m app.cli rotate-mcp-credentials`) that re-encrypts any non-deleted `mcp_servers` rows whose `key_version` differs from the active key version and records an audit event.
- **Missing Key / Missing Secret Behavior**:
  - If `encrypted_db` is used and `MCP_CREDENTIALS_ENCRYPTION_KEY` (or the matching `key_version`) is missing/invalid, or if `env_ref` is used and the referenced env var is unset/empty, secret resolution raises a typed `MissingSecretError` (`code="MCP_SECRET_UNAVAILABLE"`).
  - Connection validation / discovery catches `MissingSecretError`, sets `health_status = "degraded"`, records an audit event (`outcome="failure"`), and returns a sanitized diagnostic without exposing secret values or env-var contents.

### Rationale

- `Fernet`/`MultiFernet` is standard, battle-tested authenticated encryption in Python's `cryptography` library, avoids custom crypto pitfalls, and natively supports multi-key rotation without downtime.
- Storing `key_version` alongside `ciphertext` enables deterministic key-rotation auditing and batch re-encryption.

### Alternatives Considered

1. **HashiCorp Vault / Cloud KMS**: Deferred; introduces external infrastructure dependency forbidden for initial demo scope ("Do not unnecessarily introduce another database, framework, or infrastructure dependency").
2. **Single static key without versioning**: Rejected because rotating a compromised key would immediately break all existing encrypted server credentials without a migration path.

---

## 2. Config-Based Registration & Sync Trigger Mechanism (`INT-02`)

### Decision

- Support declarative JSON or YAML configuration at `MCP_SERVERS_CONFIG_PATH` (configured via `Settings.mcp_servers_config_path`, optional `str | None = None`).
- **Scope Resolution**: Each config entry specifies `organization_code` (required) and optional `store_code` (`null` = organization-wide). `MCPConfigSyncService` resolves `organization_code` -> `organizations.id` and `store_code` -> `stores.id` (verifying `stores.organization_id == organization_id`).
- **Invalid Scope / Malformed Config Handling**: If `organization_code` is unknown, `store_code` does not exist in that organization, URL/SSRF validation fails, or an entry is malformed, the service rejects that entry with a sanitized diagnostic (`MCP_CONFIG_INVALID_SCOPE` / `MCP_CONFIG_INVALID_ENTRY`), records an `audit_logs` failure event, and continues processing remaining valid entries without crashing startup or mutating unrelated records.
- **Sync Identity**: Each config entry is uniquely identified within its resolved scope by `(organization_id, store_id, config_key)` where `config_key` defaults to `name` if omitted. In `mcp_servers`, store `config_key` + `registration_source` (`"config"` or `"api"`).
- **Trigger Mechanisms** (all calling the same idempotent `MCPConfigSyncService.sync_from_file()`):
  1. **CLI**: `python -m app.cli sync-mcp-config` (for deployment pipelines/operators).
  2. **Admin API**: `POST /api/v1/mcp/config/sync` (Administrator-only, for runtime reload).
  3. **Optional Startup Sync**: If `MCP_SYNC_ON_STARTUP=true` and `MCP_SERVERS_CONFIG_PATH` is set, run best-effort sync during FastAPI lifespan startup; log/audit errors safely without crashing the app if an individual entry is invalid.
- **Idempotency & Governance Preservation**:
  - Match existing non-deleted server by `(organization_id, store_id, config_key)` (or `name`). Soft-deleted servers (`deleted_at IS NOT NULL`) are never resurrected by config sync.
  - Update only declarative transport/connection fields (`endpoint_url`, `transport_type`, `auth_config` env_ref, `connect_timeout_seconds`, `timeout_seconds`, `max_retries`, `description`).
  - Never overwrite manual Administrator `is_active`, `deleted_at`, or any tool's `approval_status`, `is_active`, `effective_classification` override, or `action_policy`.
  - If `endpoint_url` or `transport_type` changed on an existing server, trigger the mandatory **Identity-Change Trust Reset** (`health_status = "pending"`, all tools `is_active = false`, `approved` tools reverted to `pending_approval`).

### Rationale

- Providing a single `MCPConfigSyncService` invoked by CLI, Admin API, and optional startup hook covers both automated deployments and manual operator reloads without duplicating logic.

### Alternatives Considered

1. **Startup-only sync**: Rejected because operators would have to restart the backend container to pick up config changes.
2. **File-watcher daemon**: Rejected as unnecessary complexity and error-prone in containerized/Kubernetes deployments.

---

## 3. Streamable HTTP Transport (`2026-07-28`), SSRF Security & Timeout/Retry Defaults (`INT-03`, `ADR-024`)

### Decision

- **Transport Abstraction**: Define `MCPTransport` (ABC/Protocol) in `app/adapters/mcp/base.py`:
  - `validate_connection(config: MCPConnectionParams) -> MCPServerCapabilities`
  - `list_tools(config: MCPConnectionParams) -> list[MCPDiscoveredToolRaw]`
- **Stateless Streamable HTTP (`2026-07-28`)**: Implement `StreamableHttpMCPTransport` in `app/adapters/mcp/streamable_http.py` using synchronous `httpx.Client` (`follow_redirects=False` to block unsafe redirects):
  - Targets **MCP specification version `2026-07-28`** using the **stateless HTTP request model** (no obsolete `notifications/initialized` or stateful `Mcp-Session-Id` handshake required by default).
  - Every outbound request sends HTTP `POST` to `endpoint_url` with headers:
    - `Content-Type: application/json`
    - `Accept: application/json, text/event-stream`
    - `MCP-Protocol-Version: 2026-07-28`
    - Optional auth header (`Authorization: Bearer ...` / `X-API-Key` / custom header).
  - **`validate_connection`**: Sends a stateless JSON-RPC 2.0 `initialize` request (`protocolVersion: "2026-07-28"`, `capabilities: {}`, `clientInfo: {name, version}`), verifies HTTP 2xx and a valid `InitializeResult` (`protocolVersion`, `capabilities`, `serverInfo`), and stores sanitized capability metadata. On-demand only—scheduled/periodic background health polling is **not** included in Feature 003.
  - **`list_tools`**: Sends stateless JSON-RPC 2.0 `tools/list` `POST` requests (supporting cursor pagination up to 20 pages / 500 tools max), parsing either `application/json` or `text/event-stream` (SSE `data:` JSON-RPC result frames).
- **Transport Factory**: `get_mcp_transport(transport_type: str) -> MCPTransport` supports `"streamable_http"` only in Feature 003 and raises `UnsupportedTransportError` for `"stdio"` (preserving the extension boundary for future `StdioMCPTransport`).
- **SSRF & Outbound Connection Security** (`app/services/mcp_url_validator.py`, applied identically to API registration/update and config sync, plus runtime DNS pinning):
  - **Scheme**: Require `https://` when `APP_ENV == "production"`; allow `http://` or `https://` in `development`/`demo`/`test`.
  - **Embedded Credentials**: Reject URLs containing `username` or `password` (`user:pass@host`).
  - **Redirects**: Strictly disabled (`follow_redirects=False`).
  - **Destination & DNS Rebinding Protection**: Resolve hostname via DNS prior to connection; reject loopback (`127.0.0.0/8`, `::1`), link-local / cloud metadata (`169.254.0.0/16`, `fe80::/10`), multicast, and unspecified (`0.0.0.0`, `::`) addresses by default. Private RFC1918/ULA ranges (`10.0.0.0/8`, `172.16.0.0/12`, `192.168.0.0/16`, `fc00::/7`) are blocked unless the host/CIDR matches an explicit allowlist (`MCP_ALLOWED_HOSTS` / `MCP_ALLOWED_CIDRS`) or `MCP_ALLOW_PRIVATE_NETWORKS=true` (enabling legitimate internal Kubernetes services such as `*.svc.cluster.local`). Validate/pin the resolved IP at connection time to mitigate DNS rebinding.
- **Default Bounds & Retry Policy**:
  - `connect_timeout_seconds`: default `5.0` (range `1.0..30.0`)
  - `timeout_seconds` (read timeout): default `15.0` (range `1.0..60.0`)
  - `max_retries`: default `2` (standardized `0..3` everywhere), applied **only** to transient network/timeout/502/503/504 errors on idempotent `initialize` and `tools/list` calls (never on 401/403/4xx).
  - `max_response_bytes`: `2_097_152` (2 MiB) cap per HTTP response.

### Rationale

- Synchronous `httpx.Client` aligns seamlessly with Features 001/002's synchronous SQLAlchemy `Session` and FastAPI dependency injection (`get_db`), avoiding async/sync session-bridging bugs while keeping `httpx.MockTransport` trivial to use for deterministic unit/integration tests.

### Alternatives Considered

1. **Official `mcp` Python SDK async client**: Heavy async/anyio lifecycle coupling with sync SQLAlchemy sessions; can be wrapped behind `MCPTransport` later if needed, whereas a clean `httpx`-based Streamable HTTP client gives us exact control over timeouts, byte limits, secret redaction, and `MockTransport` testing.

---

## 4. JSON Schema & Metadata Validation (`INT-01`, `INT-04`)

### Decision

- Use `jsonschema` (`Draft202012Validator.check_schema` / Draft-07 fallback) in `app/services/mcp_schema_validator.py`:
  - Validate that `tool.name` is non-empty, matches `^[a-zA-Z0-9_.:-]{1,128}$`, and has no duplicate names within the same server discovery batch.
  - Truncate/bound `description` (max 4,000 chars) and strip control characters; treat strictly as untrusted data.
  - Validate `input_schema` is a JSON object (`type: "object"` or valid JSON Schema) using `check_schema`, and enforce bounded schema size (e.g., max 64 KB serialized JSON, max nesting depth 16).
  - Validate optional `output_schema` if present using the same validator.
  - Compute `schema_hash = sha256(canonical_json(input_schema, output_schema))` for deterministic drift detection on re-discovery.
- **Effect Classification Governance (Untrusted Hints + Default-Deny)**:
  - External MCP `annotations` (`readOnlyHint`, `destructiveHint`) are treated strictly as **untrusted hints**:
    - `discovered_classification` records `"read_only"` if `readOnlyHint is True` and `destructiveHint is not True`, otherwise `"write"`.
    - `effective_classification` **always initializes to `"write"` (default-deny)** on discovery—an external server can never establish `read_only` trust merely by declaring `readOnlyHint: true`.
    - Marking `effective_classification = "read_only"` requires explicit Administrator confirmation during approval (or via classification update, which triggers re-approval if already approved).

### Rationale

- Canonical SHA-256 hashing of normalized JSON schemas guarantees any parameter addition, removal, or type change triggers immediate drift detection (`pending_approval` + `inactive`).

---

## 5. Reuse of Feature 001 & 002 Infrastructure

- **Database & Migrations**: SQLAlchemy 2.0 `Base` (`app.db.base.Base`) + Alembic migration (`003_mcp_tool_registry.py`).
- **Auth, RBAC & Scope**: `app.core.deps.get_current_context`, `require_admin`, and org/store scope checks.
- **Audit Logging**: `app.services.audit_service.record_event` (extending `_SENSITIVE_KEY_FRAGMENTS` with `"api_key"`, `"bearer"`, `"credential"`, `"ciphertext"`, `"encryption_key"`, `"header"`).
- **Error Handling**: Domain exception hierarchy `MCPRegistryError` (following `SimulatedSystemError` pattern in `app/adapters/exceptions.py`) registered in `app/main.py` to return consistent `ErrorResponse` JSON without leaking internals.

