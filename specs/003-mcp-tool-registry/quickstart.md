# Quickstart Validation Guide: Dynamic MCP Tool Registry

**Feature**: `003-mcp-tool-registry`  
**Date**: 2026-12-17

---

## 1. Prerequisites

1. PostgreSQL running and migrated (`cd backend && .venv/bin/alembic upgrade head`).
2. Environment variables configured in `backend/.env`:
   - `MCP_CREDENTIALS_ENCRYPTION_KEY` (Fernet key generated for encrypting DB-stored MCP server secrets)
   - Optional `MCP_SERVERS_CONFIG_PATH` (path to declarative JSON/YAML MCP server config)
3. Initial Administrator bootstrapped (`python -m app.cli bootstrap-admin`).

## 2. Automated Verification (`pytest`)

Run the Feature 003 test suite using deterministic `httpx.MockTransport` mock Streamable HTTP MCP servers:

```bash
cd backend
.venv/bin/pytest tests/unit/test_mcp_*.py tests/integration/test_mcp_*.py -v
```

### Scenarios Verified

1. **Server Registration, SSRF & Secret Redaction**: Register server with encrypted Bearer token; verify `GET` responses and `audit_logs` never expose plaintext secrets; verify embedded URL credentials, disallowed schemes in production, metadata/loopback IPs, and HTTP redirects are rejected.
2. **Stateless Streamable HTTP (`2026-07-28`) Validation & Bounded Failure**: Validate on-demand against healthy mock server (`MCP-Protocol-Version: 2026-07-28` JSON and SSE responses -> `health_status=healthy`), slow/unreachable mock (`health_status=unreachable` within timeout), 401 mock (`health_status=degraded`), and missing env secret (`MCP_SECRET_UNAVAILABLE`).
3. **Dynamic Discovery, Untrusted Hints & Default-Deny**: Discover tools including one with `readOnlyHint: true`, one write tool, and one invalid-schema tool; verify all valid tools start as `pending_approval`, `inactive`, and `effective_classification=write` (requiring explicit Admin confirmation for `read_only`), malformed tool is `invalid_schema`, and zero tools are executed.
4. **Separated Approval, Classification Confirmation & Activation**: Confirm activating `pending_approval` tool fails (`409`); approve with explicit `read_only` confirmation or `write` policy, then activate in a separate step; confirm active catalog includes it.
5. **Health Decoupling, Server Reactivation & Recovery**: Mark active server `unreachable`; confirm tool is excluded from healthy catalog while keeping `approval_status=approved` and `is_active=true`; re-validate as `healthy` and confirm automatic catalog restoration. Verify deactivating/reactivating a server keeps tools `is_active=false` until explicitly activated.
6. **Drift, Disappeared/Rediscovered Tools & Identity-Change Reset**: Change tool input schema on re-discovery or change server `endpoint_url`; confirm tool reverts to `pending_approval` + `inactive`. Verify disappeared tools become `unavailable` + `inactive`, and when rediscovered stay `is_active=false`.
7. **Config Sync & CLI**: Run `python -m app.cli sync-mcp-config` twice with `organization_code`/`store_code` resolution; verify idempotency, safe rejection of invalid org/store codes, SSRF validation, and preservation of manual Admin approval/activation/soft-delete decisions.
8. **RBAC & Cross-Scope Isolation**: Verify `Manager` governance calls return `403`, invalid `allowed_roles` are rejected, and cross-store/cross-org queries are denied.

## 3. Manual API & CLI Smoke Check

1. Sync declarative config: `cd backend && .venv/bin/python -m app.cli sync-mcp-config`
2. Rotate encrypted credentials after updating `MCP_CREDENTIALS_ENCRYPTION_KEY`: `cd backend && .venv/bin/python -m app.cli rotate-mcp-credentials`
3. Verify `/docs` lists `/api/v1/mcp/servers`, `/api/v1/mcp/tools`, and `/api/v1/mcp/config/sync`.

