# Feature Specification: Dynamic MCP Tool Registry

**Feature Branch**: `003-mcp-tool-registry`

**Created**: 2026-12-16

**Status**: Draft

**Traceability Mapping**: `INT-01`, `INT-02`, `INT-03`, `INT-04`, `INT-05`, `SEC-02` (untrusted metadata/output treatment), `SEC-03`, `SEC-04`, `SEC-05` (per `docs/requirements/REQUIREMENTS_TRACEABILITY.md`)

**Input**: User description: "Feature 003 — Dynamic MCP Tool Registry: Allow Administrators to register external MCP servers (Streamable HTTP initially, extensible to STDIO), validate connections, dynamically discover and validate tool metadata and input schemas, review/approve tools, and activate or deactivate them with default-deny security for write/state-changing tools, org/store isolation, and full auditability."

---

## Clarifications

### Session 2026-12-16

- Q: How should MCP server authentication credentials (Bearer tokens, API keys, sensitive headers) be stored and resolved? → A: Support both encrypted credentials stored in PostgreSQL (encrypted with an application-configured key) and environment-variable secret references; never store or expose plaintext credentials. Missing encryption key or missing referenced env var must fail safely with a sanitized error without crashing or leaking secrets.
- Q: When an active MCP server becomes unreachable or fails a health check, what happens to its approval and activation state? → A: Keep Administrator activation (`is_active`) and approval (`approval_status`) separate from server health (`health_status`, standardized to `pending`, `healthy`, `degraded`, `unreachable`). A `degraded` or `unreachable` server must NOT automatically revoke approval or Administrator activation; instead, exclude non-`healthy` servers and their tools from the healthy active-tool catalog, and automatically restore catalog availability once `health_status` returns to `healthy` (provided approval and activation remain valid).
- Q: How should configuration-based MCP server registration (`INT-02`) work? → A: Support declarative JSON or YAML configuration at a file path configured via an environment variable, resolving secrets exclusively via environment-variable references. Configuration synchronization must be idempotent and must NOT overwrite manual Administrator approval, rejection, activation, or deactivation decisions.
- Q: Should Administrators be able to override a discovered tool's read/write effect classification, and what happens if classification changes? → A: Yes, Administrators may override the discovered effect classification (`read_only` vs. `write`) with an audit record; however, any change to a tool's effective classification after approval (whether via Administrator reclassification or re-discovery drift) MUST automatically revert the tool to `pending_approval` and `inactive` (requiring re-approval).
- Q: How should MCP server removal behave with respect to audit history and historical tool records? → A: Use soft deletion/deactivation (`deleted_at` / inactive state) rather than hard-deleting database rows, preserving audit logs and historical tool records while immediately excluding the server and its tools from active catalogs and normal listings.

---

## Problem Statement

The Autonomous AI Store Manager must coordinate store operations across external and simulated systems without hardcoding every integration into the core agent or backend codebase. Without a centralized, governed registry, adding a new external Model Context Protocol (MCP) server would require code changes, and newly exposed tools—especially write or state-changing tools—could be invoked without Administrator review, schema validation, or scope boundaries.

Feature 003 introduces a **Dynamic MCP Tool Registry** that decouples server registration and tool discovery from tool authorization and activation. It gives Administrators a controlled, auditable lifecycle to onboard remote MCP servers, inspect discovered tools and their schemas, enforce default-deny policies on write-capable tools, and manage active tool availability for downstream AI workflows.

---

## Goals & Non-Goals

### Goals

