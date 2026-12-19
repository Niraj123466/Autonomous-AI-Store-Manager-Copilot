# Autonomous AI Store Manager

Local demo & supervisor platform for an AI-assisted retail store operations manager built with **FastAPI**, **PostgreSQL**, **LangGraph / Google Gemini**, and **React + TypeScript + Vite**.

---

## Implemented Features

| Feature | Status | Notes |
|---|---|---|
| **001 — Platform Foundation & Multi-Manager Access** | Implemented | JWT + refresh-token rotation, RBAC (`Administrator` / `Manager`), org/store isolation, append-only `audit_logs` |
| **002 — Simulated Operational Systems** | Implemented | POS, ERP, WMS, HR, Task/Service Desk, simulated clock, deterministic event replay |
| **003 — Dynamic MCP Tool Registry** | Implemented | Streamable HTTP MCP transport, schema/SSRF validation, Fernet credential encryption, admin approval |
| **004 — Conversational Copilot** | Implemented | 6-intent LangGraph workflow (including `clarification`), `GeminiLLMProvider` (`gemini-3.5-flash-lite`) & `MockLLMProvider`, `ActionProposal` & `HApprovalRequest` |
| **005 — Proactive Monitoring** | Implemented | `MON-01` (sales), `MON-05` (stock), `MON-07` (deliveries), `MON-09` (staffing), `MON-10` (prioritization) |
| **006 — Autonomous Execution** | Implemented | `AUT-11`, `AUT-12` (H), `AUT-13` (H), `AUT-22`, `AUT-30`, PostgreSQL-backed worker, pause/resume |
| **007 — Supervisor Dashboard** | Implemented | React SPA (Store Overview, AI Copilot, Approvals, Tasks & Execution, Monitoring, Audit Logs, MCP Governance, User Management) |
| **009 — Manager & Store Memory** | Implemented | Owner-only personal preferences + store-scoped operational memory APIs (`/api/v1/memory/*`) & Copilot retrieval |
| **Phase 1 — DB Security, RLS & Analytics Isolation** | Implemented | `security_ctx` auth bootstrap & transaction-scoped context, PostgreSQL `FORCE ROW LEVEL SECURITY`, `analytics_readonly` single-use ticket isolation, `activity_definitions`/`activity_versions`, worker `lifecycle_stage` preservation (`0009`–`0014`) |
| **Phase 2 — Universal Capability Registry & Policy Engine** | Implemented | 19-dimension `UniversalCapabilityContract`, 5-state lifecycle & schema drift, deterministic `PolicyEngine` + `FinancialResolver`, governed `CapabilityExecutionService`, cryptographic `HApprovalRequest` binding (`0015`–`0016`) |
| **Phase 3 — Workflow Engine & Activity Builder (C.1–C.6)** | Implemented | Declarative JSON DAG engine (`WorkflowValidator`, restricted AST expression evaluator, `WorkflowDAGAdvancer`, `WorkflowStepRunner`), PostgreSQL `SKIP LOCKED` step queue & scheduler (`0017`–`0018`), `WorkflowEventDispatcher` wired to `MonitoringService`/`EventReplayService`, REST APIs (`/api/v1/workflows*`, `/api/v1/activities/nl-draft`), React Visual + Natural-Language Activity Builder & Trigger Management UI (`/activity-builder`) |

---

## System Architecture

```mermaid
flowchart LR
  User["Manager / Administrator"] --> UI["React + Vite Dashboard (:5173)"]
  UI -->|"REST /api/v1/*"| API["FastAPI Backend (:8000)"]
  API --> Auth["Auth & RBAC (JWT + Refresh Rotation)"]
  API --> Copilot["CopilotService & LangGraph"]
  Copilot --> LLM["GeminiLLMProvider / MockLLMProvider"]
  Copilot --> Mem["MemoryService (Preferences + StoreMemory)"]
  Copilot --> MCP["MCPToolService (Streamable HTTP + SSRF/Fernet)"]
  Copilot --> Exec["CopilotToolExecutor & HApprovalService"]
  API --> Mon["MonitoringService (MON-01, 05, 07, 09, 10)"]
  API --> Auto["AutonomousExecutionService"]
  Worker["AutonomousWorkerService CLI (SIGTERM + Recovery)"] -->|"SKIP LOCKED"| DB
  Worker --> WF["Workflow Engine (Validator, DAG, Scheduler, NL Builder)"]
  Worker --> Auto
  API --> WF
  API --> AnaSvc["AnalyticsService (Curated Views)"]
  Mon -->|"monitoring.finding.created"| WF
  WF --> CES["CapabilityExecutionService & PolicyEngine"]
  CES --> Sim["Simulated Adapters (POS, ERP, WMS, HR, Task Desk)"]
  Exec --> Sim
  Mon --> Sim
  Auto --> Sim
  Auth -->|"security_ctx.* + set_context()"| DB[("PostgreSQL 16 (app_runtime + FORCE RLS)")]
  Copilot --> DB
  Mon --> DB
  Auto --> DB
  Sim --> DB
  AnaSvc -->|"Single-use ticket + security_invoker"| AnaDB[("PostgreSQL 16 (analytics_readonly)")]
  AnaDB -.->|"analytics.* views"| DB
  DB --> Act["activity_definitions & activity_versions"]
  DB --> Audit["Append-Only audit_logs"]
```

