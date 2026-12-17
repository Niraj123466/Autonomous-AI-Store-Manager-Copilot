# Implementation Baseline Audit

> **Phase**: Phase 2.2 — Implementation Readiness Review (Zero Code, SQL, Migration, or Git Changes)
> **Verified Against**: Repository state at `main` (`33810f3`, clean working tree)

---

## 1. Git & Alembic Baseline (Directly Verified)

- **Branch & Remote**: `main...origin/main` (clean working tree).
- **Latest Commits**:
  - `33810f3` — `phase 2`
  - `7b9d129` — `docs: add Phase 0, 1, and 2 architecture and design specifications`
  - `28973cf` — `docs(readme): keep implemented features only and add architecture diagram`
- **Current Alembic Head**: `0008_runtime_grants` (linear chain `0001_platform_foundation` -> `0002_simulated_systems` -> `0003_mcp_tool_registry` -> `0004_conversational_copilot` -> `0005_proactive_monitoring` -> `0006_autonomous_execution` -> `0007_manager_store_memory` -> `0008_runtime_grants`).
- **Database Schema Baseline**: **41 ORM tables** in `backend/src/app/models/__init__.py`. Zero Phase 1 (`0009`+) or Phase 2 tables exist in code or migrations.

---

## 2. Implementation Status Matrix (Code vs. Design)

| Component / Capability | Status | Evidence / File Paths |
|---|---|---|
| **41 Core Tables & `app_runtime` Grants** | **1. Implemented and verified** | `backend/alembic/versions/0001`–`0008`, `backend/src/app/models/__init__.py` |
| **Auth, JWT, Session & RBAC (`deps.py`)** | **1. Implemented and verified** | `backend/src/app/core/deps.py`, `core/security.py`, `tests/integration/test_auth_lifecycle.py` |
| **Append-Only `audit_logs` + Redaction** | **1. Implemented and verified** | `backend/src/app/services/audit_service.py`, `models/audit_log.py`, `tests/integration/test_audit_logs.py` |
| **MCP Server Registry, SSRF Pinning, Vault** | **1. Implemented and verified** | `services/mcp_server_service.py`, `mcp_url_validator.py`, `mcp_credentials.py`, `adapters/mcp/streamable_http.py` |
| **MON-01, 05, 07, 09, 10 & AUT-11, 12, 13, 22, 30** | **1. Implemented and verified** | `services/monitoring_service.py`, `monitoring_evaluators.py`, `autonomous_execution_service.py`, `autonomous_rule_engine.py`, `autonomous_worker_service.py` |
| **ActionProposal & HApprovalService** | **1. Implemented and verified** | `services/copilot_service.py`, `h_approval_service.py`, `tests/integration/test_copilot_actions_and_h_approval.py` |
| **Frontend Supervisor Dashboard (9 Pages)** | **1. Implemented and verified** | `frontend/src/App.tsx`, `frontend/src/pages/*.tsx`, `frontend/src/components/layout/Sidebar.tsx` |
| **`CopilotToolCatalog` & `CopilotToolExecutor`** | **2. Implemented (with gaps)** | `copilot_tool_catalog.py`, `copilot_tool_executor.py` — hardcoded 14 read + 5 write tools; `mcp.{tool.name}` collisions; `allowed_roles` not enforced. |
| **Phase 1 Schema, `security_ctx`, RLS, `analytics_readonly`** | **3. Designed, NOT implemented** | `docs/architecture/phase-1/` only; `backend/src/app/db/session.py` has only 1 engine (`app_runtime`); `conftest.py` has no non-superuser fixtures. |
| **Phase 2 Capability Registry, `PolicyEngine`, `FinancialResolver`** | **3. Designed, NOT implemented** | `docs/architecture/phase-2/` only. |
| **`allowed_roles` enforcement & `requires_h_approval` schema** | **4. Missing / requires correction** | `schemas/mcp.py` (`MCPActionPolicyInput`) omits `requires_h_approval`; `mcp_tool_repository.py` / `copilot_tool_catalog.py` ignore `allowed_roles`. |
| **Frontend Capability/Policy/Health Governance UI** | **4. Missing / requires correction** | `McpGovernancePage.tsx` hardcodes `allowed_roles: ["Administrator", "Manager"]`; no `/capabilities` or `/policies` pages exist. |