1. **Dynamic Server Onboarding (`INT-02`, `INT-03`)**: Enable Administrators to register, configure, update, validate, and remove remote MCP servers using Streamable HTTP transport, via both API/dashboard workflows and configuration-based setup.
2. **Extensible Transport Abstraction (`INT-03`, `ADR-024`)**: Define a modular transport boundary so future STDIO-based MCP servers can be supported without redesigning the registry or authorization model.
3. **Separated Discovery & Authorization Lifecycle (`INT-04`, `ADR-025`)**: Strictly separate tool discovery from tool approval and activation (`register -> validate connection -> discover tools -> validate metadata & schemas -> Administrator review/approve -> configure policy -> activate -> monitor/deactivate`).
4. **Default-Deny Security (`INT-05`, `SEC-03`)**: Ensure newly discovered tools—and especially write or state-changing tools—are denied and inactive by default until explicitly approved, assigned an action policy, and activated by an Administrator.
5. **Untrusted Input & Secret Protection (`SEC-02`, `SEC-05`)**: Treat all MCP server metadata, tool descriptions, and schemas as untrusted input, and ensure server credentials, tokens, and secrets are never exposed in API responses, logs, or audit records.
6. **Multi-Tenant Scope & Auditability (`SEC-04`, `SEC-05`)**: Enforce organization and store isolation for MCP servers and tools, and record append-only audit events for every lifecycle action.

### Non-Goals

- **STDIO Transport Runtime Implementation**: Supporting local STDIO-spawned MCP servers at runtime is out of scope for Feature 003 (only the transport abstraction boundary is required).
- **LLM / Copilot Tool Invocation & LangGraph Orchestration**: Routing natural-language prompts to active MCP tools is deferred to Feature 004 (`004-conversational-copilot`), Feature 005 (`005-proactive-monitoring`), and Feature 006 (`006-autonomous-execution`). Feature 003 MUST NOT execute discovered tools merely because they were discovered.
- **Supervisor Dashboard Frontend UI**: Building the React/TypeScript management screens is deferred to Feature 007 (`007-supervisor-dashboard`); Feature 003 delivers the backend registry, persistence, services, and versioned API contracts.
- **Replacing Feature 001 or 002 Foundations**: Recreating authentication, RBAC, audit logging, or simulated system adapters is out of scope; Feature 003 reuses existing Feature 001/002 infrastructure.

---

## Scope Boundaries

### Included in This Feature

- Persistent MCP server registry (server metadata, transport type, endpoint URL, encrypted/referenced auth configuration, organization/store scope, connection health status, timeout/retry settings).
- Configuration-based MCP server registration loader (idempotent startup/CLI/config sync) alongside administrative API registration (`INT-02`).
- Streamable HTTP MCP client and extensible transport abstraction (`INT-03`).
- Connection validation (connectivity check, authentication handshake, capability check, bounded timeout, safe failure reporting).
- Dynamic tool discovery and schema/metadata validation (`INT-01`, `INT-04`).
- Persistent MCP tool registry capturing stable tool ID, server reference, tool name, untrusted description, input schema, optional output schema, read/write/effect classification, approval state, activation state, action policy/permission metadata, and timeout/retry overrides.
- Explicit Administrator workflows for tool inspection, approval/rejection, policy assignment, activation, deactivation, and server/tool removal.
- Strict server-side RBAC (Administrator-only management; Managers blocked from registration, approval, and activation) and organization/store isolation (`SEC-03`, `SEC-04`).
- Append-only audit logging for registration, connection validation, discovery, approval, rejection, activation, deactivation, and removal (`SEC-05`).

### Excluded from This Feature

- Runtime execution of discovered MCP tools against business workflows or autonomous agents.
- STDIO subprocess management.
- Excluded assignment monitoring (`02–04, 06, 08`) and execution (`14–21, 23–29`) activities.

---

## User Scenarios & Testing *(mandatory)*

### User Story 1 - Administrator Registers and Validates a Remote MCP Server (Priority: P1)

An Administrator registers an external remote MCP server (using Streamable HTTP) either through the management API or via declarative configuration, supplies secure connection and authentication settings scoped to an organization or store, and validates that the platform can reach and authenticate with the server within bounded timeouts.

**Why this priority**: Without secure, validated server registration, no tools can be discovered or governed.

