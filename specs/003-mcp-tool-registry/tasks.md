---

description: "Actionable, dependency-ordered task list for Feature 003 — Dynamic MCP Tool Registry"
---

# Tasks: Dynamic MCP Tool Registry

**Input**: Design documents from `/specs/003-mcp-tool-registry/`  
**Prerequisites**: `plan.md`, `spec.md`, `research.md`, `data-model.md`, `contracts/mcp-registry-api.md`, `quickstart.md`

**Tests**: Included per Constitution Principle X (`pytest` unit and integration tests using deterministic `httpx.MockTransport` mock Streamable HTTP MCP servers).

**Organization**: Tasks are grouped by user story (`US1`–`US5` from `spec.md`) so each increment can be implemented and tested independently.

## Format: `[ID] [P?] [Story] Description`

- **[P]**: Can run in parallel (different files, no dependencies on incomplete tasks)
- **[Story]**: User story label (`[US1]`–`[US5]`) for user story phases only
- Exact file paths are relative to the repository root (`backend/...`)

---

## Phase 1: Setup (Shared Configuration & Dependencies)

**Purpose**: Add Feature 003 runtime dependencies, configuration settings, and secret-redaction updates.

- [X] T001 Add runtime dependencies (`httpx`, `cryptography`, `jsonschema`, `PyYAML`, `types-PyYAML`, `types-jsonschema`) in `backend/pyproject.toml`
- [X] T002 [P] Add MCP settings (`mcp_credentials_encryption_key`, `mcp_credentials_previous_keys`, `mcp_servers_config_path`, `mcp_sync_on_startup`, `mcp_allowed_hosts`, `mcp_allowed_cidrs`, `mcp_allow_private_networks`) in `backend/src/app/core/config.py` and document them in `backend/.env.example`
- [X] T003 [P] Extend `_SENSITIVE_KEY_FRAGMENTS` (`api_key`, `bearer`, `credential`, `ciphertext`, `encryption_key`, `header`) in `backend/src/app/services/audit_service.py`

---

## Phase 2: Foundational (Blocking Prerequisites)

**Purpose**: Core database schema, migration, repositories, security primitives, and stateless Streamable HTTP (`2026-07-28`) transport required before any user story.

**⚠️ CRITICAL**: No user story work can begin until this phase is complete.

