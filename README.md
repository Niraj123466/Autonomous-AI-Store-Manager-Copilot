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
  Exec --> Sim["Simulated Adapters (POS, ERP, WMS, HR, Task Desk)"]
  Mon --> Sim
  Auto --> Sim
  Auth --> DB[("PostgreSQL 16 (app_runtime)")]
  Copilot --> DB
  Mon --> DB
  Auto --> DB
  Sim --> DB
  DB --> Audit["Append-Only audit_logs"]
```

- **Presentation Layer (`frontend/`)**: React 19 + TypeScript + Vite SPA proxying `/api`, `/health`, and `/ready` to FastAPI.
- **API & Security Layer (`backend/src/app/api/`, `core/`)**: Enforces Argon2id password hashing, JWT + refresh-token rotation, `Administrator` vs `Manager` RBAC, and strict organization/store isolation.
- **AI & Orchestration Layer (`copilot_*.py`)**: 5-intent LangGraph workflow (`information_retrieval`, `analysis`, `planning`, `action`, `out_of_domain`) with structural read/write tool separation, prompt-injection boundaries (`<untrusted_data>`), and `GeminiLLMProvider` (`gemini-3.5-flash-lite`) / `MockLLMProvider`.
- **Execution, Approval & Persistence (`monitoring_*.py`, `autonomous_*.py`, `h_approval_service.py`)**: `[A]`-type actions execute within policy after confirmation; `[H]`-type actions (`AUT-12`, `AUT-13`) require formal approval on `/approvals` before mutating simulated ERP/WMS state; all operations write to append-only `audit_logs` under the least-privilege `app_runtime` PostgreSQL role.

---

## Prerequisites

- **Python**: `3.11+` (`uv` recommended)
- **Node.js**: `20+` and `npm`
- **PostgreSQL**: `15+` running locally on `localhost:5432`
- **Gemini API Key**: Required for live AI Copilot chat (`GEMINI_API_KEY` in `backend/.env`). If unset, the API returns an actionable `502` (`"Gemini API key is not configured."`).

---

## 1. Environment & Database Setup

### Backend Environment

```bash
cd backend
uv venv .venv
uv pip install --python .venv/bin/python -e ".[dev]"
cp .env.example .env
```

Edit `backend/.env` and configure local values (never commit `.env`):
- `MIGRATION_DATABASE_URL`: PostgreSQL schema-owner connection (e.g., `postgresql+psycopg://postgres:<password>@localhost:5432/store_manager`)
- `DATABASE_URL`: Restricted runtime connection using `app_runtime` (e.g., `postgresql+psycopg://app_runtime:<password>@localhost:5432/store_manager`)
- `JWT_SECRET_KEY`: Random 32+ byte secret
- `BOOTSTRAP_ADMIN_PASSWORD` & `DEMO_MANAGER_PASSWORD`: Local demo passwords
- `GEMINI_API_KEY`: Your Google Gemini API key (`GEMINI_MODEL=gemini-3.5-flash-lite`)

### PostgreSQL Role & Migrations

Ensure the `store_manager` database and restricted `app_runtime` role exist before running migrations, then apply all Alembic migrations:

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

- `bootstrap-admin` creates the initial `Administrator` (`BOOTSTRAP_ADMIN_EMAIL`, default `admin@example.com` in `org-primary`).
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

```bash
# Backend static checks & test suite (against disposable/test DB)
cd backend
.venv/bin/ruff check src tests
.venv/bin/mypy src/app
TEST_DATABASE_URL=postgresql+psycopg://postgres:postgres@localhost:5432/store_manager_test .venv/bin/pytest -v

# Frontend tests, typecheck, and production build
cd frontend
npm test
npx tsc --noEmit
npm run build
```