**Independent Test**: Can be fully tested by authenticating as an Administrator, registering a mock Streamable HTTP MCP server with valid and invalid URLs/credentials, triggering connection validation, and verifying persistent server state, secret redaction in responses, and audit logs.

**Acceptance Scenarios**:

1. **Given** an authenticated Administrator and a reachable mock Streamable HTTP MCP server, **When** the Administrator registers the server with an endpoint URL, organization/store scope, and authentication credentials and runs connection validation, **Then** the server record is persisted, connection status is updated to healthy/reachable, credentials are redacted in all API responses, and registration/validation audit events are recorded.
2. **Given** declarative MCP server entries in configuration, **When** configuration-based registration runs (including repeated runs), **Then** servers are registered or updated idempotently without duplicating server records or overwriting manual Administrator deactivation/approval states.
3. **Given** an unreachable, timed-out, or misconfigured MCP server endpoint, **When** the Administrator triggers connection validation, **Then** the system fails safely within the configured timeout, records the failure status and sanitized error summary, and does not expose credentials or crash.

---

### User Story 2 - Administrator Discovers and Inspects MCP Tools Without Auto-Activating Them (Priority: P1)

An Administrator triggers tool discovery against a registered, reachable MCP server. The system retrieves the server's advertised tools, validates each tool's name, metadata, and JSON input schema, classifies its effect (read-only vs. write/state-changing), and persists the discovered tools in `pending_approval` and `inactive` state for inspection.

**Why this priority**: Dynamic discovery without automatic trust or execution is the core safety boundary of Principle V and `INT-04`/`INT-05`.

**Independent Test**: Can be fully tested by running discovery against a mock MCP server advertising valid read-only tools, valid write tools, and a tool with a malformed input schema, then verifying valid tools are persisted as `pending_approval` and `inactive`, malformed tools are flagged/rejected, and zero tools are executed during discovery.

**Acceptance Scenarios**:

1. **Given** a registered and validated MCP server advertising multiple tools, **When** the Administrator triggers tool discovery, **Then** all valid tools are persisted with their name, description, input schema, optional output schema, and effect classification, all defaulting to `pending_approval` and `inactive` (never auto-activated).
2. **Given** a discovered tool whose description or metadata contains prompt-injection-like text or untrusted formatting, **When** discovery stores and returns the tool for inspection, **Then** the text is stored and returned strictly as untrusted data without altering system behavior or executing instructions.
3. **Given** an MCP server advertising a tool with a missing name or invalid/malformed input schema, **When** discovery processes the tool list, **Then** the malformed tool is rejected or marked `invalid_schema` with a clear validation reason, without corrupting valid tools from the same server.
4. **Given** a subsequent discovery run on the same server where a previously approved tool's input schema has changed, **When** discovery reconciles the tool catalog, **Then** the schema change is detected, the tool is automatically reverted to `pending_approval` and `inactive` (requiring re-approval), and an audit event is logged.

---

### User Story 3 - Administrator Approves, Configures Policy, and Activates/Deactivates Tools (Priority: P1)

An Administrator inspects discovered tools for a server, explicitly approves permitted tools, assigns effect/permission policy settings (preserving default-deny for write-capable tools), and separately activates or deactivates approved tools. Only tools that are both `approved` and `active` are eligible for downstream agent exposure.

**Why this priority**: Enforces the constitutional separation between discovery, approval, and activation (`INT-04`, `INT-05`).

**Independent Test**: Can be fully tested by attempting to activate a tool in `pending_approval` or `rejected` state (expect rejection), approving a read-only tool and a write-capable tool with explicit policy, activating them, verifying active-tool eligibility queries, and then deactivating a tool or server.

**Acceptance Scenarios**:

1. **Given** a newly discovered write-capable tool in `pending_approval` state, **When** an Administrator (or any caller) attempts to activate it directly without prior approval, **Then** the system denies activation and leaves the tool inactive.
2. **Given** an Administrator reviewing a discovered tool, **When** the Administrator explicitly approves the tool and assigns its permission/action policy, **Then** the tool transitions to `approved` while remaining `inactive` until explicitly activated in a separate operation.
3. **Given** an `approved` tool, **When** the Administrator activates it, **Then** the tool becomes `active` and appears in the store/organization's eligible active-tool catalog; when deactivated (or when its parent server is deactivated), it is immediately excluded from the active-tool catalog and an audit event is recorded.

---

### User Story 4 - Role-Based Authorization and Organization/Store Isolation (Priority: P1)

Only Administrators can register MCP servers, trigger discovery, approve tools, or activate/deactivate tools. Managers are prevented from performing any MCP governance mutations and can at most view authorized active tool metadata scoped to their assigned store/organization. Cross-organization and cross-store access is blocked server-side.

**Why this priority**: Enforces `SEC-03` and `SEC-04` and prevents privilege escalation by Managers or cross-tenant leakage.

**Independent Test**: Can be fully tested with integration tests using an Administrator in Org A, a Manager in Store A1, and a Manager in Store B1, verifying all Manager governance attempts return authorization errors and cross-store reads are denied.

**Acceptance Scenarios**:

1. **Given** an authenticated `Manager`, **When** they attempt to register, update, validate, discover, approve, activate, deactivate, or delete an MCP server or tool, **Then** the backend rejects the request with an authorization error and records an authorization-denial audit event.
2. **Given** two organizations or two stores (Store A and Store B) with separate MCP server registrations, **When** a Manager assigned to Store A queries available active tools or a Store-B-scoped resource, **Then** Store B's servers and tools are never returned or accessible.

---

### User Story 5 - Server Health Monitoring, Failure Handling, and Lifecycle Removal (Priority: P2)

The platform handles MCP server disconnects, timeouts, and unavailable endpoints gracefully without crashing or leaking secrets, tracks server availability state, and supports audited deactivation and removal of servers and their associated tools.

**Why this priority**: Ensures operational resilience (`Constitution Principle VIII`) when external MCP servers fail or are decommissioned.

**Independent Test**: Can be fully tested by simulating a server timeout/500 error during validation/discovery, verifying bounded timeout and degraded status recording, and testing server deactivation/removal with cascade tool deactivation and audit persistence.

**Acceptance Scenarios**:

1. **Given** an active MCP server that becomes unreachable or exceeds the configured timeout during a health check or discovery refresh, **When** the check runs, **Then** the system marks the server status as `unreachable` or `degraded`, records a sanitized failure reason and audit event, and does not expose credentials.
2. **Given** an MCP server with discovered and active tools, **When** an Administrator deactivates or removes the server, **Then** all associated tools are immediately deactivated/excluded from active exposure and the removal/deactivation is recorded in the audit log.

---

### Edge Cases

- **Duplicate server registration**: Registering an MCP server with the same name or endpoint within the same organization/store scope MUST fail with a clear conflict error rather than creating duplicate entries.
- **Schema drift on re-discovery**: If a remote MCP server modifies an already-approved tool's input schema or effect classification, re-discovery MUST revoke approval (`pending_approval`) and deactivate the tool until an Administrator re-approves it.
- **Removed tool on re-discovery**: If a previously discovered tool is no longer advertised by the remote MCP server during re-discovery, the registry MUST mark it `unavailable` (and deactivate it) rather than silently leaving a stale active tool, while preserving audit history.
- **Oversized or deeply nested tool schemas / payloads**: Discovery MUST enforce bounded payload/schema size limits so an adversarial or misbehaving MCP server cannot exhaust memory or storage.
- **Missing or ambiguous read/write classification**: If a discovered tool's metadata does not explicitly declare whether it is read-only or write-capable, the registry MUST classify it conservatively as `write` / `state_changing` (default-deny).
- **Secrets in URLs or headers**: If an Administrator supplies credentials in custom headers or auth fields, those fields MUST be masked/omitted in all read responses, validation responses, error messages, and audit logs.
- **Server connection identity/endpoint/transport change**: If an Administrator or config sync updates a server's `endpoint_url` or `transport_type`, previously approved tools MUST NOT silently inherit approval from the old endpoint/transport; the server MUST reset to `health_status = pending`, immediately deactivate all associated tools, and revert `approved` tools to `pending_approval` pending rediscovery and re-approval.
- **Invalid config-sync scope or malformed config**: If a declarative config entry references a non-existent `organization_id`/`store_id`, a store outside the specified organization, or has invalid syntax/fields, config sync MUST reject that entry with a sanitized error and audit event without corrupting valid entries or overwriting manual Administrator governance decisions.
- **Unauthenticated or deactivated user**: Requests without valid credentials or from a deactivated Administrator MUST be rejected per Feature 001 session rules.

