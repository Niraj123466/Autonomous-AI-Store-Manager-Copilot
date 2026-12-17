# Demo Walkthrough — Autonomous AI Store Manager (15–20 Minutes)

This guide provides a timed, interviewer-ready walkthrough for demonstrating the **Autonomous AI Store Manager** locally.

> **Important Scope Notes for the Evaluator**
> - **Simulated Operational Systems**: POS, ERP, WMS, HR, Task/Service Desk, and `SimulatedNotification` (reminders/escalations) are simulated in PostgreSQL — not connected to live external retail systems or real email/SMS gateways.
> - **Live AI**: Copilot uses **Google Gemini** (`gemini-3.5-flash-lite`) via `GeminiLLMProvider` (with `MockLLMProvider` for deterministic offline tests).
> - **Deferred Scope**: Feature 008 (RAG — `/documents` is a Coming Soon placeholder), Feature 010 (Voice), and Feature 011 (Kubernetes) are intentionally deferred.
> - **Feature 009 (Memory)**: Backend API (`/api/v1/memory/*`) and Copilot retrieval are active; there is no dedicated frontend memory CRUD page in this reduced scope.

---

## 0. Pre-Demo Startup (Before the Call — 2 Min)

Follow [README.md](file:///Users/nirajvaijinathmore/Desktop/autonomous-store-manager/README.md) from the repository root:

1. **Ensure PostgreSQL is running** on `localhost:5432` and `backend/.env` is configured (`MIGRATION_DATABASE_URL`, `DATABASE_URL`, `JWT_SECRET_KEY`, `BOOTSTRAP_ADMIN_PASSWORD`, `DEMO_MANAGER_PASSWORD`, `GEMINI_API_KEY`).
2. **Start Backend API (Terminal 1)**:
   ```bash
   cd backend
   .venv/bin/uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload
   ```
3. **Start Autonomous Execution Worker (Terminal 2)**:
   ```bash
   cd backend
   .venv/bin/python -m app.cli run-execution-worker --poll-interval 2.0
   ```
4. **Start Frontend Dashboard (Terminal 3)**:
   ```bash
   cd frontend
   npm run dev -- --host 127.0.0.1 --port 5173
   ```
5. **Quick Health Check**: Open `http://127.0.0.1:8000/ready` → `{"status":"ready","database":"ok"}` and `http://127.0.0.1:5173/login`.

---

## 1. Login & Store Overview (2 Min)

1. Open `http://127.0.0.1:5173/login` and sign in as the **Manager** (`manager@demo.example.com`, password from `DEMO_MANAGER_PASSWORD` in `backend/.env`).
2. Point out on **Store Overview (`/`)**:
   - Store-scoped context (`FreshMart Flagship Store #001 (STORE-001)`), Simulated Clock, and KPI cards (Latest Daily Sales vs Target, Low Stock SKUs, Shift Coverage, Open Findings, Pending H-Approvals).
   - **MON-10 Prioritized Issue Queue** ranking open findings, overdue tasks, and tickets by deterministic severity/urgency score.
   - Note that **MCP Governance** and **User Management** are hidden from the Manager sidebar (enforced both by frontend route guards and backend RBAC).

---

## 2. Proactive Monitoring (`MON-01`, `MON-05`, `MON-09`) (2 Min)

1. Navigate to **Monitoring (`/monitoring`)**.
2. Click **Run Monitoring Scan** (`POST /api/v1/stores/{store_id}/monitoring/runs`).
3. Point out persisted findings:
   - `MON-01` (`critical`): Daily sales shortfall (`92.0%` below target) with deterministic POS evidence JSON.
   - `MON-05` (`critical`/`medium`): Out-of-stock / low-stock SKUs.
   - `MON-09` (`high`): Understaffed Cashier shift (`1/2`).
4. Show **Acknowledge** / **Resolve** workflow controls.

---

## 3. Grounded AI Copilot (`Gemini`) (3 Min)

1. Navigate to **AI Copilot (`/copilot`)**.
2. Create a new conversation (e.g., `"Demo Walkthrough"`) and ask:
   > *"Explain our recent sales performance and any open monitoring findings."*
3. **What to point out**:
   - 5-intent LangGraph routing (`information_retrieval` / `analysis` uses read-only tools only — structural separation from write tools).
   - Response cites actual POS daily sales and `MON-01` / `MON-05` / `MON-09` evidence.
   - Optional: Ask *"Create a high-priority operational task to inspect the dairy cooler"* to show an **Action Proposal** card requiring explicit Manager confirmation before any state change.

---

## 4. Autonomous Execution: A-Type & H-Type Workflows (5 Min)

Navigate to **Tasks & Autonomous Execution (`/tasks`)**:

1. **A-Type Activities** (execute within policy without formal H-approval):
   - **`AUT-11` (Replenishment)**: Show two-phase lifecycle — creates an `OperationalTask` (`awaiting_task_completion`), **never** moves WMS stock prematurely, and executes `replenishment` stock movement only after `desk.task_completed` replay.
   - **`AUT-22` (Customer Complaint)**: Automatically creates a prioritized `ServiceTicket` from a `CustomerComplaint` (visible in **Service Tickets** tab) with idempotent replay protection.
   - **`AUT-30` (Overdue Task)**: Sends simulated `reminder` to `employee`, then escalates to `manager` (`escalation_level=1`, `escalated_at` set, keeping valid `status='open'`) in the **Notifications** tab.
2. **H-Type Activities (`AUT-13` & `AUT-12`)**:
   - Navigate to **Approvals (`/approvals`)** (filter `Pending` or `All`).
   - Explain that `AUT-13` (inter-warehouse transfer) is checked before `AUT-12` (purchase requisition).
   - Show that **no inventory or ERP mutation occurs** while an `HApprovalRequest` is `pending`.
   - Click **Approve** (or **Reject** to show blocked execution) → the background worker picks up the approved job and completes the transfer/requisition.

---

## 5. Persistent Memory Across Conversations (Feature 009) (2 Min)

1. In a terminal, save a harmless store fact via `POST /api/v1/memory/stores` (using the Manager's bearer token), e.g., *"Organic leafy greens misting nozzle calibrates every Tuesday at 07:15 AM."*
2. Start a **new** conversation in **AI Copilot (`/copilot`)** and ask: *"When does the organic leafy greens misting nozzle calibrate?"* → Copilot cites `Tuesday at 07:15 AM`.
3. Explain isolation: Manager personal preferences are strictly owner-only (`/api/v1/memory/preferences`), store memory is org/store-scoped, and deleted memories (`DELETE /api/v1/memory/stores/{id}`) are immediately excluded from future conversations while `audit_logs` retain the audit trail.

---

## 6. Pause / Resume & Audit Trail (2 Min)

1. On **Store Overview (`/`)** (or `/tasks`), click **Pause Autonomous Execution** with a reason (e.g., `"Live demo pause"`).
2. Explain the **pause fence**: both `executions/scan` (`skipped_paused`) and the background worker refuse to execute jobs while paused.
3. Click **Resume Autonomous Execution**.
4. Navigate to **Audit Logs (`/audit-logs`)** to show the immutable, append-only audit trail (`autonomous.execution_paused`, `autonomous.execution_resumed`, `copilot.h_approval.approved`, `wms.transfer_completed`, `copilot.turn`).
5. Briefly visit **Documents (`/documents`)** to show the intentional Feature 008 "Coming Soon" placeholder.

---

## 7. Cleanup & Reset Guidance

> [!WARNING]
> **Destructive Database Warning**: Never drop or reset `store_manager` if you want to preserve current demo data or audit history. Only reset on a disposable database or when intentionally starting fresh.

To reset a fresh local demo database from scratch:
```bash
cd backend
# Run only if you intentionally want a clean database:
# psql -h localhost -U postgres -c "DROP DATABASE IF EXISTS store_manager; CREATE DATABASE store_manager OWNER postgres;"
.venv/bin/alembic upgrade head
.venv/bin/python -m app.cli bootstrap-admin
.venv/bin/python -m app.cli seed-demo
```