- [X] T004 Create `MCPServer` ORM model citing `data-model.md#MCPServer.organization_id`, `MCPServer.store_id`, `MCPServer.name`, `MCPServer.config_key`, `MCPServer.description`, `MCPServer.transport_type`, `MCPServer.endpoint_url`, `MCPServer.auth_config_json`, `MCPServer.timeout_seconds`, `MCPServer.connect_timeout_seconds`, `MCPServer.max_retries`, `MCPServer.registration_source`, `MCPServer.health_status`, `MCPServer.health_message`, `MCPServer.is_active`, `MCPServer.last_validated_at`, `MCPServer.last_discovered_at`, `MCPServer.server_capabilities_json`, `MCPServer.created_by_user_id`, `MCPServer.deleted_at` and composite FK `fk_mcp_servers_org_store` + partial unique indexes in `backend/src/app/models/mcp_server.py`
- [X] T005 [P] Create `MCPTool` ORM model citing `data-model.md#MCPTool.server_id`, `MCPTool.organization_id`, `MCPTool.store_id`, `MCPTool.name`, `MCPTool.description`, `MCPTool.input_schema_json`, `MCPTool.output_schema_json`, `MCPTool.schema_hash`, `MCPTool.discovered_classification`, `MCPTool.effective_classification`, `MCPTool.classification_override_reason`, `MCPTool.validation_status`, `MCPTool.validation_error`, `MCPTool.approval_status`, `MCPTool.is_active`, `MCPTool.action_policy_json`, `MCPTool.approved_by_user_id`, `MCPTool.approved_at`, `MCPTool.last_discovered_at` and composite FKs `fk_mcp_tools_server_org` / `fk_mcp_tools_server_org_store` in `backend/src/app/models/mcp_tool.py`
- [X] T006 Export `MCPServer` and `MCPTool` in `backend/src/app/models/__init__.py` and create Alembic migration (including `uq_mcp_servers_org_store_*` partial unique indexes and `fk_mcp_servers_org_store`, `fk_mcp_tools_server_org`, `fk_mcp_tools_server_org_store` composite FKs per `data-model.md`) in `backend/alembic/versions/003_mcp_tool_registry.py`
- [X] T007 [P] Implement `MCPRegistryError` hierarchy (`MCPValidationError`, `MCPNotFoundError`, `MCPConflictError`, `MCPForbiddenError`, `MissingSecretError`, `UnsupportedTransportError`, `MCPConnectionError`) and register global handler in `backend/src/app/adapters/exceptions.py` and `backend/src/app/main.py`
- [X] T008 [P] Implement `MCPServerRepository` (create, get non-deleted by ID/org, list with filters, soft-delete, config-key lookup) in `backend/src/app/repositories/mcp_server_repository.py`
- [X] T009 [P] Implement `MCPToolRepository` (get by ID/org, list with filters, upsert by `(server_id, name)`, bulk deactivate by server, healthy active catalog query) in `backend/src/app/repositories/mcp_tool_repository.py`
- [X] T010 [P] Implement `CredentialVault` (`MultiFernet` encryption/decryption with `key_version`, `env_ref` resolution, auth/secret-mode matrix validation, key rotation helper, and `MissingSecretError`) in `backend/src/app/services/mcp_credentials.py`
- [X] T011 [P] Implement `MCPUrlValidator` (SSRF validation: HTTPS in production, embedded-credential rejection, DNS resolution + loopback/metadata/private-IP blocking, `MCP_ALLOWED_HOSTS`/`MCP_ALLOWED_CIDRS`/`MCP_ALLOW_PRIVATE_NETWORKS` allowlist, connection-time IP pinning) in `backend/src/app/services/mcp_url_validator.py`
- [X] T012 [P] Implement `MCPSchemaValidator` (tool name regex, untrusted description 4000-char sanitization, `jsonschema` validation, 64KB/depth-16 bounds, canonical SHA-256 `schema_hash`, untrusted `discovered_classification` hint extraction) in `backend/src/app/services/mcp_schema_validator.py`
- [X] T013 [P] Implement `MCPTransport` ABC and `get_mcp_transport` factory (raising `UnsupportedTransportError` for `stdio`) in `backend/src/app/adapters/mcp/base.py` and `backend/src/app/adapters/mcp/__init__.py`
- [X] T014 Implement stateless `StreamableHttpMCPTransport` targeting MCP `2026-07-28` (`POST` with `MCP-Protocol-Version: 2026-07-28`, `follow_redirects=False`, JSON + SSE `data:` parsing, bounded `2 MiB` response cap, `connect_timeout_seconds`/`timeout_seconds`/`max_retries` 0..3) in `backend/src/app/adapters/mcp/streamable_http.py` (depends on T011, T013)
- [X] T015 [P] Unit tests for `CredentialVault`, `MCPUrlValidator` (SSRF/DNS/HTTPS), `MCPSchemaValidator`, and `StreamableHttpMCPTransport` (`2026-07-28` JSON/SSE/timeout/retry via `httpx.MockTransport`) in `backend/tests/unit/test_mcp_credentials.py`, `backend/tests/unit/test_mcp_url_validator.py`, `backend/tests/unit/test_mcp_schema_validator.py`, and `backend/tests/unit/test_mcp_transport_http.py`

**Checkpoint**: Foundation ready — user story implementation can now begin.

---

## Phase 3: User Story 1 - Administrator Registers and Validates a Remote MCP Server (Priority: P1) 🎯 MVP

**Goal**: Administrators can register, list, inspect, update, and validate remote Streamable HTTP MCP servers via API and declarative JSON/YAML config sync without exposing secrets.

**Independent Test**: Authenticate as Administrator, register a mock Streamable HTTP (`2026-07-28`) server via API and via `sync-mcp-config`, validate connection (healthy, 401 degraded, timeout unreachable, missing secret), and confirm redacted `auth_summary` and `audit_logs`.

