# Autonomous AI Store Manager

**AI-assisted retail store operations platform with proactive monitoring, governed automation, human-in-the-loop approvals, and full-stack observability.**

![Python](https://img.shields.io/badge/Python-3.11%2B-3776AB?logo=python&logoColor=white)
![FastAPI](https://img.shields.io/badge/FastAPI-0.115%2B-009688?logo=fastapi&logoColor=white)
![PostgreSQL](https://img.shields.io/badge/PostgreSQL-16-4169E1?logo=postgresql&logoColor=white)
![React](https://img.shields.io/badge/React-19-61DAFB?logo=react&logoColor=black)
![TypeScript](https://img.shields.io/badge/TypeScript-5.7-3178C6?logo=typescript&logoColor=white)
![LangGraph](https://img.shields.io/badge/LangGraph-Orchestration-1C3C3C)
![OpenTelemetry](https://img.shields.io/badge/OpenTelemetry-Tracing%20%26%20Metrics-000000?logo=opentelemetry&logoColor=white)
![Docker](https://img.shields.io/badge/Docker-Compose-2496ED?logo=docker&logoColor=white)

Autonomous AI Store Manager helps supermarket managers and administrators monitor store health, investigate operational issues using natural language, automate routine tasks within deterministic rules, and govern high-impact decisions through formal human approval workflows.

---

## Overview

Retail store managers juggle disconnected operational signals—daily sales shortfalls, empty shelves, delayed supplier deliveries, understaffed shifts, and overdue tasks. Traditional dashboards only show data passively, while unconstrained AI chatbots risk hallucinating operational metrics or triggering unsafe actions.

This platform combines three capabilities inside one multi-tenant web application:

1. **AI Assistance** — A LangGraph-orchestrated Copilot grounded strictly in deterministic store tools and persisted memory rather than LLM guesswork.
2. **Operational Monitoring** — Automated checks across sales, stock, deliveries, staffing, and issue prioritization.
3. **Controlled Automation** — A PostgreSQL-backed execution engine that runs routine actions autonomously while pausing high-impact actions (such as purchase orders) until a manager formally approves them.

---

## Key Features

### 1. AI-Powered Store Assistant
- 6-intent LangGraph workflow: `information_retrieval`, `analysis`, `planning`, `action`, `clarification`, and `out_of_domain`.
- Deterministic business tool execution over simulated POS, ERP, WMS, HR, and Task Desk adapters.
- Conversation persistence, owner-scoped personal preferences, and store-scoped operational memory (`/api/v1/memory/*`).
- Structured action proposals separating read-only questions from state-changing actions.

### 2. Operational Monitoring
- Five implemented store monitoring activities:
  - `MON-01` — Sales performance monitoring
  - `MON-05` — Stock and shelf-availability monitoring
  - `MON-07` — Supplier delivery monitoring
  - `MON-09` — Shift staffing coverage monitoring
  - `MON-10` — Cross-issue urgency prioritization
- Pause/resume controls per store, finding lifecycle management (`open`, `acknowledged`, `resolved`, `dismissed`), and on-demand scans from the UI.

### 3. Autonomous Task Execution
- Five implemented autonomous activities: `AUT-11`, `AUT-12`, `AUT-13`, `AUT-22`, and `AUT-30`.
- Dedicated background worker polling PostgreSQL jobs independently of the API server.
- Per-store pause/resume controls, lease-based recovery, bounded retries, and manual reconciliation for uncertain outcomes.

### 4. Human Approval and Governance
- **Routine `[A]` actions** can execute automatically or after user confirmation within policy limits.
- **High-impact `[H]` actions** (such as `AUT-12` / `AUT-13` and purchase orders) create a formal `HApprovalRequest` and wait on `/approvals` until a manager explicitly approves or rejects them.
- Chat confirmation is intentionally separate from formal approval records.

### 5. Workflow and Policy Engine *(Extensibility Infrastructure)*
- Universal capability registry and deterministic policy engine evaluating execution permissions before mutating state.
- Declarative JSON DAG workflow engine (`WorkflowValidator`, restricted AST condition evaluator, scheduler, and step runner) backed by PostgreSQL queues.
- Underlying workflow and trigger APIs (`/api/v1/workflows/*`, `/api/v1/activities/nl-draft`) remain available as backend extensibility infrastructure. The visual Activity Builder UI is intentionally excluded from the primary Manager-facing navigation and demonstration flow.

### 6. MCP Integration
- Dynamic Streamable HTTP Model Context Protocol (MCP) registry for Administrators (`/mcp`).
- Supports **both** stateless MCP `2026-07-28` and stateful `2025-03-26` / `2025-06-18` / `2025-11-25` servers (automatic fallback handshake with `Mcp-Session-Id`).
- Discovered external tools default to **`pending_approval`**, **`inactive`**, and **`write`** classification (fail-closed) until explicitly governed by an Administrator.

### 7. Multi-Tenant Security
- Argon2id password hashing, short-lived JWT access tokens, and opaque refresh-token rotation with replay detection.
- `Administrator` and `Manager` RBAC enforced server-side.
- Organization- and store-level tenant isolation reinforced by PostgreSQL `FORCE ROW LEVEL SECURITY` (`app_runtime` role) and separate `analytics_readonly` ticket-based access.

### 8. Audit Logging and Observability
- Append-only business `audit_logs` with secret redaction and role/store visibility filtering.
- Structured JSON logging with request, trace, and span IDs.
- OpenTelemetry tracing and metrics across FastAPI, SQLAlchemy, HTTPX, background jobs, and workflows.
- Optional Langfuse v4 tracing integration (disabled by default until configured with credentials).

### 9. Administrator Capabilities
- Multi-store selector scoped to the administrator's organization.
- Manager provisioning, listing, and deactivation (`/users`).
- External MCP server registration, validation, tool discovery, approval, activation, and config sync (`/mcp`).
- Organization-wide audit log inspection and filtering (`/audit-logs`).

---

## System Architecture

The diagram below shows the current implemented architecture (migrations `0001`–`0019`, Dynamic Analytics Milestones 0–7, RLS stabilization `54c056b`), including trust boundaries between the LLM provider, application runtime role (`app_runtime`), and isolated analytics role (`analytics_readonly`).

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

> **Trust Boundaries:**
> - **LLM isolation:** `GeminiLLMProvider` never connects to PostgreSQL and never generates executable SQL. Untrusted tool outputs and analytics results are wrapped in `<untrusted_data>`.
> - **Application vs. Analytics DB separation:** Operational reads/writes use `app_runtime` under `FORCE ROW LEVEL SECURITY`. Dynamic Analytics queries execute strictly over a dedicated pooled `analytics_readonly` engine (`NOINHERIT`, zero `app_runtime` membership) using single-use 30-second tickets and `SET LOCAL transaction_read_only = on`. After committing the ticket on `app_db`, the caller's original transaction-scoped `security_ctx` is restored.
> - **Feature flag:** `COPILOT_DYNAMIC_ANALYTICS_ENABLED` defaults to `false` in `backend/src/app/core/config.py` and is enabled only via process-level configuration in the dedicated demo environment.
> - **No Redis / Weaviate / Kubernetes:** Queuing, scheduling, memory, and analytics run directly on PostgreSQL.

### How a Request Flows
1. A **Manager** or **Administrator** interacts with the **React** dashboard, which calls `/api/v1/*` on **FastAPI** (proxied in development by Vite or in Docker by Nginx).
2. FastAPI authenticates the JWT, sets transaction-scoped PostgreSQL `security_ctx` (`organization_id`, `store_id`, `actor_role`), and routes the request to the appropriate service layer.
3. Read/analysis queries and Copilot messages invoke deterministic business adapters or approved read-only MCP tools; PostgreSQL `FORCE RLS` enforces tenant isolation at the database boundary.
4. State-changing or high-impact requests create `ActionProposal` / `HApprovalRequest` records or enqueue jobs in PostgreSQL for the independent **background worker** to claim and process.
5. Technical telemetry (structured logs, OpenTelemetry traces/metrics, and propagated trace IDs) flows separately from append-only business `audit_logs`.

---

## Technology Stack

| Technology | Purpose |
|---|---|
| **React 19, TypeScript 5.7, Vite 6** | Single-page supervisor dashboard with self-hosted Inter Variable font |
| **Tailwind CSS v4** | Utility-first styling and shared typography tokens |
| **TanStack Query v5** | Server-state caching, invalidation, and mutation lifecycle feedback |
| **FastAPI, Python 3.11+, Pydantic v2** | REST API, dependency injection, request/response validation |
| **PostgreSQL 16** | Primary relational store, `FORCE ROW LEVEL SECURITY`, job queue, audit logs |
| **SQLAlchemy 2.0, Alembic** | ORM, transaction management, schema migrations (`0001`–`0019`) |
| **LangGraph & Google Gemini (`google-genai`)** | 6-intent conversational Copilot orchestration and LLM provider (`MockLLMProvider` for tests) |
| **MCP (Streamable HTTP)** | Dynamic integration with external tool servers (`2026-07-28` and `2025-x`) |
| **OpenTelemetry & JSON Logging** | Request/trace/span correlation, tracing, and metrics |
| **Langfuse v4** *(optional)* | Optional LLM trace export sharing the OpenTelemetry `TracerProvider` |
| **Docker & Docker Compose** | Containerized local stack (PostgreSQL, migrate, backend, worker, Nginx frontend) |
| **Pytest, Vitest, Ruff, Mypy** | Backend/frontend tests, linting, and strict static type checking |

*Note: Redis, Celery, and external vector databases are not used in this project; queuing and scheduling are backed directly by PostgreSQL.*

---

## Application Screens and User Roles

| Route | Screen | Roles | Purpose |
|---|---|---|---|
| `/login` | Sign-In | Public | Email/password authentication |
| `/` | Store Overview | Manager, Admin | Daily sales, stock, staffing, issue summary, pause/resume controls |
| `/copilot` | AI Copilot | Manager, Admin | Conversational store assistant and action proposals |
| `/approvals` | Approvals | Manager, Admin | Formal `HApprovalRequest` queue (approve/reject) |
| `/tasks` | Tasks & Progress | Manager, Admin | Automated job progress, store tasks, maintenance requests, alerts |
| `/monitoring` | Store Monitoring | Manager, Admin | Automated findings (`MON-01/05/07/09/10`) and on-demand scans |
| `/audit-logs` | Audit Logs | Manager, Admin | Append-only operational and security activity log |
| `/mcp` | Connected Systems (MCP) | **Admin only** | Register/validate MCP servers, discover/approve/activate tools |
| `/users` | User Management | **Admin only** | Provision, list, and deactivate Manager accounts |

- **Manager**: Scoped to one assigned store; cannot access `/mcp`, `/users`, or other stores.
- **Administrator**: Scoped to their organization; can switch between stores in their organization, manage users, govern MCP integrations, and view organization-wide audit logs.
- **Activity Builder**: Backend workflow APIs and the **Admin-only** `/activity-builder` route remain available in the Administrator sidebar (`adminOnly: true`). Store Managers cannot access Activity Builder.

---

## AI Copilot Architecture

The Copilot ([`backend/src/app/services/copilot_graph.py`](backend/src/app/services/copilot_graph.py)) is designed to answer operational questions accurately without letting the LLM fabricate store figures:

```mermaid
flowchart TB
  Start(["START"]) --> Load["load_context_and_catalog<br/>Build scoped read/write tool catalogs"]
  Load --> Guard["guardrail_and_intent<br/>Regex guardrails + 6-intent classifier + decide_copilot_route()"]

  Guard -->|"information_retrieval / analysis (Path A / MCP)"| Retrieve["retrieve_or_analyze<br/>Bounded read-only tool loop"]
  Guard -->|"novel analytics & flag=true (Path B)"| Dynamic["dynamic_analytics_node<br/>AnalyticsQueryPlan -> Validate -> Compile -> Ticketed SQL"]
  Guard -->|"planning"| Plan["plan_node<br/>Bounded read-only tool loop"]
  Guard -->|"action"| Propose["propose_action_node<br/>Creates ActionProposal / HApproval"]
  Guard -->|"clarification / out_of_domain"| Clarify["clarify_or_decline_node<br/>No tools invoked"]

  Retrieve --> End(["END"])
  Dynamic --> End
  Plan --> End
  Propose --> End
  Clarify --> End
```

- **Catalog & Context Loading (`load_context_and_catalog`)**: Queries built-in simulated adapters plus only **approved, active, healthy** MCP tools, splitting them into separate `read_tools` and `write_tools` pools under PostgreSQL RLS.
- **Guardrail & Intent Node (`guardrail_and_intent`)**: Deterministic regex checks in `copilot_guardrails.py` block prompt-injection markers and excluded activities before the LLM classifies the message into one of 6 intents (`information_retrieval`, `analysis`, `planning`, `action`, `clarification`, `out_of_domain`).
- **Deterministic Server-Side Routing (`decide_copilot_route`)**:
  - `clarification` / `out_of_domain` → `clarify_or_decline_node` (no tools invoked).
  - `action` → `propose_action_node` (persisted `ActionProposal` / formal `HApprovalRequest` for `[H]` actions; LLM cannot force Dynamic Analytics for actions).
  - `planning` → `plan_node` (read-only tools only, bounded to `max_rounds=4`).
  - Active approved MCP tool matches (parameter-aware) & direct single-capability internal lookups → `retrieve_or_analyze` (Path A, `max_rounds=4`).
  - Novel analytical questions when `COPILOT_DYNAMIC_ANALYTICS_ENABLED=true` → `dynamic_analytics_node` (Path B). When the flag is `false` (the default), all read/analysis turns remain on Path A.
- **Dynamic Analytics (Path B — opt-in, default `false`)**: Translates eligible questions into a strict Pydantic `AnalyticsQueryPlan` (never raw SQL), validates against 17 allowlisted datasets (16 curated `security_invoker=true` views + `analytics.fn_sales_inventory_window`), compiles parameterized SQL (including `previous_period` comparisons with exact `Decimal` deltas), executes via single-use 30s tickets on the isolated `analytics_readonly` pool (restoring caller `security_ctx` after commit), enforces `HAVING COUNT(*) >= 5` on confidential aggregation-only datasets, and guards verified reporting-period dates/years. See [`docs/architecture/DYNAMIC_ANALYTICS.md`](docs/architecture/DYNAMIC_ANALYTICS.md) for the full technical deep dive.
- **Provider Abstraction & Retry Bounds**: Uses `GeminiLLMProvider` (default model `gemini-3.5-flash-lite`, honoring HTTP `429` `Retry-After`/`retryDelay` capped at `10s`, max `2` retries) in live mode and `MockLLMProvider` for deterministic unit tests.
- **Prompt-Injection & Privacy Boundaries**: External records and MCP tool outputs are serialized inside `<untrusted_data>` delimiters. Path A `sim.task_desk.list_complaints` strips `customer_name` and `description` (preserving safe injection-signal audit labels), and `sim.erp.list_purchase_orders` enriches store-scoped SKU/supplier names while stripping internal UUIDs.
- **Conversation & Memory Persistence**: Conversations, messages, personal preferences, and store-scoped memories are persisted in PostgreSQL under RLS.

---

## Security and Governance

- **Authentication**: Argon2id password hashes, short-lived JWT access tokens (`ACCESS_TOKEN_TTL_MINUTES`, default `15`), and opaque refresh tokens (`REFRESH_TOKEN_TTL_DAYS`, default `7`) rotated on each refresh with replay detection.
- **Authorization & Tenant Isolation**: Server-side RBAC dependencies (`require_admin`, `require_store_access`) plus transaction-scoped `security_ctx` bootstrap and **PostgreSQL `FORCE ROW LEVEL SECURITY`** across tenant/store tables.
- **Database Role Separation**:
  - `MIGRATION_DATABASE_URL` — schema owner for Alembic migrations and bootstrap/seed CLI commands.
  - `DATABASE_URL` (`app_runtime`) — restricted runtime role (`NOBYPASSRLS`) used by FastAPI and the worker.
  - `ANALYTICS_DATABASE_URL` (`analytics_readonly`) — isolated read-only role for ticket-based `analytics.*` views (no fallback to runtime credentials).
- **MCP SSRF & Credential Protection**:
  - URL validator blocks embedded credentials, metadata IPs, and private/loopback networks by default (`MCP_ALLOW_PRIVATE_NETWORKS=false`).
  - DNS resolution pins resolved IPs while preserving `Host` and TLS SNI; HTTP redirects are disabled.
  - Write-only Bearer secrets are encrypted at rest with Fernet (`MCP_CREDENTIALS_ENCRYPTION_KEY`) with key-rotation support.
- **Audit Logging**: Append-only `audit_logs` records security, login, approval, monitoring, autonomous execution, and MCP events with recursive secret redaction.

---

## Autonomous Execution and Workflow Processing

- **Monitoring vs. Autonomous Execution**: Monitoring (`MON-*`) detects and prioritizes issues without mutating operational records. Autonomous execution (`AUT-*`) processes eligible actions within deterministic policy rules.
- **Capability Registry & Policy Engine**: Capabilities declare metadata, risk level, and schemas; the deterministic `PolicyEngine` evaluates rules before executing internal or external capabilities.
- **PostgreSQL-Backed Job Queue**: Both autonomous execution jobs and workflow steps are queued in PostgreSQL tables and processed by the independent worker CLI (`python -m app.cli run-execution-worker`).
- **Concurrency Safety**: Workers claim queued work using PostgreSQL `FOR UPDATE SKIP LOCKED` with lease timeouts, preventing multiple worker instances from double-claiming the same job while supporting crash recovery and bounded retries.
- **Formal Human Approval**: High-impact actions pause in `awaiting_approval` until a manager approves them on `/approvals`, which re-queues execution for the worker rather than running mutations inline from the HTTP request.

---

## Observability

The observability layer (`backend/src/app/observability/`) is built separately from business audit logs:

- **Business audit logs** (`audit_logs`) answer *who did what business action and what the outcome was* (visible to users/admins in `/audit-logs`).
- **Technical observability** answers *how the system behaved*:
  - Structured JSON logging (`LOG_FORMAT=json`, `LOG_LEVEL=INFO`) enriched with `request_id`, `trace_id`, and `span_id`.
  - OpenTelemetry tracing and metrics (`OTEL_ENABLED=true`, optional OTLP export via `OTEL_EXPORTER_OTLP_ENDPOINT`) across FastAPI, SQLAlchemy, HTTPX, the worker loop, and workflows.
  - Trace context propagation across queued background jobs and workflow steps (`propagation.py`).
  - Automatic redaction of sensitive keys and payloads (`redaction.py`); AI prompt/output capture is off by default (`OBSERVABILITY_CAPTURE_AI_CONTENT=false`).
  - **Optional Langfuse v4 integration** (`LANGFUSE_ENABLED=false` by default): shares the active OpenTelemetry `TracerProvider` when enabled with `LANGFUSE_PUBLIC_KEY` and `LANGFUSE_SECRET_KEY`. Live export to Langfuse Cloud/self-hosted requires real credentials and is not active by default.

---

## Demo Environment

When `seed-demo` is executed (strictly restricted to `APP_ENV` in `development`, `demo`, or `test`), it idempotently seeds **simulated** supermarket operational data inside `demo-org`:

- **Organization**: `demo-org` (*Demo Supermarket Organization*)
- **Store**: `STORE-001` (*FreshMart Flagship Store #001*)
- **Warehouses**: 2 (`WH-001` Main Backroom, `WH-002` Secondary Overflow)
- **Catalog & Staff**: 20 SKUs (`SKU-001`–`SKU-020`), 7 employees (`EMP-001`–`EMP-007`)
- **Operational Data**: 14 days of sales history, simulated clock, POS targets, ERP suppliers/PO/PR, WMS inventory balances, HR shifts, Task Desk items, and initial policy records
- **Demo Accounts** *(no passwords stored in source code)*:
  - **Manager**: `manager@demo.example.com` (password read from `DEMO_MANAGER_PASSWORD` in `.env`)
  - **Administrator**: configured by `BOOTSTRAP_ADMIN_EMAIL` (default `admin@example.com`, password read from `BOOTSTRAP_ADMIN_PASSWORD` in `.env`)

> **Tip for local demos**: `bootstrap-admin` defaults `BOOTSTRAP_ORG_CODE` to `org-primary` in `.env.example`. Set `BOOTSTRAP_ORG_CODE=demo-org` and `BOOTSTRAP_ORG_NAME="Demo Supermarket Organization"` in your local `.env` before running `bootstrap-admin` so the Administrator belongs to the same organization as the seeded `STORE-001` demo store.

All POS, ERP, WMS, HR, and Task Desk integrations run against **simulated PostgreSQL-backed adapters**, not live third-party retail systems.

---

## Getting Started

### Prerequisites
- **Docker & Docker Compose** *(recommended)*, or **Python 3.11+**, **Node.js 20+**, and **PostgreSQL 15+** for running natively
- Optional **Gemini API key** (`GEMINI_API_KEY`) for live AI Copilot chat

### Option A — Docker Compose (Recommended)

1. **Clone and configure environment variables**:
   ```bash
   git clone <repository-url>
   cd autonomous-store-manager
   cp .env.example .env
   ```
   Edit `.env` to set strong local values for `POSTGRES_PASSWORD`, `APP_RUNTIME_PASSWORD`, `ANALYTICS_READONLY_PASSWORD`, `JWT_SECRET_KEY` (32+ random characters), `BOOTSTRAP_ADMIN_PASSWORD`, `DEMO_MANAGER_PASSWORD`, and optional `GEMINI_API_KEY`. For local demo alignment, also set `BOOTSTRAP_ORG_CODE=demo-org`.

2. **Start the stack** (`postgres`, `migrate`, `backend`, `worker`, `frontend`):
   ```bash
   docker compose up --build -d
   ```
   The one-shot `migrate` service automatically runs `alembic upgrade head` before `backend` and `worker` start. *(If local PostgreSQL already uses port `5432`, set `POSTGRES_PORT=5433` in `.env`.)*

3. **Provision initial Admin and optional demo data**:
   ```bash
   docker compose run --rm backend python -m app.cli bootstrap-admin
   docker compose run --rm backend python -m app.cli seed-demo
   ```

4. **Check services**:
   ```bash
   docker compose ps
   docker compose logs -f backend worker
   ```
   - **Frontend Dashboard**: `http://localhost:5173`
   - **Backend Health / Readiness**: `http://localhost:8000/health` and `http://localhost:8000/ready`
   - **OpenAPI Docs**: `http://localhost:8000/docs`
   - **Worker**: Runs `python -m app.cli run-execution-worker --poll-interval 2.0` as an independent polling process (no HTTP healthcheck).

5. **Stop the application**:
   ```bash
   docker compose down
   ```
   *(Add `-v` only if you intentionally want to delete the `postgres_data` volume.)*

### Option B — Local Processes (Development)

```bash
# Terminal 1 — Backend API (after provisioning DB roles & running alembic upgrade head)
cd backend
.venv/bin/uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload

# Terminal 2 — Background Worker
cd backend
.venv/bin/python -m app.cli run-execution-worker --poll-interval 2.0

# Terminal 3 — Frontend SPA (proxies /api, /health, /ready to :8000)
cd frontend
npm install
npm run dev -- --host 127.0.0.1 --port 5173
```

> **Development vs. Production**: `.env` files, `seed-demo`, and `backend/scripts/provision_local_db_roles.sql` are intended strictly for local development and demos. Production deployments require `APP_ENV=production`, a secrets manager, TLS (`sslmode=require`), distinct `app_runtime` and `analytics_readonly` roles, and `ANALYTICS_DATABASE_URL` configured (validated at startup by `Settings.validate_startup()`).

---

## Project Structure

```text
autonomous-store-manager/
├── backend/
│   ├── alembic/versions/        # Database migrations (0001–0019)
│   ├── scripts/                 # Local DB role provisioning & demo smoke script
│   ├── src/app/
│   │   ├── adapters/            # LLM (Gemini/Mock), MCP Streamable HTTP, simulated retail systems
│   │   ├── api/v1/              # FastAPI routers (/auth, /stores, /copilot, /monitoring, /mcp, ...)
│   │   ├── core/                # Settings validation, JWT/Argon2 security, RBAC dependencies
│   │   ├── db/                  # SQLAlchemy session factories & transaction security_ctx helpers
│   │   ├── models/              # ORM models (tenants, POS/ERP/WMS/HR, Copilot, workflows, MCP)
│   │   ├── observability/       # JSON logging, OpenTelemetry, trace propagation, redaction, Langfuse
│   │   ├── repositories/        # Data-access layer
│   │   ├── schemas/             # Pydantic request/response contracts
│   │   └── services/            # Business logic, LangGraph Copilot, monitoring, policy, workflows
│   └── tests/                   # Unit & PostgreSQL integration tests
├── docker/postgres/             # PostgreSQL role initialization script
├── frontend/
│   ├── src/
│   │   ├── api/                 # Typed REST client modules
│   │   ├── components/          # Shared UI (Button, ConfirmModal, layout, badges, errors)
│   │   ├── context/             # Auth, Store, and accessible Toast notification providers
│   │   ├── pages/               # Dashboard screens (Overview, Copilot, Approvals, Tasks, MCP, ...)
│   │   └── utils/               # Display formatting helpers
│   └── tests/                   # Vitest + React Testing Library suites
├── docs/                        # Architecture notes and QA reports
├── docker-compose.yml           # Full local multi-container stack
└── README.md
```

---

## Testing and Quality

### Backend
```bash
cd backend

# Lint and strict type checking
.venv/bin/ruff check src tests scripts/smoke_test_demo.py
.venv/bin/mypy src/app

# Unit tests (no PostgreSQL required)
.venv/bin/pytest tests/unit -v

# Integration tests (requires an isolated PostgreSQL test DB migrated to head)
TEST_DATABASE_URL="postgresql+psycopg://<OWNER>:<PASS>@localhost:5432/store_manager_test" \
TEST_RUNTIME_DATABASE_URL="postgresql+psycopg://app_runtime:<PASS>@localhost:5432/store_manager_test" \
TEST_ANALYTICS_DATABASE_URL="postgresql+psycopg://analytics_readonly:<PASS>@localhost:5432/store_manager_test" \
.venv/bin/pytest tests/integration -v
```

*(Never run integration tests against the main demo database; use a dedicated test database whose name contains `test`.)*

### Frontend
```bash
cd frontend
npm test
npx tsc --noEmit
npm run build
```

---

## Current Limitations and Future Scope

- **Simulated retail systems**: POS, ERP, WMS, HR, and Task Desk use PostgreSQL-backed simulated adapters rather than live external retail ERP/POS vendors.
- **External MCP servers**: Streamable HTTP MCP servers (`2026-07-28` and `2025-x`) are supported; local `stdio` CLI MCP servers are intentionally excluded. Some admin controls (such as overriding MCP tool `read_only`/`write` classification via `PATCH /api/v1/mcp/tools/{id}/classification` and editing existing workflow trigger cron/event filters via `PATCH /api/v1/workflows/triggers/{id}`) are currently API-only.
- **Copilot domain guardrails & external MCP tools**: The intent classifier prioritizes core supermarket operations and may classify unrelated external MCP requests (such as software documentation wikis) as `out_of_domain`.
- **Langfuse live export**: Optional Langfuse v4 integration is wired into the codebase and disabled by default (`LANGFUSE_ENABLED=false`); live export requires configured credentials and is not verified against a live Langfuse instance in this repository.
- **Intentionally deferred**: RAG/document retrieval pipelines, real-time voice interfaces, and Kubernetes deployment manifests are not implemented.

---

## Dedicated Demo Setup & Verified Environment

For live interviews/demos, use an isolated **`store_manager_demo`** database (preserving `store_manager` and `store_manager_test`):

- **Database:** `store_manager_demo` migrated to `0019_copilot_analytics_views` (16 `security_invoker=true` analytics views + `analytics.fn_sales_inventory_window`).
- **Roles:** `app_runtime` (RLS-enforced runtime) and `analytics_readonly` (`NOBYPASSRLS`, non-superuser, zero `app_runtime` membership).
- **Feature Flag:** Keep `COPILOT_DYNAMIC_ANALYTICS_ENABLED=false` as the global default in `config.py` / `backend/.env`; enable `COPILOT_DYNAMIC_ANALYTICS_ENABLED=true` **only** via process-level env vars for the demo backend.
- **URLs:** Frontend `http://127.0.0.1:5173` (Vite proxies `/api`, `/health`, `/ready` to `http://127.0.0.1:8000`).
- **Demo Accounts** *(passwords in `backend/.env` only, never committed)*: Administrator (`admin@example.com`) and Manager (`manager@demo.example.com`).
- **Detailed Runbooks:**
  - [Dynamic Analytics Architecture (`docs/architecture/DYNAMIC_ANALYTICS.md`)](docs/architecture/DYNAMIC_ANALYTICS.md)
  - [Historical Phase 0 Baseline (`docs/architecture/CURRENT_ARCHITECTURE.md`)](docs/architecture/CURRENT_ARCHITECTURE.md)
  - [Copilot Demo Query Playbook (`docs/presentation/COPILOT_DEMO_QUERY_PLAYBOOK.md`)](docs/presentation/COPILOT_DEMO_QUERY_PLAYBOOK.md)
  - [Local Demo Readiness (`docs/testing/LOCAL_DEMO_READINESS.md`)](docs/testing/LOCAL_DEMO_READINESS.md)
  - [Backend Setup Guide (`backend/README.md`)](backend/README.md)

---

## Engineering Highlights

- **Defense-in-depth multi-tenancy**: Combines server-side RBAC, transaction-scoped `security_ctx`, PostgreSQL `FORCE ROW LEVEL SECURITY`, and an isolated `analytics_readonly` database role.
- **Safe AI tool execution**: Structural separation of `read_tools` and `write_tools`, formal `HApprovalRequest` gating for high-impact actions, and `<untrusted_data>` wrapping for prompt-injection defense.
- **Protocol-flexible governed MCP**: Supports both stateless `2026-07-28` and stateful `2025-x` Streamable HTTP servers with DNS-pinned SSRF protection, Fernet encryption at rest, and fail-closed `pending_approval` + `write` defaults.
- **Reliable background execution**: Independent worker process using PostgreSQL `FOR UPDATE SKIP LOCKED`, lease recovery, bounded retries, and propagated OpenTelemetry trace context.
- **Manager-friendly UX**: Self-hosted **Inter Variable** typography, clear visual hierarchy, accessible `aria-live` toast notifications, and reusable `Button` components with action-specific loading labels and duplicate-submission protection.