- **Presentation Layer (`frontend/`)**: React 19 + TypeScript + Vite SPA proxying `/api`, `/health`, and `/ready` to FastAPI.
- **API & Security Layer (`backend/src/app/api/`, `core/`, `db/security_context.py`)**: Enforces Argon2id password hashing, JWT + refresh-token rotation, `Administrator` vs `Manager` RBAC, and `security_ctx` authentication bootstrap (`authenticate_login`, `authenticate_session`, `authenticate_refresh_token`) plus transaction-scoped `security_ctx` context (`organization_id`, `store_id`, `actor_role`, `scope_mode`) for fail-closed tenant/store isolation.
- **Database Isolation & Roles (`backend/alembic/versions/0009`–`0014`)**:
  - **PostgreSQL `FORCE ROW LEVEL SECURITY` (`0011`)**: Enforced across tenant- and store-scoped tables so runtime queries only see rows matching the active transaction's `security_ctx`.
  - **Dedicated Role Separation**: `app_runtime` (`DATABASE_URL`) handles normal runtime reads/writes under `FORCE RLS`; `analytics_readonly` (`ANALYTICS_DATABASE_URL`, `NOBYPASSRLS`, `NOINHERIT`, zero `app_runtime` membership) handles isolated analytics queries; schema migrations and cross-tenant maintenance use `MIGRATION_DATABASE_URL`.
  - **Ticket-Based Analytics Isolation (`0012`, `AnalyticsService`)**: `AnalyticsService` issues single-use, short-lived `analytics_tickets` and executes queries over curated `analytics.*` `security_invoker` views on the dedicated `analytics_readonly` pool (fail-closed if `ANALYTICS_DATABASE_URL` is unset or reuses runtime/migration credentials).
  - **Activity Definitions (`0013`)**: `activity_definitions` and `activity_versions` catalog the 10 seeded legacy `MON-*` and `AUT-*` activities.
- **AI & Orchestration Layer (`copilot_*.py`)**: 6-intent LangGraph workflow (`information_retrieval`, `analysis`, `planning`, `action`, `clarification`, `out_of_domain`) with structural read/write tool separation, prompt-injection boundaries (`<untrusted_data>`), and `GeminiLLMProvider` (`gemini-3.5-flash-lite`) / `MockLLMProvider`.
- **Execution, Approval & Persistence (`monitoring_*.py`, `autonomous_*.py`, `h_approval_service.py`)**: `[A]`-type actions execute within policy after confirmation; `[H]`-type actions (`AUT-12`, `AUT-13`) require formal approval on `/approvals` before mutating simulated ERP/WMS state; the PostgreSQL-backed worker (`run-execution-worker`) handles graceful `SIGTERM`/`SIGINT` shutdown, rollback-and-retry recovery, and claims jobs via `security_ctx.worker_claim_next_job` while preserving `lifecycle_stage` (`0014`), and all operations write to append-only `audit_logs`.
- **Startup Configuration Validation (`backend/src/app/core/config.py`, `main.py`)**: `Settings.validate_startup()` validates PostgreSQL URL separation (`analytics_readonly` cannot reuse runtime/migration credentials) and enforces a non-default 32+ character `JWT_SECRET_KEY` and `ANALYTICS_DATABASE_URL` when `APP_ENV=production`.

---

## Prerequisites

- **Python**: `3.11+` (`uv` recommended)
- **Node.js**: `20+` and `npm`
- **PostgreSQL**: `15+` running locally on `localhost:5432` (verified on PostgreSQL `16.15`)
- **Gemini API Key**: Required for live AI Copilot chat (`GEMINI_API_KEY` in `backend/.env`). If unset, the API returns an actionable `502` (`"Gemini API key is not configured."`).

---