---

## Requirements *(mandatory)*

### Functional Requirements

- **FR-001 (Server Registration - API & Config)**: System MUST allow `Administrator` users to register, list, inspect, update, and soft-remove remote MCP servers (`INT-02`), and MUST support idempotent configuration-based registration from a declarative JSON or YAML file whose path is configured via an environment variable. Config synchronization MUST identify each config-managed server by a stable declarative key within its organization/store scope (e.g., `(organization_id, store_id, name)` or explicit `config_key`), validate organization/store scope and schema before applying changes, reject invalid entries safely, audit sync runs and per-server outcomes (`created`, `updated`, `unchanged`, `failed`), and MUST NOT overwrite manual Administrator `approval_status`, `is_active`, `effective_classification` overrides, or soft-delete (`deleted_at`) decisions.
- **FR-002 (Transport Abstraction & Streamable HTTP)**: System MUST support remote MCP communication over Streamable HTTP initially (`INT-03`, `ADR-024`) behind a modular transport abstraction that allows future STDIO transport support without redesigning the registry or authorization layers.
- **FR-003 (Secure Connection Configuration)**: System MUST store server connection settings—including endpoint URL, transport type, authentication configuration (supporting both encrypted credentials stored in PostgreSQL using an application-configured encryption key and environment-variable secret references; declarative config files MUST use env-var references only), timeout, retry limit, and organization/store scope—without ever storing plaintext secrets or exposing secrets in API responses, logs, or audit records (`SEC-05`).
- **FR-004 (Connection Validation & Health Decoupling)**: System MUST provide an explicit connection validation operation that verifies reachability, authentication, secret resolution, and MCP protocol handshake against the target server within bounded timeouts and records the resulting `health_status` and timestamp. Server `health_status` MUST remain decoupled from Administrator `is_active` and tool `approval_status`: an unreachable server MUST NOT revoke prior approval or activation, and catalog availability MUST restore automatically when the server recovers.
- **FR-005 (Dynamic Tool Discovery)**: System MUST allow Administrators to trigger tool discovery on a registered MCP server, retrieving available tools without executing any tool during discovery (`INT-04`).
- **FR-006 (Tool Metadata & Schema Validation)**: System MUST validate each discovered tool's name, metadata, and JSON input schema (and optional output schema), rejecting or flagging malformed tools with explicit validation diagnostics (`INT-01`, `INT-04`).
- **FR-007 (Tool Inspection & Listing)**: System MUST allow Administrators to list and inspect all discovered tools (filtered by server, approval state, activation state, effect classification, and store/org scope), including their schemas, policies, and validation status.
- **FR-008 (Separated Approval & Activation Lifecycle)**: System MUST enforce separate, explicit operations for: (a) Administrator tool approval/rejection and policy assignment, and (b) tool activation/deactivation. Discovery MUST NOT automatically approve or activate any tool (`INT-04`, `ADR-025`).
- **FR-009 (Default-Deny & Effect Classification Overrides)**: System MUST treat external server effect annotations as untrusted hints (`discovered_classification`), default every newly discovered tool's `effective_classification` to `write` (`state_changing`), and enforce default-deny on all tools that are not `approved` (i.e., `pending_approval` or `rejected`) or are `inactive`, especially write-capable tools (`INT-05`). Promoting a tool to `effective_classification = read_only` requires explicit Administrator confirmation with an audited justification; if a tool's effective classification changes after approval (via Administrator override or re-discovery), the tool MUST revert to `pending_approval` and `inactive` and require re-approval.
- **FR-010 (Schema Drift, Server Identity Change, & Disappeared Tool Handling)**: System MUST detect input schema or effective classification changes during re-discovery and automatically revert modified tools to `pending_approval` and `inactive`; tools absent from re-discovery MUST be marked `unavailable` and deactivated. Additionally, if a server's `endpoint_url` or `transport_type` changes, the system MUST reset the server's `health_status` to `pending`, deactivate all associated tools (`is_active = false`), revert any `approved` tools to `pending_approval` (preventing silent trust inheritance across endpoints/transports), and record an audit event.
- **FR-011 (Server & Tool Deactivation / Soft Removal)**: System MUST allow Administrators to deactivate or soft-remove an MCP server or individual tool. Soft-removing a server MUST preserve audit logs and historical tool records while immediately deactivating the server and all associated tools and excluding them from normal listings and active catalogs.
- **FR-012 (Healthy Active Tool Catalog Query)**: System MUST expose a queryable catalog of tools eligible for downstream agent exposure—requiring the tool to be `approved` AND `active` AND `valid` AND belonging to an `active`, `non-deleted`, `healthy` parent server—scoped to the caller's authorized organization/store (`004-conversational-copilot`).
- **FR-013 (Audit Logging)**: System MUST record append-only audit events (reusing Feature 001 audit infrastructure) for server registration, update, connection validation, discovery runs, tool approval, tool rejection, policy changes, activation, deactivation, server/tool removal, and authorization denials (`SEC-05`).

