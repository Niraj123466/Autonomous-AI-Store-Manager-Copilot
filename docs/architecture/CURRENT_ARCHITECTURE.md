# Current System Architecture

> **Status**: Verified Phase 0 Historical Baseline (pre-Dynamic Analytics / pre-migration `0019`)
> **Note**: For the current Dynamic Analytics architecture (Milestones 0–7, migration `0019_copilot_analytics_views`, `analytics_readonly`, `previous_period` comparisons, and RLS restoration fix `54c056b`), see [`docs/architecture/DYNAMIC_ANALYTICS.md`](DYNAMIC_ANALYTICS.md) and the root [`README.md`](../../README.md).
> **Scope**: Backend, AI/Copilot, Frontend, Background Execution, and Local Deployment

---

## 0. Current Implemented Architecture (Latest — Migrations `0001`–`0019`)

This diagram reflects the **current implemented system**, including Dynamic Analytics (Milestones 0–7), previous-period comparisons, single-use analytics tickets, `analytics_readonly` role separation, caller `security_ctx` restoration (`54c056b`), Path A PII/UUID redaction (`aabe854`), bounded Gemini `429` retries, MCP governance, and `PolicyEngine`/`HApproval`. For full Dynamic Analytics details, see [`DYNAMIC_ANALYTICS.md`](DYNAMIC_ANALYTICS.md).

```mermaid
flowchart TB
  subgraph Client["Client (Browser)"]
    FE["React 19 + TypeScript + Vite<br/>(Manager & Administrator UI)"]
  end

  subgraph API["Backend API Trust Boundary (FastAPI)"]
    Auth["Auth & RBAC (deps.py)<br/>JWT + Refresh Rotation + security_ctx"]
    Graph["LangGraph CopilotGraph<br/>decide_copilot_route()"]
    PathA["Path A — Direct & MCP<br/>Internal Adapters (PII/UUID Redacted)<br/>+ Approved MCP (SSRF-Pinned HTTP)"]
    PathB["Path B — Dynamic Analytics<br/>(flag default=false; enabled in demo)<br/>AnalyticsQueryPlan -> Catalog Validator<br/>-> Parameterized SQL Compiler"]
    Gov["Governed Actions<br/>ActionProposal -> PolicyEngine<br/>-> HApproval -> Verification"]
    AnaSvc["AnalyticsService<br/>30s Single-Use Ticket + Audit<br/>+ Restore Caller security_ctx"]
  end

  subgraph LLM["External LLM Boundary (No DB Access / No Raw SQL)"]
    Provider["LLMProvider<br/>GeminiLLMProvider (bounded 429 retry)<br/>/ MockLLMProvider (tests)"]
  end

  subgraph Worker["Background Execution (Independent Process)"]
    ExecW["Execution Worker CLI<br/>FOR UPDATE SKIP LOCKED<br/>+ Lease Recovery & Retries"]
  end

  subgraph MCPExt["External Systems"]
    MCPSrv["Approved MCP Servers<br/>(Streamable HTTP, Fernet Creds)"]
  end

  subgraph PG["PostgreSQL 16 (Migrations 0001-0019)"]
    AppDB[("app_runtime Role<br/>FORCE RLS • NOBYPASSRLS<br/>Domain Tables • Conversations<br/>audit_logs • Tickets • Job Queue")]
    AnaDB[("analytics_readonly Role<br/>NOBYPASSRLS • NOINHERIT • Read-Only<br/>16 security_invoker Views<br/>+ fn_sales_inventory_window")]
  end

  subgraph Obs["Observability (Separate from Business Audit)"]
    Otel["Structured JSON Logs + OpenTelemetry<br/>(Optional Langfuse v4, off by default)"]
  end

  FE -->|"/api/v1/* (Bearer JWT)"| Auth
  Auth --> Graph
  Graph -->|"Classify / Plan / Synthesize<br/>(<untrusted_data>)"| Provider
  Graph -->|"Direct / MCP / flag=false"| PathA
  Graph -->|"Eligible analytics & flag=true"| PathB
  Graph -->|"Action intent"| Gov

  PathA -->|"SSRF-pinned JSON-RPC"| MCPSrv
  PathA --> AppDB
  PathB --> AnaSvc
  AnaSvc -->|"Issue Ticket + Audit<br/>Commit + Restore security_ctx"| AppDB
  AnaSvc -->|"Claim Ticket + transaction_read_only=on"| AnaDB

  Gov -->|"Persist Proposal / HApproval / Job"| AppDB
  ExecW -->|"Claim & Verify Jobs"| AppDB
  API -.-> Otel
  ExecW -.-> Otel
```