## 1. Environment & Database Setup

### PostgreSQL Role Provisioning (Local Development)

Before running Alembic migrations, create the `store_manager` database (and `store_manager_test` for tests) and provision the restricted `app_runtime` and `analytics_readonly` roles using `backend/scripts/provision_local_db_roles.sql` as a PostgreSQL superuser:

```bash
psql "$MIGRATION_DATABASE_URL" \
  -v app_runtime_password="'<STRONG_LOCAL_RUNTIME_PASSWORD>'" \
  -v analytics_readonly_password="'<STRONG_LOCAL_ANALYTICS_PASSWORD>'" \
  -f backend/scripts/provision_local_db_roles.sql
```

This script idempotently provisions `app_runtime` (`NOBYPASSRLS`) and `analytics_readonly` (`NOBYPASSRLS`, `NOINHERIT`, zero `app_runtime` membership). Schema and view grants are applied by Alembic migrations (`0008`, `0011`, `0012`).

### Backend Environment

```bash
cd backend
uv venv .venv
uv pip install --python .venv/bin/python -e ".[dev]"
cp .env.example .env
```

Edit `backend/.env` and configure local values (never commit `.env` or real credentials):
- `MIGRATION_DATABASE_URL`: PostgreSQL schema-owner connection (e.g., `postgresql+psycopg://postgres:<PASSWORD>@localhost:5432/store_manager`)
- `DATABASE_URL`: Restricted runtime connection using `app_runtime` (e.g., `postgresql+psycopg://app_runtime:<RUNTIME_PASSWORD>@localhost:5432/store_manager`)
- `ANALYTICS_DATABASE_URL`: Dedicated isolated analytics connection using `analytics_readonly` (e.g., `postgresql+psycopg://analytics_readonly:<ANALYTICS_PASSWORD>@localhost:5432/store_manager`). Must use a distinct role from `DATABASE_URL` and `MIGRATION_DATABASE_URL`; never falls back to runtime credentials.
- `JWT_SECRET_KEY`: Random 32+ byte secret
- `BOOTSTRAP_ADMIN_PASSWORD` & `DEMO_MANAGER_PASSWORD`: Local demo passwords
- `GEMINI_API_KEY`: Your Google Gemini API key (`GEMINI_MODEL=gemini-3.5-flash-lite`)

> [!NOTE]
> **Local Development vs. Production Deployment**: `backend/scripts/provision_local_db_roles.sql`, `.env` files, and `seed-demo` are intended **only for local development and testing**. Production deployments should provision `app_runtime` and `analytics_readonly` via infrastructure-as-code, inject credentials from a secrets manager, enforce TLS (`sslmode=require`), and keep `APP_ENV=production` with `seed-demo` disabled.

### Alembic Migrations

Apply all Alembic migrations (`0001` through `0018`) using `MIGRATION_DATABASE_URL`:

```bash
cd backend
.venv/bin/alembic upgrade head
```

### Bootstrap Admin & Seed Demo Data

```bash
cd backend
.venv/bin/python -m app.cli bootstrap-admin
.venv/bin/python -m app.cli seed-demo
```

- `bootstrap-admin` creates the initial `Administrator` (`BOOTSTRAP_ADMIN_EMAIL`, default `admin@example.com` in `org-primary`) using `MIGRATION_DATABASE_URL`.
- `seed-demo` (`development` / `demo` / `test` only) idempotently seeds `demo-org`, `STORE-001` (`FreshMart Flagship Store #001`), 2 warehouses, 20 SKUs, 7 employees, 14+ days of sales/targets, and `manager@demo.example.com` (`Manager`).

---

## 2. Starting the Application

### Option A — Local Processes (Development)

Run each component in its own terminal:

### Terminal 1 — Backend API (`http://127.0.0.1:8000`)

```bash
cd backend
.venv/bin/uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload
```

### Terminal 2 — Autonomous Execution Worker (optional for background H/A-type jobs)

```bash
cd backend
.venv/bin/python -m app.cli run-execution-worker --poll-interval 2.0
```

### Terminal 3 — Frontend Dashboard (`http://127.0.0.1:5173`)

```bash
cd frontend
npm install
npm run dev -- --host 127.0.0.1 --port 5173
```

Vite proxies `/api`, `/health`, and `/ready` to `http://localhost:8000` by default (`frontend/vite.config.ts`). Override `VITE_API_BASE_URL` if hosting the API elsewhere.

### Option B — Docker Compose

