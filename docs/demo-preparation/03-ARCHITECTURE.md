# 03 — System Architecture

## 1. High-Level Architecture Diagram

```mermaid
flowchart TB
    User["Store Manager / Administrator (Browser)"] --> FE["React 19 + TypeScript + Vite SPA (:5173)"]
    FE -->|"/api/v1/* (Vite proxy + JWT Bearer)"| API["FastAPI API Layer (:8000, api/router.py)"]

    subgraph Backend["FastAPI Backend (backend/src/app/)"]
        Auth["Auth & RBAC (deps.py, security.py)"]
        Services["Service Layer (services/*)"]
        Repos["Repository Layer (repositories/*)"]
        Copilot["LangGraph Copilot (copilot_graph.py)"]
        Monitor["Monitoring Engine (MON-01..10)"]
        Exec["Autonomous Engine (AUT-11,12,13,22,30)"]
        Sim["Simulated Systems (POS, ERP, WMS, HR, Desk)"]
        MCP["MCP Client (Streamable HTTP + SSRF/Fernet)"]
    end

    Worker["AutonomousWorkerService CLI (run-execution-worker)"] -->|Polls every 2s| DB[(PostgreSQL 16: store_manager)]
    API --> Auth --> Services
    Services --> Copilot
    Services --> Monitor
    Services --> Exec
    Services --> MCP
    Services --> Repos --> DB
    Sim --> DB
    Copilot -->|"google-genai (gemini-3.5-flash-lite)"| Gemini["Google Gemini API"]
    MCP -->|"Streamable HTTP (httpx)"| ExtMCP["External MCP Servers (Admin-approved)"]
```

---

## 2. Every Layer Explained Simply

1. **Frontend (`frontend/src/`)**:
   - **What it is**: A React Single-Page Application (SPA) built with TypeScript, Vite, Tailwind CSS, and TanStack React Query.
   - **Why we need it**: Gives the Manager and Administrator a visual dashboard (`OverviewPage`, `CopilotPage`, `ApprovalsPage`, `TasksExecutionPage`, `MonitoringPage`, `AuditLogsPage`, `McpGovernancePage`, `UserManagementPage`).
   - **Auth**: `AuthContext.tsx` stores JWT tokens in `sessionStorage` and `client.ts` automatically refreshes expired access tokens (`POST /api/v1/auth/refresh`).

2. **API Layer (`backend/src/app/api/v1/`)**:
   - **What it is**: FastAPI routers (`auth.py`, `stores.py`, `copilot.py`, `monitoring.py`, `executions.py`, `audit_logs.py`, `mcp.py`, `memory.py`, `admin_users.py`, `simulated/*`).
   - **Why we need it**: Receives HTTP requests, validates JSON input using **Pydantic** schemas, checks who the user is (`get_current_context` / `require_admin`), and calls the Service Layer.

3. **Service Layer (`backend/src/app/services/`)**:
   - **What it is**: The brain of the backend where business rules live (`monitoring_evaluators.py`, `autonomous_rule_engine.py`, `copilot_service.py`, `h_approval_service.py`, `memory_service.py`, `audit_service.py`).
   - **Why we need it**: Keeps business rules separate from HTTP routing and raw SQL.

4. **Repository Layer (`backend/src/app/repositories/`)**:
   - **What it is**: Helper classes (`conversation_repository.py`, `monitoring_repository.py`, `store_memory_repository.py`, etc.) that run SQLAlchemy queries against PostgreSQL.
   - **Why we need it**: Centralizes database queries and enforces store/organization scoping.

5. **Database (`PostgreSQL 16`, `store_manager`)**:
   - **What it is**: A relational database storing all users, stores, simulated retail data (POS/ERP/WMS/HR/Desk), monitoring findings, Copilot conversations, approvals, execution jobs, memories, and append-only `audit_logs`.
   - **Least-Privilege Runtime Role**: Migrations run as `postgres`, while the live API runs as `app_runtime` (which only has `SELECT/INSERT` — no `UPDATE/DELETE` — on `audit_logs`).

6. **Background Worker (`app.cli run-execution-worker`)**:
   - **What it is**: A separate Python CLI process (`autonomous_worker_service.py`) that polls PostgreSQL every 2 seconds for `queued` or `approved` jobs (`AUT-11` completion, `AUT-12`, `AUT-13`).
   - **Why we need it**: Long-running or post-approval executions don't block web HTTP requests, and the worker respects the store's **Pause Fence**.

---

## 3. Standard Request Lifecycle (Step-by-Step)
1. User clicks a button in React (e.g., **Run Monitoring Scan** on `MonitoringPage.tsx`).
2. `client.ts` sends `POST /api/v1/stores/{store_id}/monitoring/runs` with `Authorization: Bearer <access_token>`.
3. FastAPI dependency `get_current_context` verifies the JWT signature and checks store/org access.
4. `monitoring.py` router calls `MonitoringService.run_monitoring(...)`.
5. `monitoring_evaluators.py` reads simulated POS/WMS/ERP/HR tables via SQLAlchemy and computes deterministic findings.
6. Findings and an `audit_logs` record are committed to PostgreSQL.
7. FastAPI returns JSON (`200 OK`) and React Query updates the UI.

---

## 4. Copilot Workflow (LangGraph + Guardrails + Proposals)
1. User sends a message on `CopilotPage.tsx` → `POST /api/v1/copilot/conversations/{id}/messages`.
2. `copilot_service.py` loads conversation history + Feature 009 store memories + user preferences.
3. `CopilotGraph` (`copilot_graph.py`) runs a single-turn LangGraph `StateGraph`:
   - `load_context_and_catalog`: Builds **separate** `read_tools` and `write_tools` catalogs; scans for prompt-injection signals.
   - `guardrail_and_intent`: Checks `copilot_guardrails.py` (blocks off-topic & excluded activities like payroll), then asks Gemini to classify intent (`information_retrieval`, `analysis`, `planning`, `action`, `clarification`, `out_of_domain`).
   - **Routing**:
     - `retrieve_or_analyze` / `plan_node`: Can call **only `read_tools`** (max 3 rounds) and computes deterministic KPIs (`copilot_kpis.py`).
     - `propose_action_node`: Selects 1 authorized write tool, resolves SKU/Supplier/Warehouse codes to UUIDs, and drafts an `ActionProposal` (`pending_confirmation`). **Never executes the write.**
     - `clarify_or_decline_node`: Asks for missing parameters or politely declines out-of-domain requests.
4. `copilot_service.py` normalizes JSON (`_normalize_json_value`), saves user + assistant messages, proposal (if any), and `copilot.turn` audit log in PostgreSQL.
5. Later, clicking **Confirm Action**:
   - **A-type**: `CopilotToolExecutor.execute_non_h_action` executes immediately and verifies the DB record (or enters `reconciliation_required` on ambiguity).
   - **H-type**: `prepare_h_action` creates a `pending` `HApprovalRequest` on `/approvals` and waits for human approval.

