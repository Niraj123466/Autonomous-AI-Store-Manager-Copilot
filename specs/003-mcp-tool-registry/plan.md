# Implementation Plan: Dynamic MCP Tool Registry

**Branch**: `003-mcp-tool-registry` | **Date**: 2026-12-17 | **Spec**: [spec.md](file:///Users/nirajvaijinathmore/Desktop/autonomous-store-manager/specs/003-mcp-tool-registry/spec.md)  
**Input**: Feature specification from `/specs/003-mcp-tool-registry/spec.md`

---

## Summary

Feature 003 implements a governed, PostgreSQL-backed **Dynamic MCP Tool Registry** for the Autonomous AI Store Manager backend. Administrators can register external remote MCP servers (via API or declarative JSON/YAML configuration), validate connections on-demand over an extensible stateless Streamable HTTP transport (`2026-07-28`) with SSRF protections, dynamically discover and validate tool metadata and JSON schemas, explicitly confirm classifications and approve/reject tools, and separately activate or deactivate them with default-deny enforcement for write/state-changing tools, database-enforced tenant integrity, encrypted/env-referenced credentials with key versioning/rotation, and append-only audit logging. Scheduled background health polling is not included in Feature 003.

---

## Technical Context

**Language/Version**: Python 3.11+ (`mypy --strict`, `ruff` line-length 100)  
**Primary Dependencies**: FastAPI, SQLAlchemy 2.0, Alembic, Pydantic v2, `pydantic-settings`, `psycopg[binary]`, `httpx` (moved to runtime deps for Streamable HTTP), `cryptography` (Fernet/MultiFernet credential encryption), `jsonschema` (JSON Schema validation), `PyYAML` (YAML config sync)  
**Storage**: PostgreSQL 16 (`mcp_servers`, `mcp_tools`, plus existing `organizations`, `stores`, `users`, `audit_logs`)  
**Testing**: `pytest` with `httpx.MockTransport` for deterministic mock Streamable HTTP MCP servers  
**Target Platform**: Linux/macOS backend service (Docker + Kubernetes ready)  
**Project Type**: Backend web service + CLI extension (`backend/`)  
**Performance Goals**: Connection validation and discovery bounded by configurable timeouts (`5s` connect, `15s` read default); catalog queries indexed on `(organization_id, store_id, approval_status, is_active, validation_status)`  
**Constraints**: Zero plaintext secrets in DB/logs/API/audit; zero auto-activation or tool execution during discovery; strict server-side RBAC (`Administrator` governance vs. scoped `Manager` read-only active catalog)  
**Scale/Scope**: Multi-org, multi-store extensible; demo scope 1 org, 1 store, bounded up to 500 tools per server discovery

---

## Constitution Check

*GATE: Passed pre-research and re-verified post-Phase 1 design.*

| Principle | Compliance Verification |
|---|---|
| **I. Requirements Traceability & SRS** | Maps `INT-01`, `INT-02`, `INT-03`, `INT-04`, `INT-05`, `SEC-02` (untrusted metadata), `SEC-03`, `SEC-04`, `SEC-05`. Excluded activities remain untouched. |
| **II. Modular, Extensible Architecture** | `MCPTransport` abstraction in `app/adapters/mcp/base.py` decouples Streamable HTTP (`StreamableHttpMCPTransport`) from registry services and future `StdioMCPTransport`. |
| **III. Controlled Agent Reasoning** | Feature 003 introduces no LLM calls or tool execution; prepares governed active catalog for Feature 004+. |
| **IV. Deterministic Business Logic** | Schema hashing, default-deny `effective_classification = 'write'` (treating server annotations as untrusted hints), drift detection, SSRF validation, and catalog eligibility are 100% deterministic. |
| **V. Dynamic MCP Server & Tool Registration** | Enforces separated lifecycle: `register -> validate -> discover -> schema validate -> Admin approve & policy -> activate -> health monitor / soft-delete`. Write tools denied by default. |
| **VI. Security, RBAC, & Isolation** | `require_admin` enforced server-side for all mutations; `Manager` restricted to healthy active catalog in own org/store; external metadata treated as untrusted; secrets encrypted (`MultiFernet`) or `env_ref`. |
| **VII. A/H & Human Approval** | `action_policy_json` captures `require_confirmation` and role policies for downstream Feature 004/006 enforcement. |
| **VIII. Persistent Workflows, Audit, Failure Handling** | PostgreSQL persistence (`mcp_servers`, `mcp_tools`), append-only `audit_service.record_event`, bounded timeouts/retries, decoupled `health_status` vs. `is_active`. |
| **IX. Source-System Verification** | Connection validation performs real `initialize` handshake; discovery reconciles live server tool list. |
| **X. Automated Testing & Code Quality** | Unit + integration `pytest` suite with `httpx.MockTransport`, `mypy --strict`, `ruff`. |
| **XI. API Contracts & DB Integrity** | Versioned `/api/v1/mcp/*` Pydantic contracts, Alembic migration, composite tenant FKs (`fk_mcp_servers_org_store`, `fk_mcp_tools_server_org`, `fk_mcp_tools_server_org_store`), and partial unique indexes for soft-deleted servers. |
| **XII. Documentation & Interview-Readiness** | `research.md`, `data-model.md`, `contracts/`, `quickstart.md`, and ADR-038–041 maintained. |

---

## Project Structure

### Documentation (this feature)

```text
specs/003-mcp-tool-registry/
├── spec.md
├── checklists/requirements.md
├── plan.md
├── research.md
├── data-model.md
├── quickstart.md
└── contracts/
    └── mcp-registry-api.md
```

### Source Code (`backend/`)

```text
backend/
├── alembic/versions/
│   └── 003_mcp_tool_registry.py          # Migration for mcp_servers & mcp_tools
├── src/app/
│   ├── core/
│   │   ├── config.py                     # Add MCP encryption keys, config path, sync-on-startup
│   │   └── exceptions.py                 # (or app/adapters/exceptions.py) MCPRegistryError hierarchy
│   ├── models/
│   │   ├── mcp_server.py                 # MCPServer ORM model
│   │   └── mcp_tool.py                   # MCPTool ORM model
│   ├── repositories/
│   │   ├── mcp_server_repository.py      # Server CRUD, soft-delete, scope & uniqueness queries
│   │   └── mcp_tool_repository.py        # Tool upsert, drift queries, healthy active catalog query
│   ├── adapters/mcp/
│   │   ├── __init__.py                   # Transport factory (get_mcp_transport)
│   │   ├── base.py                       # MCPTransport ABC + DTOs (extensible for STDIO)
│   │   └── streamable_http.py            # StreamableHttpMCPTransport (httpx + JSON-RPC/SSE)
│   ├── services/
│   │   ├── mcp_credentials.py            # CredentialVault (MultiFernet + env_ref + key rotation)
│   │   ├── mcp_url_validator.py          # SSRF & outbound URL/DNS/network policy validation
│   │   ├── mcp_schema_validator.py       # JSON Schema validation, bounds, SHA-256 hash, untrusted hint extraction
│   │   ├── mcp_server_service.py         # Server lifecycle, identity-change reset, validation, discovery
│   │   ├── mcp_tool_service.py           # Approval, rejection, classification override, activate/deactivate, catalog
│   │   └── mcp_config_sync_service.py    # Idempotent JSON/YAML declarative config sync
│   ├── schemas/
│   │   └── mcp.py                        # Pydantic v2 request/response/auth-summary/policy schemas
│   ├── api/v1/
│   │   └── mcp.py                        # Thin FastAPI router mounted at /api/v1/mcp
│   └── cli.py                            # Add `sync-mcp-config` and `rotate-mcp-credentials`
└── tests/
    ├── unit/
    │   ├── test_mcp_credentials.py
    │   ├── test_mcp_schema_validator.py
    │   └── test_mcp_transport_http.py
    └── integration/
        ├── test_mcp_server_lifecycle.py
        ├── test_mcp_tool_governance.py
        ├── test_mcp_config_sync.py
        └── test_mcp_rbac_isolation.py
```

---

## Implementation Phases & Dependencies

1. **Phase A — Dependencies, Config, & Persistence Foundation**:
   - Update `pyproject.toml` (`httpx`, `cryptography`, `jsonschema`, `PyYAML`), `core/config.py`, and `.env.example`.
   - Extend `audit_service._SENSITIVE_KEY_FRAGMENTS` for MCP credential safety.
   - Create `MCPServer` & `MCPTool` models, Alembic migration `003_mcp_tool_registry.py`, and repositories.
2. **Phase B — Security & Protocol Primitives (Independent Unit-Testable)**:
   - Implement `CredentialVault` (`mcp_credentials.py`) with `MultiFernet` key versioning/rotation and `env_ref`.
   - Implement `MCPUrlValidator` (`mcp_url_validator.py`) for SSRF, HTTPS-in-prod, embedded-credential rejection, DNS/IP allowlist, and redirect blocking.
   - Implement `MCPSchemaValidator` (`mcp_schema_validator.py`) with `jsonschema`, size/depth limits, untrusted metadata sanitization, and SHA-256 drift hashing.
   - Implement `MCPTransport` abstraction + stateless `StreamableHttpMCPTransport` (`2026-07-28`, `adapters/mcp/`) with bounded timeouts, retries (`0..3`), and response-size caps.
3. **Phase C — Core Registry Services & Config Sync**:
   - Implement `mcp_server_service.py` (register, update + identity-change trust reset, soft-delete cascade, validate connection, discover & reconcile tools).
   - Implement `mcp_tool_service.py` (approve, reject, classification override + re-approval reset, activate, deactivate, healthy active catalog query).
   - Implement `mcp_config_sync_service.py` (JSON/YAML loader, scope validation, idempotent upsert preserving Admin decisions, audit logging).
4. **Phase D — API Router, CLI, & Lifespan Integration**:
   - Add Pydantic schemas (`schemas/mcp.py`), FastAPI router (`api/v1/mcp.py`), exception handler registration in `main.py`, and CLI commands (`sync-mcp-config`, `rotate-mcp-credentials`).
5. **Phase E — Automated Verification & Quality Gates**:
   - Run full `pytest` unit + integration suite (using `httpx.MockTransport`), `mypy --strict`, and `ruff check`.

---

## Security Risks, Failure Scenarios & Architectural Trade-offs

- **SSRF & DNS Rebinding via Malicious Server URLs**: Mitigated by strict URL validation (`mcp_url_validator.py`), embedded-credential rejection, HTTPS in production, `follow_redirects=False`, loopback/metadata IP blocking, explicit allowlist for Kubernetes internal services, and connection-time IP validation.
- **Untrusted `readOnlyHint` Abuse**: Mitigated by treating MCP annotations as untrusted hints only; `effective_classification` always defaults to `"write"` until explicitly confirmed as `"read_only"` by an Administrator.
- **Prompt Injection via Tool Descriptions**: Treated strictly as untrusted data, length-bounded (4,000 chars), control-char stripped, never executed or interpreted as instructions.
- **Silent Trust Inheritance on Endpoint Swap**: Mitigated by `FR-010` identity-change reset (`endpoint_url` / `transport_type` change resets server to `pending`, deactivates all tools, reverts `approved` tools to `pending_approval`).
- **Key Rotation Downtime**: Mitigated by `MultiFernet` + `key_version` envelope + `rotate-mcp-credentials` CLI.
- **Sync vs. Sync-Session Trade-off**: Using synchronous `httpx.Client` matches Feature 001/002's synchronous SQLAlchemy `Session` cleanly behind `MCPTransport`, keeping future async adaptation isolated to the adapter layer if needed.