> **Implementation status notes:**
> - **Implemented:** FastAPI, React/TypeScript, PostgreSQL (`FORCE RLS`), `app_runtime`/`analytics_readonly` separation, LangGraph Copilot (Path A + Path B Dynamic Analytics), MCP Streamable HTTP registry, `MON-*`/`AUT-*`, `PolicyEngine`, `HApproval`, background worker CLI, Admin-only `Activity Builder`.
> - **Configurable (default off):** `COPILOT_DYNAMIC_ANALYTICS_ENABLED=false` (enabled via process env in the dedicated `store_manager_demo` demo setup), `LANGFUSE_ENABLED=false`.
> - **Not implemented / not used:** Redis, Celery, Weaviate/external vector DB, Kubernetes manifests.

---

## 1. Historical Phase 0 Baseline Architecture (Pre-Dynamic Analytics)

The Autonomous AI Store Manager is currently a modular monolith built with a **FastAPI** backend (synchronous SQLAlchemy 2.0 + PostgreSQL 15+), a **LangGraph + Google Gemini** conversational copilot, a **PostgreSQL-backed worker CLI** for autonomous execution, and a **React 19 + TypeScript** supervisor dashboard.

```mermaid
flowchart TB
    subgraph Client["Frontend (React 19 + Vite + Tailwind v4)"]
        UI["Supervisor Dashboard & Copilot UI\n(9 Pages, React Query Polling 15-30s)"]
        AuthCtx["AuthContext & StoreContext\n(sessionStorage JWTs)"]
    end

    subgraph API["Backend API (FastAPI - backend/src/app/main.py)"]
        Router["API v1 Router (/api/v1/*) + /health, /ready"]
        Deps["Auth & RBAC Deps (core/deps.py)\nJWT + UserSession + Store Scope"]
        CopilotSvc["CopilotService + CopilotGraph\n(LangGraph 6-Node Turn Orchestrator)"]
        ToolCat["CopilotToolCatalog + CopilotToolExecutor"]
        MonSvc["MonitoringService\n(MON-01, 05, 07, 09, 10)"]
        ExecSvc["AutonomousExecutionService + HApprovalService"]
        MCPSvc["MCPServerService + MCPToolService + ConfigSync"]
        MemSvc["MemoryService\n(User.preferences_json + StoreMemory)"]
        AuditSvc["AuditService (Append-only)"]
        SimAdapters["Simulated Adapters\n(POS, ERP, WMS, HR, TaskDesk, Clock/Replay)"]
    end

    subgraph Worker["Background CLI Worker (app/cli.py)"]
        ExecWorker["AutonomousWorkerService\n(SELECT FOR UPDATE SKIP LOCKED + Lease Recovery)"]
    end

    subgraph External["External Dependencies"]
        Gemini["Google Gemini API\n(google-genai SDK)"]
        MCPServers["External MCP Servers\n(Streamable HTTP JSON-RPC 2.0)"]
        PG[("PostgreSQL 15+\n(41 Tables, app_runtime role)")]
    end

    UI -->|"HTTPS/HTTP REST + Bearer JWT"| Router
    Router --> Deps
    Deps --> CopilotSvc & MonSvc & ExecSvc & MCPSvc & MemSvc & SimAdapters
    CopilotSvc --> ToolCat --> ToolExec["CopilotToolExecutor"]
    CopilotSvc -->|"Structured & Tool Calls"| Gemini
    ToolCat & ToolExec -->|"SSRF-Pinned HTTP"| MCPServers
    ToolCat & ToolExec --> SimAdapters
    CopilotSvc & MonSvc & ExecSvc & MCPSvc & MemSvc & SimAdapters --> AuditSvc
    AuditSvc & SimAdapters & MonSvc & ExecSvc & MCPSvc & MemSvc --> PG
    ExecWorker -->|"Poll & Lease Claim"| PG
    ExecWorker --> ExecSvc
```