### Tests for User Story 1

- [X] T016 [P] [US1] Integration tests for server registration, update, validation, secret redaction, SSRF rejection, and audit logging in `backend/tests/integration/test_mcp_server_lifecycle.py`
- [X] T017 [P] [US1] Integration tests for idempotent JSON/YAML config sync (`organization_code`/`store_code` resolution, invalid scope rejection, preserving Admin governance) in `backend/tests/integration/test_mcp_config_sync.py`

### Implementation for User Story 1

- [X] T018 [P] [US1] Create Pydantic schemas (`MCPAuthConfigInput`, `MCPAuthSummary`, `MCPServerCreate`, `MCPServerUpdate`, `MCPServerRead`, `MCPServerValidationResponse`, `MCPConfigSyncResponse`) citing `data-model.md#MCPServer.name`, `MCPServer.transport_type`, `MCPServer.endpoint_url`, `MCPServer.timeout_seconds`, `MCPServer.connect_timeout_seconds`, `MCPServer.max_retries`, `MCPServer.health_status`, `MCPServer.is_active` in `backend/src/app/schemas/mcp.py`
- [X] T019 [US1] Implement `MCPServerService` methods (`register_server`, `list_servers`, `get_server`, `update_server` with `endpoint_url`/`transport_type` identity-change reset, `validate_connection` updating `health_status` without revoking approvals) in `backend/src/app/services/mcp_server_service.py` (depends on T008, T010, T011, T014)
- [X] T020 [US1] Implement `MCPConfigSyncService` (JSON/YAML loader from `mcp_servers_config_path`, `organization_code`/`store_code` lookup, SSRF validation, idempotent upsert preserving manual Admin decisions, audit logging) in `backend/src/app/services/mcp_config_sync_service.py` (depends on T019)
- [X] T021 [US1] Implement server CRUD, `POST /servers/{server_id}/validate`, and `POST /config/sync` endpoints in `backend/src/app/api/v1/mcp.py` and mount router in `backend/src/app/api/router.py` (depends on T018, T019, T020)
- [X] T022 [US1] Add `sync-mcp-config` CLI command in `backend/src/app/cli.py` and optional startup sync hook in `backend/src/app/main.py` (depends on T020)

**Checkpoint**: User Story 1 functional and independently testable.

---

## Phase 4: User Story 2 - Administrator Discovers and Inspects MCP Tools Without Auto-Activating Them (Priority: P1)

**Goal**: Administrators trigger tool discovery on a registered server; valid tools persist as `pending_approval`, `is_active=false`, and `effective_classification='write'` (default-deny), malformed tools are flagged `invalid_schema`, schema drift reverts approvals, and zero tools are executed.

**Independent Test**: Run discovery against a mock server advertising `readOnlyHint: true`, write tools, and a malformed-schema tool; verify default-deny states, untrusted metadata handling, schema drift reset, and disappeared/rediscovered tool reconciliation.

### Tests for User Story 2

- [X] T023 [P] [US2] Integration tests for tool discovery, zero auto-activation, malformed schema isolation, untrusted `readOnlyHint` default-deny, schema drift reset, and disappeared/rediscovered tool handling in `backend/tests/integration/test_mcp_tool_discovery.py`

### Implementation for User Story 2

- [X] T024 [P] [US2] Add discovery & tool inspection Pydantic schemas (`MCPToolRead`, `MCPDiscoveryResponse`) citing `data-model.md#MCPTool.name`, `MCPTool.description`, `MCPTool.input_schema_json`, `MCPTool.output_schema_json`, `MCPTool.schema_hash`, `MCPTool.discovered_classification`, `MCPTool.effective_classification`, `MCPTool.validation_status`, `MCPTool.approval_status`, `MCPTool.is_active` in `backend/src/app/schemas/mcp.py`
- [X] T025 [US2] Implement `discover_tools` reconciliation in `backend/src/app/services/mcp_server_service.py` (stateless `tools/list`, schema validation, `effective_classification='write'` default-deny, drift detection reverting `approved` -> `pending_approval` + `is_active=false`, disappeared -> `unavailable` + `is_active=false`, rediscovered -> `valid` + `is_active=false`, audit logging) (depends on T009, T012, T014, T019)
- [X] T026 [US2] Add `POST /api/v1/mcp/servers/{server_id}/discover` endpoint in `backend/src/app/api/v1/mcp.py` (depends on T024, T025)

