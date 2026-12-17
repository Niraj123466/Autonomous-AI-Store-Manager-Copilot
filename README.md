# Autonomous AI Store Manager

Local demo & supervisor platform for an AI-assisted retail store operations manager built with **FastAPI**, **PostgreSQL**, **LangGraph / Google Gemini**, and **React + TypeScript + Vite**.

---

## Implemented Features

| Feature | Status | Notes |
|---|---|---|
| **001 — Platform Foundation & Multi-Manager Access** | Implemented | JWT + refresh-token rotation, RBAC (`Administrator` / `Manager`), org/store isolation, append-only `audit_logs` |
| **002 — Simulated Operational Systems** | Implemented | POS, ERP, WMS, HR, Task/Service Desk, simulated clock, deterministic event replay |
| **003 — Dynamic MCP Tool Registry** | Implemented | Streamable HTTP MCP transport, schema/SSRF validation, Fernet credential encryption, admin approval |
| **004 — Conversational Copilot** | Implemented | 5-intent LangGraph workflow, `GeminiLLMProvider` (`gemini-3.5-flash-lite`) & `MockLLMProvider`, `ActionProposal` & `HApprovalRequest` |
| **005 — Proactive Monitoring** | Implemented | `MON-01` (sales), `MON-05` (stock), `MON-07` (deliveries), `MON-09` (staffing), `MON-10` (prioritization) |
| **006 — Autonomous Execution** | Implemented | `AUT-11`, `AUT-12` (H), `AUT-13` (H), `AUT-22`, `AUT-30`, PostgreSQL-backed worker, pause/resume |
| **007 — Supervisor Dashboard** | Implemented | React SPA (Store Overview, AI Copilot, Approvals, Tasks & Execution, Monitoring, Audit Logs, MCP Governance, User Management) |
| **009 — Manager & Store Memory** | Implemented | Owner-only personal preferences + store-scoped operational memory APIs (`/api/v1/memory/*`) & Copilot retrieval |
| **Phase 1 — DB Security, RLS & Analytics Isolation** | Implemented | `security_ctx` auth bootstrap & transaction-scoped context, PostgreSQL `FORCE ROW LEVEL SECURITY`, `analytics_readonly` single-use ticket isolation, `activity_definitions`/`activity_versions`, worker `lifecycle_stage` preservation (`0009`–`0014`) |
| **Phase 2 — Universal Capability Registry & Policy Engine** | Implemented | 19-dimension `UniversalCapabilityContract`, 5-state lifecycle & schema drift, deterministic `PolicyEngine` + `FinancialResolver`, governed `CapabilityExecutionService`, cryptographic `HApprovalRequest` binding (`0015`–`0016`) |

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
  API --> Auto["AutonomousExecutionService & Worker CLI"]
  API --> AnaSvc["AnalyticsService (Curated Views)"]
  Exec --> Sim["Simulated Adapters (POS, ERP, WMS, HR, Task Desk)"]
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
- **AI & Orchestration Layer (`copilot_*.py`)**: 5-intent LangGraph workflow (`information_retrieval`, `analysis`, `planning`, `action`, `out_of_domain`) with structural read/write tool separation, prompt-injection boundaries (`<untrusted_data>`), and `GeminiLLMProvider` (`gemini-3.5-flash-lite`) / `MockLLMProvider`.
- **Execution, Approval & Persistence (`monitoring_*.py`, `autonomous_*.py`, `h_approval_service.py`)**: `[A]`-type actions execute within policy after confirmation; `[H]`-type actions (`AUT-12`, `AUT-13`) require formal approval on `/approvals` before mutating simulated ERP/WMS state; the PostgreSQL-backed worker (`run-execution-worker`) claims jobs via `security_ctx.worker_claim_next_job` while preserving `lifecycle_stage` (`0014`), and all operations write to append-only `audit_logs`.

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

Apply all Alembic migrations (`0001` through `0016`) using `MIGRATION_DATABASE_URL`:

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

---

## 3. Health Checks & Demo Accounts

- **Liveness**: `GET http://127.0.0.1:8000/health` → `{"status":"ok"}`
- **Readiness**: `GET http://127.0.0.1:8000/ready` → `{"status":"ready","database":"connected"}`
- **OpenAPI Docs**: `http://127.0.0.1:8000/docs`
- **Dashboard UI**: `http://127.0.0.1:5173/login`

### Demo Accounts (passwords configured in `backend/.env`)

- **Manager** (`STORE-001`, `demo-org`): `manager@demo.example.com` (password: `DEMO_MANAGER_PASSWORD`)
- **Administrator** (`org-primary`): `admin@example.com` (password: `BOOTSTRAP_ADMIN_PASSWORD`)

---

## 4. Shutdown

Press `Ctrl+C` in each terminal (Frontend, Worker, Backend). All operational state, monitoring findings, approvals, memories, and audit logs remain persisted in PostgreSQL.

---

## 5. Quality & Test Commands

### PostgreSQL Test Database Requirements

Backend integration tests require a local PostgreSQL test database whose name contains `test` (e.g., `store_manager_test` on `localhost:5432`) migrated to head (`0016_h_approval_invalidated`):
- `TEST_DATABASE_URL`: PostgreSQL owner/migration URL for the test DB (never set `APP_ENV=production`).
- `TEST_RUNTIME_DATABASE_URL`: Non-superuser `app_runtime` (`NOBYPASSRLS`) URL for the test DB (used by `runtime_db_session` RLS tests).
- `TEST_ANALYTICS_DATABASE_URL`: Non-superuser `analytics_readonly` (`NOBYPASSRLS`, `NOINHERIT`, zero `app_runtime` membership) URL for the test DB (used by `analytics_db_session` isolation tests).

### Backend Checks & Tests

```bash
cd backend

# Lint (source, tests, and Phase 1/2 migrations 0009-0016)
.venv/bin/ruff check src tests alembic/versions/0009_*.py alembic/versions/001*.py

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