---

## 2. Backend Architecture

### 2.1 Application Entry Point & Lifespan
- **Entry Point**: `backend/src/app/main.py` defines `create_app() -> FastAPI` and instantiates module-level `app = create_app()`.
- **Lifespan (`_lifespan`)**:
  - **Startup**: Reads `get_settings()`. If `settings.mcp_sync_on_startup` is `True` and `settings.mcp_servers_config_path` is set, opens a synchronous `SessionLocal()` session and runs `MCPConfigSyncService(settings=settings).sync_from_file(db)`.
  - **Shutdown**: No explicit shutdown hooks beyond `yield` cleanup.
  - **Background Tasks**: **None** are spawned inside FastAPI lifespan.
- **CLI Entry Point**: `backend/src/app/cli.py` (`main()`) provides operational subcommands: `bootstrap-admin`, `seed-demo`, `sync-mcp-config`, `rotate-mcp-credentials`, `purge-expired-conversations`, and `run-execution-worker` (`AutonomousWorkerService().run_loop(...)`).

### 2.2 API Routing Structure
`backend/src/app/api/router.py` mounts `v1` routers under `/api/v1` (while `health_router` is mounted at root `/health` and `/ready`):
- **Health**: `/health`, `/ready` (`api/v1/health.py`)
- **Auth**: `/api/v1/auth/{login,refresh,logout,me}` (`api/v1/auth.py`)
- **Admin Users**: `/api/v1/admin/users` (`api/v1/admin_users.py`)
- **Stores & Reference Data**: `/api/v1/stores`, `/api/v1/stores/{store_id}/{warehouses,skus,employees,sales}` (`api/v1/stores.py`)
- **User Preferences**: `/api/v1/users/me/preferences`, `/api/v1/users/{user_id}/preferences` (`api/v1/users.py`)
- **Audit Logs**: `/api/v1/audit-logs` (`api/v1/audit_logs.py`)
- **MCP Registry**: `/api/v1/mcp/servers/*`, `/api/v1/mcp/tools/*`, `/api/v1/mcp/config/sync` (`api/v1/mcp.py`)
- **Memory**: `/api/v1/memory/preferences`, `/api/v1/memory/stores/*` (`api/v1/memory.py`)
- **Copilot & Approvals**: `/api/v1/copilot/conversations/*`, `/api/v1/copilot/proposals/*`, `/api/v1/copilot/approvals/*` (`api/v1/copilot.py`)
- **Monitoring**: `/api/v1/stores/{store_id}/monitoring/*`, `/api/v1/monitoring/scheduled-runs` (`api/v1/monitoring.py`)
- **Autonomous Execution**: `/api/v1/stores/{store_id}/executions/*`, `/api/v1/executions/scheduled-runs` (`api/v1/executions.py`)
- **Simulated Systems**: `/api/v1/sim/stores/{store_id}/{pos,erp,wms,hr,desk,simulation}/*` (`api/v1/simulated/*.py`)

### 2.3 Service, Repository & Database Access Patterns
- **Database Engine (`backend/src/app/db/session.py`)**: Uses **synchronous** SQLAlchemy 2.0 (`create_engine(url, pool_pre_ping=True)` and `sessionmaker(autoflush=False, autocommit=False, expire_on_commit=False)`). No async DB driver is used.
- **Repositories (`backend/src/app/repositories/`)**: Mix of module-level functions (`user_repository.py`, `store_repository.py`) and class-based repositories (`MonitoringRepository`, `AutonomousExecutionRepository`, `ConversationRepository`, `ActionProposalRepository`, `HApprovalRepository`, `MCPServerRepository`, `MCPToolRepository`, `StoreMemoryRepository`). Newer repositories follow a **flush-only** pattern (`db.flush()`), leaving `db.commit()` to services/routers.
- **Concurrency Control**: Uses PostgreSQL row-level locking (`with_for_update()`, `SELECT ... FOR UPDATE SKIP LOCKED`, and `pg_insert(...).on_conflict_do_nothing(...)`).