### Security & Authorization Requirements

- **SR-001 (Strict Administrator Governance)**: Only authenticated `Administrator` users MAY register, update, validate, discover, approve, reject, configure policies for, activate, deactivate, or remove MCP servers and tools (`SEC-03`).
- **SR-002 (Manager Restriction)**: Authenticated `Manager` users MUST be denied all MCP governance/mutation operations; Managers MAY only inspect active, approved tools permitted within their assigned store/organization scope.
- **SR-003 (Organization & Store Isolation)**: Every MCP server and discovered tool MUST be bound to an organization scope and optionally a store scope (supporting organization-wide or single-store servers). Cross-organization and cross-store access MUST be denied server-side (`SEC-04`).
- **SR-004 (Secret Protection & Key Lifecycle)**: Authentication tokens, API keys, and sensitive headers MUST never be returned in plaintext in API responses, error messages, application logs, or audit payloads (`SEC-05`). Encryption key versioning and rotation (e.g., key-version metadata on encrypted payloads and rotation workflow) MUST be addressed explicitly during `/speckit-plan`.
- **SR-005 (Untrusted Input Isolation)**: MCP server names, tool descriptions, schema descriptions, and error messages from external servers MUST be treated as untrusted data (`SEC-02`), sanitized/length-bounded where needed, and never interpreted as system instructions or executable code.
- **SR-006 (Bounded External Connections)**: All outbound MCP HTTP requests MUST enforce bounded connection/read timeouts, bounded payload sizes, and bounded retries to prevent resource exhaustion and hanging requests.

### API-Level Expectations (Contract Boundaries)

The backend MUST expose versioned API endpoints (under the existing `/api/v1` prefix) following existing FastAPI/Pydantic conventions:

- **MCP Server Management**:
  - Register a new MCP server (`POST /api/v1/mcp/servers`) — Admin only.
  - List registered MCP servers with scope/status filters (`GET /api/v1/mcp/servers`) — Admin only (or scoped read per role).
  - Get MCP server details with redacted credentials (`GET /api/v1/mcp/servers/{server_id}`) — Admin only.
  - Update MCP server configuration (`PATCH /api/v1/mcp/servers/{server_id}`) — Admin only.
  - Delete/remove MCP server (`DELETE /api/v1/mcp/servers/{server_id}`) — Admin only.
  - Validate MCP server connection (`POST /api/v1/mcp/servers/{server_id}/validate`) — Admin only.
  - Trigger tool discovery on MCP server (`POST /api/v1/mcp/servers/{server_id}/discover`) — Admin only.
- **MCP Tool Governance & Catalog**:
  - List discovered tools with filters for server, approval status, active status, and effect (`GET /api/v1/mcp/tools`) — Admin sees all in scope; Manager sees only `approved` + `active` tools in their assigned store/org scope.
  - Inspect a specific tool's metadata, schemas, and policy (`GET /api/v1/mcp/tools/{tool_id}`) — Admin or authorized scope-filtered Manager (if active).
  - Approve or reject a discovered tool and assign action policy (`POST /api/v1/mcp/tools/{tool_id}/approve` / `reject`) — Admin only.
  - Activate or deactivate an approved tool (`POST /api/v1/mcp/tools/{tool_id}/activate` / `deactivate`) — Admin only.

*(Exact request/response schemas and status codes will be finalized in `contracts/` during `/speckit-plan`.)*

### Key Entities *(include if feature involves data)*

- **MCPServer**: Represents a registered external MCP server. Key attributes: unique ID, organization ID, optional store ID (null = org-wide), name, transport type (`streamable_http` initially; extensible for `stdio`), endpoint URL, auth configuration (encrypted credential payload in PostgreSQL or env-var secret reference; redacted on read), timeout/retry settings, registration source (`api` or `config`), health status (`pending`, `healthy`, `degraded`, `unreachable`), active flag (`is_active`), soft-delete timestamp (`deleted_at`), last validated timestamp, last discovery timestamp, audit timestamps.
- **MCPTool**: Represents a tool discovered from an `MCPServer`. Key attributes: unique ID, server ID, organization ID, optional store ID, tool name, untrusted description, input JSON schema, optional output JSON schema, schema hash/version (for drift detection), discovered effect classification (`read_only`, `write`), effective effect classification (`read_only`, `write` — supports Admin override), validation status (`valid`, `invalid_schema`, `unavailable`), approval status (`pending_approval`, `approved`, `rejected`), active flag (boolean, default `false`), action policy / permission metadata (e.g., required role, confirmation requirement), approved-by user ID and timestamp, audit timestamps.
- **MCPTransportConfig / AuthConfig**: Value/embedded structure representing transport-specific connection and credential details, decoupled from the core registry logic so new transports (e.g., STDIO) can be added cleanly.

---

## Failure Scenarios

1. **Remote Server Unreachable / Connection Refused**: Connection validation or discovery times out or fails to connect; server `health_status` becomes `unreachable`, a sanitized error is returned and audited, its tools are excluded from the healthy active-tool catalog while preserving their Administrator `approval_status` and `is_active` state, and availability resumes automatically once health recovers.
2. **Missing Encryption Key or Missing Secret Reference**: If an encrypted credential cannot be decrypted (missing/invalid encryption key env var) or a referenced environment-variable secret is unset during connection validation or discovery, the operation fails safely with a sanitized `missing_secret` / `unconfigured_secret` diagnostic, marks the server `degraded` or `unreachable`, records an audit event, and never leaks secret names or values to unauthorized callers.
3. **Invalid Authentication Credentials**: Remote server returns 401/403; server `health_status` becomes `degraded`, sanitized auth-failure diagnostic is returned without leaking the configured secret.
4. **Malformed MCP Protocol Response or Invalid Tool Schema**: Remote server returns non-JSON, invalid MCP payload, or a tool with invalid JSON Schema; malformed tools are recorded/reported as `invalid_schema` without crashing discovery for valid tools.
5. **Attempted Activation of Non-Approved Tool**: An Administrator or caller tries to activate a tool in `pending_approval` or `rejected` state; the system rejects the transition with a clear policy error.
6. **Manager Privilege Escalation Attempt**: A Manager calls any server registration, discovery, approval, or activation endpoint; the system returns HTTP 403 Forbidden and logs an authorization-denial audit event.
7. **Cross-Store / Cross-Org Access Attempt**: A caller scoped to Store A requests or targets an MCP server or tool belonging to Store B; the system denies access and logs an audit event.