**Checkpoint**: User Stories 1 and 2 functional and independently testable.

---

## Phase 5: User Story 3 - Administrator Approves, Configures Policy, and Activates/Deactivates Tools (Priority: P1)

**Goal**: Administrators review discovered tools, explicitly confirm `read_only` classification if applicable, approve/reject with `action_policy`, and separately activate/deactivate tools; only `approved` + `active` + `valid` tools on `healthy`, `active`, non-deleted servers appear in the healthy active catalog.

**Independent Test**: Verify activating `pending_approval` tool fails (`409`), approve with explicit `read_only` confirmation or `write` policy, activate separately, verify catalog query, and test classification override re-approval reset.

### Tests for User Story 3

- [X] T027 [P] [US3] Integration tests for separated approval/activation, explicit `read_only` confirmation, classification override re-approval reset (`ADR-041`), `allowed_roles` validation, and healthy active catalog filtering in `backend/tests/integration/test_mcp_tool_governance.py`

### Implementation for User Story 3

- [X] T028 [P] [US3] Add tool governance Pydantic schemas (`MCPActionPolicyInput` with `Literal["Administrator", "Manager"]`, `MCPToolApproveRequest`, `MCPToolRejectRequest`, `MCPToolClassificationUpdate`) in `backend/src/app/schemas/mcp.py`
- [X] T029 [US3] Implement `MCPToolService` (`list_tools`, `get_tool`, `approve_tool`, `reject_tool`, `update_classification` with re-approval reset, `activate_tool`, `deactivate_tool`, `list_healthy_active_tools`) with audit logging in `backend/src/app/services/mcp_tool_service.py` (depends on T009, T028)
- [X] T030 [US3] Add `GET /tools`, `GET /tools/{tool_id}`, `POST /tools/{tool_id}/approve`, `POST /tools/{tool_id}/reject`, `PATCH /tools/{tool_id}/classification`, `POST /tools/{tool_id}/activate`, and `POST /tools/{tool_id}/deactivate` endpoints in `backend/src/app/api/v1/mcp.py` (depends on T029)

**Checkpoint**: User Stories 1, 2, and 3 functional and independently testable.

---

## Phase 6: User Story 4 - Role-Based Authorization and Organization/Store Isolation (Priority: P1)

**Goal**: Only Administrators can mutate MCP servers/tools; Managers can only inspect healthy active tools within their assigned organization and store scope; cross-org and cross-store access is denied server-side and audited.

**Independent Test**: Run multi-org, multi-store integration tests with an Administrator and two Managers in separate stores/orgs, verifying 403 + audit denial on Manager mutations and cross-scope reads.

### Tests for User Story 4

- [X] T031 [P] [US4] Integration tests for Manager governance denial (403 + audit), Manager scoped active-only tool visibility, and cross-organization/cross-store isolation in `backend/tests/integration/test_mcp_rbac_isolation.py`

### Implementation for User Story 4

- [X] T032 [US4] Enforce `require_admin` on all governance endpoints, Manager active-healthy-only scope filtering in `MCPToolService.list_tools`/`get_tool`, and audit denial logging in `backend/src/app/api/v1/mcp.py` and `backend/src/app/services/mcp_tool_service.py` (depends on T021, T026, T030)

**Checkpoint**: All P1 user stories (US1–US4) functional and security-verified.

---

## Phase 7: User Story 5 - Server Health Monitoring, Failure Handling, and Lifecycle Removal (Priority: P2)

**Goal**: Unreachable/degraded servers are excluded from the healthy active catalog without revoking approval/activation and recover automatically when `health_status` returns to `healthy`; server deactivation/reactivation preserves tool `is_active=false`; soft-delete preserves audit/tool history; `rotate-mcp-credentials` rotates encrypted DB secrets.