### 2.4 Dependency Injection, Auth & Error Handling
- **DI (`backend/src/app/core/deps.py`)**:
  - `get_db()`: Yields synchronous `Session`.
  - `get_current_context()`: Extracts `Authorization: Bearer <jwt>`, decodes HS256 JWT (`core/security.py`), validates `UserSession` (`revoked_at IS NULL`, `expires_at > now`) and `User.is_active` in PostgreSQL, and returns `AuthenticatedContext(user, session)`.
  - `require_admin()`, `require_store_access()`, `require_store_scope()`: Enforce RBAC (`Administrator` vs `Manager`) and tenant/store boundaries; failures emit `authz.denied` audit events.
- **Error Handling (`backend/src/app/main.py`)**:
  - No custom HTTP/CORS/logging middleware is registered in `create_app()`.
  - Global exception handlers normalize `HTTPException`, `RequestValidationError`, `SimulatedSystemError` (`adapters/exceptions.py`), and unhandled `Exception` into `ErrorResponse(error=ErrorDetail(code, message, details))`.

---

## 3. AI & Copilot Architecture

### 3.1 LLM Provider Abstraction
- `backend/src/app/adapters/llm/base.py` defines `LLMProvider` (`typing.Protocol`) with `generate_structured(...)` and `generate_with_tools(...)`, plus frozen dataclasses (`LLMMessage`, `LLMToolDefinition`, `LLMToolCall`, `LLMUsage`, `LLMStructuredResult`, `LLMToolResult`).
- `GeminiLLMProvider` (`adapters/llm/gemini.py`) wraps `google-genai` (`genai.Client`), defaulting to `gemini-3.5-flash-lite` (`core/config.py`), with up to 2 retries on `TimeoutError` / HTTP `{429, 500, 502, 503, 504}`.
- `MockLLMProvider` (`adapters/llm/mock.py`) provides deterministic queue/handler mocks for testing.

### 3.2 LangGraph Orchestration & Request Lifecycle
`CopilotGraph` (`backend/src/app/services/copilot_graph.py`) compiles an **ephemeral single-turn** `StateGraph(CopilotState)` **without a checkpointer**. Multi-turn history (last 20 messages) is loaded from PostgreSQL `conversations` / `conversation_messages` by `CopilotService.submit_message()`.

```mermaid
sequenceDiagram
    autonumber
    actor User as Store Manager / Admin
    participant API as Copilot API (/messages)
    participant Svc as CopilotService
    participant Mem as MemoryService
    participant Graph as CopilotGraph (LangGraph)
    participant Guard as copilot_guardrails
    participant LLM as GeminiLLMProvider
    participant Cat as CopilotToolCatalog
    participant DB as PostgreSQL

    User->>API: POST /conversations/{id}/messages
    API->>Svc: submit_message(ctx, conv_id, content)
    Svc->>Guard: validate_and_sanitize_user_input()
    Svc->>Mem: retrieve_copilot_memory_context() (prefs + top 5 StoreMemory)
    Svc->>Graph: run_turn(user_message, history, memory_context)
    Graph->>Cat: build_catalog() -> (read_tools, write_tools)
    Graph->>Guard: check_domain_and_excluded_activities() + detect_prompt_injection_signals()
    Graph->>LLM: generate_structured(IntentClassification)
    alt out_of_domain or clarification
        Graph-->>Svc: clarify_or_decline_node -> assistant_response
    else information_retrieval / analysis / planning
        loop up to 3 rounds (_run_read_only_tool_loop)
            Graph->>LLM: generate_with_tools(read_tools only)
            opt tool_calls returned
                Graph->>Cat: execute_read_tool() -> Simulated or MCP
                Cat-->>Graph: wrap_untrusted_data(output) + copilot_kpis
            end
        end
        Graph-->>Svc: assistant_response + evidence + kpis
    else action
        Graph->>LLM: generate_structured(ActionProposalDraft)
        Graph-->>Svc: proposal_draft (no tool executed)
        Svc->>DB: Persist ActionProposal (status=pending_confirmation)
    end
    Svc->>DB: Persist ConversationMessage(s) + AuditLog
    Svc-->>API: Assistant turn + optional ActionProposal
```

### 3.3 Action Approval & Execution Lifecycle (Existing)
Write tools are **structurally excluded** from `_run_read_only_tool_loop`. Every write action follows a strict two-gate or three-gate lifecycle:

```mermaid
stateDiagram-v2
    [*] --> pending_confirmation: Copilot drafts ActionProposal
    pending_confirmation --> rejected: Manager/Admin rejects
    pending_confirmation --> expired: TTL elapsed (default 15m)
    pending_confirmation --> executing: Initiator confirms (A-type)
    pending_confirmation --> awaiting_h_approval: Initiator confirms (H-type)

    state "A-Type Execution (AUT-11, AUT-22, AUT-30, MCP-A)" as AType {
        executing --> completed: Tool executes + DB read-back verified
        executing --> failed: Domain/validation error
        executing --> reconciliation_required: Unexpected crash / indeterminate MCP
        reconciliation_required --> completed: Operator reconcile (confirm_completed)
        reconciliation_required --> failed: Operator reconcile (mark_failed)
    }

    state "H-Type Execution (AUT-12, AUT-13, MCP-H)" as HType {
        awaiting_h_approval --> h_approved: HApprovalService.approve_and_execute()
        awaiting_h_approval --> h_rejected: HApprovalService.reject_approval()
        h_approved --> h_executing: Atomic claim (execution_status=executing)
        h_executing --> completed: Execute + DB read-back verified
        h_executing --> reconciliation_required: Crash / indeterminate MCP
    }
```

### 3.4 Context, Memory & Guardrails
- **Memory (`memory_service.py`)**: Combines `User.preferences_json` and top 5 keyword-scored `StoreMemory` rows (capped at 4,000 chars total), injected into prompts as `<untrusted_data source="memory_context">`.
- **Guardrails (`copilot_guardrails.py`)**:
  - Input length/null-byte/control-char sanitization (`MAX_USER_INPUT_CHARS = 4000`).
  - Regex pre-checks for excluded activities (`AUT-14..21`, `AUT-23..29`, markdown pricing, payroll, etc.) and out-of-domain prompts.
  - `wrap_untrusted_data` isolates user input, history user messages, memory, MCP descriptions, and tool outputs inside `<untrusted_data>` tags (max 16,000 chars).
  - `detect_prompt_injection_signals` logs `copilot.injection_suspected` to `audit_logs` but is **telemetry-only** (does not block execution).

---

## 4. Frontend Architecture

- **Stack (`frontend/package.json`)**: React 19, TypeScript 5.7 (`strict: true`), Vite 6.1, React Router v7, `@tanstack/react-query` v5, Tailwind CSS v4, Lucide icons, Vitest + Testing Library.
- **State & Auth**:
  - `AuthContext.tsx`: Stores Bearer access/refresh tokens in `sessionStorage` (`asm_access_token`, `asm_refresh_token`). `api/client.ts` handles single-flight 401 token refresh (`POST /api/v1/auth/refresh`).
  - `StoreContext.tsx`: Locks `Manager` to `user.store_id`; allows `Administrator` to switch stores via `Header.tsx`.
  - Server state uses React Query with `15_000`–`30_000` ms `refetchInterval` polling.
- **Pages (`frontend/src/pages/`)**: All 9 pages are implemented against backend APIs:
  - `LoginPage.tsx`, `OverviewPage.tsx`, `CopilotPage.tsx`, `ApprovalsPage.tsx`, `TasksExecutionPage.tsx`, `MonitoringPage.tsx`, `AuditLogsPage.tsx`, `McpGovernancePage.tsx` (Admin), `UserManagementPage.tsx` (Admin).
  - *Missing from UI*: No Memory management page (`/api/v1/memory/*` has no frontend client), no Activity Builder, no Workflow DAG/step visualizer, and no Policy editor.

---

## 5. Deployment & Environment

- **No Docker/Compose files** exist in the repository.
- **Local Demo Setup (`README.md`)**: Runs as 3 local processes against PostgreSQL 15+ (`app_runtime` role):
  1. FastAPI API (`uvicorn app.main:app --port 8000`)
  2. Autonomous Execution Worker (`python -m app.cli run-execution-worker --poll-interval 2.0`)
  3. Vite Dev Server (`npm run dev -- --port 5173`, proxying `/api`, `/health`, `/ready` to `:8000`).