The repository includes `docker-compose.yml`, `backend/Dockerfile`, `frontend/Dockerfile`, `frontend/nginx.conf`, and `docker/postgres/init-roles.sh` for running PostgreSQL 16 (persistent volume `postgres_data`), one-shot Alembic migration (`migrate`), FastAPI (`backend`), the autonomous worker (`worker`), and the Nginx-served React SPA (`frontend`):

```bash
cp .env.example .env
# Edit .env with local passwords, JWT_SECRET_KEY, and optional GEMINI_API_KEY
docker compose up --build -d

# One-time Admin bootstrap & optional local demo seed (development/demo/test only)
docker compose run --rm backend python -m app.cli bootstrap-admin
docker compose run --rm backend python -m app.cli seed-demo

# Check status and logs
docker compose ps
docker compose logs -f backend worker
```

> [!NOTE]
> `docker compose` automatically runs `alembic upgrade head` via the `migrate` service before `backend` and `worker` start. If PostgreSQL is already running locally on port `5432`, set `POSTGRES_PORT=5433` in `.env` (or before `docker compose up`). Stop with `docker compose down` (add `-v` only if you explicitly want to delete the `postgres_data` volume).

---

## 3. Health Checks & Demo Accounts

- **Liveness**: `GET http://127.0.0.1:8000/health` → `{"status":"ok"}`
- **Readiness**: `GET http://127.0.0.1:8000/ready` → `{"status":"ready","database":"ok"}`
- **OpenAPI Docs**: `http://127.0.0.1:8000/docs`
- **Dashboard UI**: `http://127.0.0.1:5173/login`

### Demo Accounts (passwords configured in `backend/.env`)

- **Manager** (`STORE-001`, `demo-org`): `manager@demo.example.com` (password: `DEMO_MANAGER_PASSWORD`)
- **Administrator** (`org-primary`): `admin@example.com` (password: `BOOTSTRAP_ADMIN_PASSWORD`)

---

## 4. Shutdown

Press `Ctrl+C` in each terminal (Frontend, Worker, Backend). All operational state, monitoring findings, approvals, memories, and audit logs remain persisted in PostgreSQL.

---

## 5. Workflow Engine, Activity Builder & Demo Sequence

### Workflow Engine & Activity Builder (`/activity-builder`)
- **Declarative JSON DAG**: No arbitrary Python, JavaScript, or SQL execution; conditions are validated and evaluated with a restricted AST allowlist (`workflow_expression.py`).
- **Natural-Language Builder** (`POST /api/v1/activities/nl-draft`): Uses the configured `LLMProvider` (`GeminiLLMProvider` / structured Pydantic output) grounded in `CapabilityRegistryService.list_for_planner()`. Generated workflows are always saved as **drafts** and never auto-published or auto-executed.
- **Visual Activity Builder & Trigger Management**: Add/connect/edit `capability` and `condition` nodes, save drafts, run deterministic validation, publish immutable versions, create `manual`/`schedule`/`business_event` triggers, and view recent executions.
- **Worker-Queued Execution & H-Approval Resumption**: `AutonomousWorkerService.run_loop()` runs legacy `AUT-*` jobs, `WorkflowSchedulerService.run_tick()`, and `run_workflow_step_once()`. Manager approval via `HApprovalService` re-queues the step rather than executing inline from the API.

### Live Demo Sequence (11 Steps)
1. **Manager login** at `http://127.0.0.1:5173/login` (`manager@demo.example.com`).
2. **Copilot natural-language questions** on `/copilot` (e.g., sales summary, low-stock checks).
3. **Monitoring activities** on `/monitoring` (`MON-01`, `MON-05`, `MON-07`, `MON-09`, `MON-10`).
4. **Autonomous activities** on `/tasks` (`AUT-11`, `AUT-12`, `AUT-13`, `AUT-22`, `AUT-30`).
5. **Human approval & execution** on `/approvals` (`AUT-12` / `AUT-13` / workflow `create_purchase_order`).
6. **Natural-language workflow generation** on `/activity-builder` (e.g., low-stock check & ticket workflow).
7. **Visual Activity Builder**: add/connect/configure `capability` and `condition` nodes.
8. **Validation & publishing**: Save Draft → Validate (`WorkflowValidator`) → explicit Publish.
9. **Trigger management**: create `schedule` (cron + `simulated`/`wall_utc` clock) or `business_event` triggers and toggle enable/disable.
10. **Workflow execution history**: inspect runs and step statuses in the Trigger Management panel or via `GET /api/v1/workflows/executions`.
11. **Four reference workflows**:
    - *Low-Stock Replenishment* (`internal.wms.list_inventory` → `internal.task_desk.create_ticket` → `internal.wms.replenish_shelf`) — **Executable end-to-end**.
    - *Expiry Monitoring & Escalation* (`internal.wms.list_expiring_batches`) — **Safely rejected at validation/publish** (capability not yet seeded).
    - *Human Approval* (`internal.erp.create_purchase_order`) — **Executable end-to-end** (pauses at `awaiting_approval`, resumes via worker after manager approval).
    - *Conditional Branching* (`internal.wms.list_inventory` → conditional branches → `any_completed` join) — **Executable end-to-end** with condition/implemented capability steps.

