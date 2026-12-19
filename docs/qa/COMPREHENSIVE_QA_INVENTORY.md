# Autonomous AI Store Manager — Comprehensive QA Inventory

**Date:** 2026-12-22  
**Source of Truth:** Direct inspection of source files, route decorators, SQLAlchemy models, Alembic migrations, and `docker-compose.yml`.

---

## 1. Summary Totals

| Layer | Count | Notes |
|---|---|---|
| **Frontend Routes / Pages** | 10 | 1 public (`/login`), 7 shared protected, 2 Admin-only (`/mcp`, `/users`) |
| **Backend API Endpoints** | 135 | Across 19 FastAPI router modules |
| **Database Model Files** | 29 | Under `backend/src/app/models/` |
| **Alembic Migrations** | 18 | `0001_platform_foundation.py` – `0018_workflow_scheduler_ctx.py` |
| **Monitoring Activities** | 5 | `MON-01`, `MON-05`, `MON-07`, `MON-09`, `MON-10` |
| **Autonomous Activities** | 5 | `AUT-11` [A], `AUT-12` [H], `AUT-13` [H], `AUT-22` [A], `AUT-30` [A] |
| **Copilot Read Tools** | 15 | POS (3), WMS (2), ERP (3 incl. `list_suppliers`), HR (1), Task Desk (3), Monitoring (3) |
| **Copilot Write Tools** | 5 | `sim.aut_11.replenish_shelf`, `sim.aut_12.create_requisition`, `sim.aut_13.create_transfer_request`, `sim.aut_22.create_ticket`, `sim.aut_30.escalate_task` |
| **Docker Compose Services** | 5 | `postgres`, `migrate`, `backend`, `worker`, `frontend` |

---

## 2. Frontend Routes & Pages (`frontend/src/App.tsx`)

| Route | Component | Access | Key Interactive Controls |
|---|---|---|---|
| `/login` | `LoginPage` | Public | Email, password, Sign in |
| `/` | `OverviewPage` | Manager / Admin | Store KPIs, Pause/Resume Autonomous Execution & Monitoring |
| `/copilot` | `CopilotPage` | Manager / Admin | Conversation list/create/delete, chat composer, `SafeMarkdown` (incl. GFM tables), collapsed `Details` toggle, Action Proposal cards (`Confirm`, `Reject`, `Reconcile`) |
| `/approvals` | `ApprovalsPage` | Manager / Admin | Approval queue filters, `Approve & Execute` modal (reason required), `Reject` modal |
| `/tasks` | `TasksExecutionPage` | Manager / Admin | Operational tasks, service tickets, execution job cards |
| `/monitoring` | `MonitoringPage` | Manager / Admin | Run Monitoring Scan, finding cards, Acknowledge / Resolve / Dismiss |
| `/activity-builder` | `ActivityBuilderPage` | Manager / Admin | DAG canvas, node editor, NL Draft generator, Trigger Management Panel, Validate & Publish |
| `/audit-logs` | `AuditLogsPage` | Manager / Admin | Audit log table & filters (Admin sees `admin_only` events) |
| `/mcp` | `McpGovernancePage` | Admin only | Server CRUD, validate/discover, config sync, tool approve/reject/activate |
| `/users` | `UserManagementPage` | Admin only | List/create/update/deactivate Manager users |

---

## 3. Backend API Endpoint Counts (`backend/src/app/api/`)

| Router File | Endpoints | Domain |
|---|---|---|
| `v1/activities.py` | 1 | NL activity draft builder |
| `v1/admin_users.py` | 4 | Admin user provisioning & deactivation |
| `v1/audit_logs.py` | 1 | Scoped audit log query |
| `v1/auth.py` | 4 | Login, refresh, logout, `/me` |
| `v1/copilot.py` | 13 | Conversations, turns, proposals, H-approvals |
| `v1/executions.py` | 11 | Autonomous jobs, policies, pause/resume |
| `v1/health.py` | 2 | `/health`, `/ready` |
| `v1/mcp.py` | 15 | MCP servers, discovery, sync, tool governance |
| `v1/memory.py` | 7 | Preferences & store memory CRUD |
| `v1/monitoring.py` | 14 | Monitoring runs, findings, policies, scheduled runs |
| `v1/simulated/erp.py` | 7 | Suppliers, requisitions, purchase orders |
| `v1/simulated/hr.py` | 5 | Shifts, availability, coverage report |
| `v1/simulated/pos.py` | 5 | Transactions, daily summary, SKU sales, targets |
| `v1/simulated/simulation.py` | 6 | Simulated clock & event replay |
| `v1/simulated/task_desk.py` | 8 | Tasks, complaints, service tickets |
| `v1/simulated/wms.py` | 5 | Inventory, movements, replenish, transfer, adjust |
| `v1/stores.py` | 6 | Stores, warehouses, SKUs, employees, sales |
| `v1/users.py` | 3 | User preferences |
| `v1/workflows.py` | 18 | DAG workflows, capabilities, triggers, executions |
| **Total** | **135** | |

---

## 4. Docker Compose Services (`docker-compose.yml`)

| Service | Image / Command | Health Check | Notes |
|---|---|---|---|
| `postgres` | `postgres:16-alpine` | `pg_isready` (5s interval) | Init script `01-init-roles.sh` provisions `app_runtime` & `analytics_readonly` |
| `migrate` | `alembic upgrade head` | One-shot (`restart: "no"`) | Runs after `postgres` healthy |
| `backend` | FastAPI (`:8000`) | HTTP `GET /ready` (10s) | Depends on `postgres` + `migrate` |
| `worker` | `python -m app.cli run-execution-worker --poll-interval 2.0` | `disable: true` | CLI polling worker (no HTTP port) |
| `frontend` | Nginx serving Vite dist (`:5173->80`) | `wget http://127.0.0.1:80/` | Depends on `backend` healthy |

---

## 5. Copilot Intents, Guardrails & Roles

- **Intents (6):** `information_retrieval`, `analysis`, `planning`, `action`, `clarification`, `out_of_domain`.
- **Roles:** `Administrator` (org-scoped, `/mcp`, `/users`, `admin_only` audit events; cannot confirm another user's proposal), `Manager` (store-scoped, operational & Copilot access).
- **Guardrails:** Input sanitization (null byte, blank, 4000-char limit), `<untrusted_data>` wrapping, prompt-injection detection (`copilot.injection_suspected`), deterministic out-of-domain & excluded-activity blocking, structural read/write tool separation, deterministic `HApproval` enforcement for `AUT-12` & `AUT-13`.