---

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001 (End-to-End Governed Lifecycle)**: An Administrator can register a remote Streamable HTTP MCP server, validate its connection, discover tools, approve a permitted tool, and activate it in separate explicit steps with 100% of lifecycle transitions persisted across application restarts.
- **SC-002 (Zero Auto-Activation & Default-Deny)**: 100% of newly discovered tools—including all write/state-changing tools—remain `pending_approval` and `inactive` immediately after discovery and cannot be activated or exposed in the active catalog until explicitly approved by an Administrator.
- **SC-003 (Schema Validation & Drift Protection)**: 100% of discovered tools with malformed input schemas are rejected/flagged without corrupting valid tools, and 100% of previously approved tools whose schemas change on re-discovery are automatically reverted to `pending_approval` and `inactive`.
- **SC-004 (Authorization & Secret Safety)**: 100% of unauthorized Manager governance attempts and cross-scope queries are blocked server-side, and 0 plaintext credentials, tokens, or secrets appear in any API response, application log, or audit record.
- **SC-005 (Resilient Failure Handling)**: Connection validation and discovery against unreachable or slow mock MCP servers fail safely within configured bounded timeouts without unhandled exceptions or process crashes.
- **SC-006 (Deterministic Automated Verification)**: Automated tests using deterministic mock Streamable HTTP MCP servers verify all happy paths, failure scenarios, schema drift, RBAC denials, scope isolation, and audit persistence.

---

## Dependencies & Assumptions

### Dependencies on Completed Features

- **Feature 001 (`001-platform-foundation`)**: Reuses FastAPI application structure, SQLAlchemy/PostgreSQL database & Alembic migrations, `User` (`Administrator` and `Manager` roles), `Organization` and `Store` models, JWT/session authentication, RBAC & scope enforcement dependencies, and append-only `AuditLog` / `AuditService`.
- **Feature 002 (`002-simulated-systems`)**: Reuses modular adapter/repository/service/schema patterns and simulated-system boundaries (`INT-01`). No direct runtime dependency on POS/ERP/WMS/HR/Task tables is required for Feature 003, though future MCP servers may wrap such systems.

### Assumptions

- **Credential Protection & Encryption Key Lifecycle**: Encrypted credentials stored in PostgreSQL use a dedicated application encryption key configured via environment variable (e.g., `MCP_CREDENTIALS_ENCRYPTION_KEY`); environment-variable secret references (e.g., `env_ref`) resolve secrets at runtime without storing secret values in the database or config files. If the encryption key or a referenced env var is missing, affected server connections fail safely with a sanitized diagnostic. Encryption key versioning and rotation strategy is an explicit planning concern to be designed in `/speckit-plan`.
- **Declarative Config Registration**: Configuration-based registration reads a JSON or YAML file from an environment-configured path (e.g., `MCP_SERVERS_CONFIG_PATH`). If unset, config sync is a no-op; if set, sync is idempotent and preserves manual Administrator approval/activation/deactivation states.
- **Organization vs. Store Scoping**: An MCP server may be scoped to an entire `Organization` (`store_id = NULL`, visible to authorized stores in that org) or pinned to a specific `Store` (`store_id` set).
- **Tool Execution Out of Scope**: Feature 003 governs registration, discovery, validation, approval, and activation; actual runtime invocation of active MCP tools by the AI copilot/workflows is implemented in Feature 004+.