### Known Limitations
- **Implemented Internal Capability Handlers**: `internal.wms.list_inventory`, `internal.wms.replenish_shelf`, `internal.task_desk.create_ticket`, `internal.pos.get_daily_summary`, and `internal.erp.create_purchase_order` have active handlers in `CapabilityExecutionService._execute_internal`.
- **Seeded Without Internal Handlers (fail safely)**: `internal.erp.list_purchase_orders`, `internal.hr.get_coverage_report`, `internal.monitoring.rank_unresolved_issues`, `internal.wms.transfer_stock`, `internal.task_desk.escalate_task`, and `platform.h_approval.request`.
- **Unseeded Reference Example Keys (rejected at validation)**: `internal.wms.list_expiring_batches`, `internal.notifications.send`, and `internal.erp.create_purchase_requisition`.
- **Trigger Management UI vs. Edit API**: The Trigger Management UI supports creating triggers and enabling/disabling existing triggers. Editing cron expressions and event filters on an existing trigger is currently available through the `PATCH /api/v1/workflows/triggers/{id}` API only.
- **Docker Worker Healthcheck**: The `worker` service intentionally disables a Docker HTTP healthcheck (`healthcheck: { disable: true }`) because it is an independent polling CLI process (`python -m app.cli run-execution-worker --poll-interval 2.0`), not an HTTP server. It relies on `restart: unless-stopped` and lease-based recovery.
- **Intentionally Deferred Features**: Real-time voice interfaces, RAG pipelines, and Kubernetes manifests are out of scope for Phases 0–4.

---

## 6. Quality & Test Commands

### PostgreSQL Test Database Requirements

Backend integration tests require a local PostgreSQL test database whose name contains `test` (e.g., `store_manager_test` on `localhost:5432`) migrated to head (`0018_workflow_scheduler_ctx`):
- `TEST_DATABASE_URL`: PostgreSQL owner/migration URL for the test DB (never set `APP_ENV=production`).
- `TEST_RUNTIME_DATABASE_URL`: Non-superuser `app_runtime` (`NOBYPASSRLS`) URL for the test DB (used by `runtime_db_session` RLS tests).
- `TEST_ANALYTICS_DATABASE_URL`: Non-superuser `analytics_readonly` (`NOBYPASSRLS`, `NOINHERIT`, zero `app_runtime` membership) URL for the test DB (used by `analytics_db_session` isolation tests).

### Backend Checks & Tests

```bash
cd backend

# Lint (source, tests, and smoke script; excludes pre-existing migration E501 formatting)
.venv/bin/ruff check src tests scripts/smoke_test_demo.py

# Strict type checking
.venv/bin/mypy src/app

# Backend unit tests (no PostgreSQL required)
.venv/bin/pytest tests/unit -v

# Backend integration tests (against local PostgreSQL test DB)
TEST_DATABASE_URL="postgresql+psycopg://<OWNER_USER>:<PASSWORD>@localhost:5432/store_manager_test" \
TEST_RUNTIME_DATABASE_URL="postgresql+psycopg://app_runtime:<RUNTIME_PASSWORD>@localhost:5432/store_manager_test" \
TEST_ANALYTICS_DATABASE_URL="postgresql+psycopg://analytics_readonly:<ANALYTICS_PASSWORD>@localhost:5432/store_manager_test" \
.venv/bin/pytest tests/integration -v
```

### Frontend Checks & Tests

```bash
cd frontend
npm test
npx tsc --noEmit
npm run build
```

### Repeatable Demo Smoke Tests

Against a running backend (`http://127.0.0.1:8000`):

```bash
cd backend
.venv/bin/python scripts/smoke_test_demo.py \
  --base-url http://127.0.0.1:8000 \
  --email manager@demo.example.com \
  --password "$DEMO_MANAGER_PASSWORD"
```

Add `--include-writes` to also create and validate draft records for the four reference workflows, and `--include-llm` to exercise live Gemini Copilot and NL Activity Builder endpoints.