**Independent Test**: Simulate server outage -> exclusion -> recovery -> automatic catalog restoration; test server deactivation/reactivation; test soft deletion; test `rotate-mcp-credentials` CLI with `MultiFernet`.

### Tests for User Story 5

- [X] T033 [P] [US5] Integration tests for health decoupling & auto-recovery, server deactivation/reactivation, soft-delete cascade + re-registration, and `rotate-mcp-credentials` key rotation in `backend/tests/integration/test_mcp_resilience_lifecycle.py`

### Implementation for User Story 5

- [X] T034 [US5] Implement `soft_delete_server` (setting `deleted_at` + `is_active=false` and cascading tool deactivation) and server deactivation/reactivation tool-state preservation in `backend/src/app/services/mcp_server_service.py` (depends on T019)
- [X] T035 [US5] Add `DELETE /api/v1/mcp/servers/{server_id}` endpoint (`MCPServerDeleteResponse`) in `backend/src/app/api/v1/mcp.py` (depends on T034)
- [X] T036 [US5] Add `rotate-mcp-credentials` CLI command in `backend/src/app/cli.py` (depends on T010)

**Checkpoint**: All user stories (US1–US5) complete and independently testable.

---

## Phase 8: Polish & Cross-Cutting Concerns

**Purpose**: Static checks, full test verification, and documentation synchronization.

- [X] T037 Run `ruff check` and `mypy --strict` across `backend/src` and `backend/tests`, fixing any type or lint issues
- [X] T038 Run full `pytest` suite (`tests/unit/test_mcp_*.py` and `tests/integration/test_mcp_*.py` plus existing Feature 001/002 regression tests) and verify `quickstart.md` scenarios
- [X] T039 [P] Update `docs/requirements/REQUIREMENTS_TRACEABILITY.md` with Feature 003 evidence links upon implementation completion

---

## Dependencies & Execution Order

- **Setup (Phase 1)** → **Foundational (Phase 2)** (BLOCKS all user stories)
- **User Stories**:
  - `US1` (P1) starts after Phase 2
  - `US2` (P1) depends on `US1` server model/service
  - `US3` (P1) depends on `US2` discovered tools
  - `US4` (P1) verifies/hardens RBAC & scope across `US1`–`US3`
  - `US5` (P2) extends `US1`/`US3` lifecycle & credential rotation
- **Polish (Phase 8)** runs after all stories complete.

### Parallel Opportunities

- Phase 1: `T002`, `T003` in parallel after `T001`.
- Phase 2: `T005`, `T007`–`T013`, and `T015` (unit tests) can run in parallel across separate files once `T004` is defined.
- Within each User Story: test tasks (`[P]`) and Pydantic schema tasks (`[P]`) can run in parallel before service/endpoint wiring.

---

## Implementation Strategy

### MVP First (User Story 1 Only)

1. Complete Phase 1 (Setup) + Phase 2 (Foundational).
2. Complete Phase 3 (`US1` — Server registration, SSRF protection, secret vault, stateless `2026-07-28` connection validation, config sync).
3. Validate `US1` independently before proceeding to `US2`–`US5`.

---

## Phase 9: Convergence

- [X] T040 Harden stateless MCP `2026-07-28` protocol compliance in `backend/src/app/adapters/mcp/streamable_http.py` and `backend/tests/unit/test_mcp_transport_http.py` (send `Mcp-Method` header and `_meta` params metadata, enforce `protocolVersion == "2026-07-28"`, validate `jsonrpc == "2.0"` and `id == req_id` across JSON and SSE responses without mismatched-ID fallback, guard against repeated `nextCursor` loops, and add unit tests for pagination, headers, `_meta`, version mismatch, and ID mismatch) per `FR-002`, `FR-004`, `FR-005`, `plan.md` (`partial`)
- [X] T041 Enforce connection-time IP pinning using `MCPConnectionParams.pinned_ips` in `backend/src/app/adapters/mcp/streamable_http.py` (with `Host` header / TLS SNI preservation and unit test coverage in `backend/tests/unit/test_mcp_transport_http.py`) to eliminate the TOCTOU DNS-rebinding window per `SR-006`, `plan.md` (`partial`)

