# Autonomous AI Store Manager — Presentation & Live Demo Script

> **Duration:** 25–30 minutes (full walkthrough) + optional deep dives + **5-minute backup demo**  
> **Scope:** Exact speaking script, clicks, commands, verified read-only SQL queries, and IDE walkthroughs grounded in the current repository.  
> **Formatting key:**  
> - **SAY:** Word-for-word lines you can speak naturally.  
> - Everything else (**SCREEN**, **ACTION**, **SHOW**, **BEHIND THE SCENES**, **FILES TO OPEN**, **EXPECTED RESULT**, **INTERVIEWER MAY ASK**, **FALLBACK**) is your presenter guide.

---

## Pre-Flight Preparation Checklist

Do this **10 minutes before** the interview:

- [ ] **PostgreSQL** listening on `localhost:5432` (or Docker Compose running via `docker compose ps`).
- [ ] **Backend API** running at `http://127.0.0.1:8000` (`GET /health` → `{"status":"ok"}`, `GET /ready` → `{"status":"ready","database":"ok"}`).
- [ ] **Background Worker** running (`python -m app.cli run-execution-worker --poll-interval 2.0`).
- [ ] **Frontend SPA** running at `http://localhost:5173` (or `http://127.0.0.1:5173` — stick to **one origin** so `localStorage` tokens stay consistent).
- [ ] **LLM Provider check:** Confirm `GEMINI_API_KEY` is set in local `backend/.env` (never open `.env` on screen during screen share!). Note: `MockLLMProvider` is used in unit tests; live Copilot uses `GeminiLLMProvider` (`gemini-3.5-flash-lite`).
- [ ] **Demo accounts ready** (do **not** put passwords in slides or share `.env`!):
  - **Administrator:** `admin@example.com` (aligned to `demo-org`)
  - **Manager:** `manager@demo.example.com` (assigned to `STORE-001` — *FreshMart Flagship Store #001*)
- [ ] **Browser tabs:**
  1. App dashboard (`http://localhost:5173/login`) with DevTools (`Network` + `Console` ready).
  2. OpenAPI docs (`http://localhost:8000/docs`).
  3. GitHub README (to show both Mermaid diagrams cleanly).
- [ ] **IDE files pre-opened** (in walkthrough order):
  1. `frontend/src/App.tsx`
  2. `backend/src/app/main.py`
  3. `backend/src/app/services/copilot_graph.py`
  4. `backend/src/app/services/copilot_tool_catalog.py`
  5. `backend/src/app/services/monitoring_evaluators.py`
  6. `backend/src/app/services/autonomous_rule_engine.py`
  7. `backend/src/app/services/autonomous_worker_service.py`
  8. `backend/src/app/adapters/mcp/streamable_http.py`
  9. `backend/src/app/observability/telemetry.py`
- [ ] **DBeaver:** Connected to `store_manager` with **Read-Only** mode enabled (never show `password_hash`, tokens, or API keys).
- [ ] **Terminal:** Split view showing backend logs and worker logs (with no secrets printed).
- [ ] **Safety rule:** Actions that **mutate demo data** are explicitly marked `[MUTATES DATA]`. Explain the consequence before clicking **Approve**, **Reject**, **Pause**, **Resume**, or **Create Manager**. Never reset the database or run `DELETE`/`UPDATE`/`INSERT`/`DROP` in DBeaver.

---

## 5-Minute Backup Demo (When Time Is Short)

If the interviewer says *"Give me a quick 5-minute demo"*, run only these 5 beats:

1. **Intro (45s):** Use Part 1 opening paragraph.
2. **Store Overview (`/`, 45s):** Show KPIs, **Store time**, `Top issues to review`, and click **Refresh** to show loading state (`Refreshing...`) + accessible toast.
3. **AI Copilot (`/copilot`, 90s):** Ask *"Which products are low on stock right now?"* (expand **Technical details** to show read-only tool execution) → then ask *"Write me a poem about bananas"* to show `Intent: out_of_domain`.
4. **Approvals (`/approvals`, 60s):** Show a pending `Purchase Request` (`AUT-12`) without mutating it. Explain `[A]` vs `[H]` governance and why formal approval re-queues the job for the worker.
5. **Code & Architecture (60s):** Show `copilot_graph.py` (`_build_graph`) and close with PostgreSQL `FORCE ROW LEVEL SECURITY` + `FOR UPDATE SKIP LOCKED` + OpenTelemetry.

---

## Part 1 — Project Introduction (2–3 minutes)

**SCREEN:** GitHub `README.md` (or Store Overview after signing in)

**ACTION:** Stay calm, look at the camera, no clicking yet.

**SAY:**
> "I built **Autonomous AI Store Manager** — an AI-assisted retail operations platform designed for supermarket managers and organization administrators.
>
> In a typical supermarket, managers have to juggle sales targets, shelf stock levels, supplier deliveries, shift coverage, and customer issues across disconnected tools. Traditional dashboards are passive — they show numbers, but the manager still has to connect the dots and chase every follow-up manually. On the other hand, dropping a plain chatbot on top of store data is risky because LLMs can hallucinate numbers or trigger unsafe actions.
>
> So I built a system that combines three things inside one multi-tenant web app:
> First, a **LangGraph-powered AI Copilot** that answers questions using deterministic store tools — never guessing metrics.
> Second, **proactive store monitoring** that runs structured checks on sales, stock, deliveries, and staffing, and ranks issues by urgency.
> And third, **controlled autonomous execution** backed by PostgreSQL, where routine actions can run automatically within policy limits, while high-impact actions like purchase orders or stock transfers pause for formal human approval.
>
> Technically, the parts I'm most proud of are **defense-in-depth multi-tenancy** with PostgreSQL `FORCE ROW LEVEL SECURITY`, **structural separation of read and write tools** inside LangGraph, a **governed Streamable HTTP MCP registry**, a **crash-safe background worker** using `FOR UPDATE SKIP LOCKED`, and **full-stack OpenTelemetry observability**."

**INTERVIEWER MAY ASK:**
- *Is this connected to a real supermarket ERP?*  
  **Answer:** "No — for safety and reproducibility, POS, ERP, WMS, HR, and Task Desk use simulated PostgreSQL-backed adapters behind clean interfaces. The same governance, RLS, and worker patterns apply to real systems."

---

## Part 2 — Architecture Explanation & IDE Walkthrough (5 minutes)

**SCREEN:** GitHub `README.md` → **System Architecture** Mermaid diagram

**SHOW:** Point top-to-bottom across the 6 layers: Users → Frontend → Backend API → AI & Business Logic → Data & Execution → Observability (and optional Langfuse dashed box).

```mermaid
flowchart TB
  Users["Users<br/>(Administrator & Store Manager)"] --> Frontend["Frontend<br/>React 19 + TypeScript + Vite"]
  Frontend -->|"/api/v1/*"| Backend["Backend API<br/>FastAPI + Auth / RBAC"]

  Backend --> AI["AI & Business Logic<br/>LangGraph Copilot • Monitoring • Policy / Workflow Engine • MCP"]
  AI --> Data["Data & Execution<br/>PostgreSQL 16 (FORCE RLS) • Background Worker • Simulated Systems"]

  Backend -.-> Obs["Observability<br/>Structured JSON Logs & OpenTelemetry"]
  Data -.-> Obs
  Obs -.->|"Optional (off by default)"| Langfuse["Langfuse v4<br/>(requires credentials)"]
```

**SAY:**
> "At a high level, it's a layered architecture with strict security boundaries.
> Store Managers and Administrators use a **React 19 + TypeScript** dashboard built with **Tailwind CSS v4** and **TanStack Query**. It talks to a **FastAPI** backend over `/api/v1/*`.
> Inside the backend, FastAPI authenticates the JWT, sets transaction-scoped PostgreSQL security context, and delegates to our domain layers: the **LangGraph Copilot**, **monitoring evaluators**, **autonomous rule engine**, **capability registry and deterministic policy engine**, and **MCP integration**.
> **PostgreSQL 16** acts as both the system of record and the job queue. A separate **background worker CLI process** polls queued jobs using `FOR UPDATE SKIP LOCKED`, completely decoupled from API request threads.
> Separately from business audit logs, we emit **structured JSON logs** and **OpenTelemetry traces and metrics** — with optional **Langfuse v4** export that stays off unless credentials are configured."

### Ordered IDE File Walkthrough (5 key files)

1. **`frontend/src/App.tsx`** — Locate `ProtectedRoute` and `AppRoutes`.
   - **SAY:** "On the frontend, every screen goes through `ProtectedRoute`, which enforces session checks and `adminOnly` guards for `/mcp` and `/users`. We also wrapped the app in `ToastProvider` for accessible `aria-live` feedback. Activity Builder is intentionally omitted from Manager routing — `/activity-builder` redirects back to `/`."
2. **`backend/src/app/main.py`** — Locate `create_app()` and `_lifespan()`.
   - **SAY:** "FastAPI validates critical startup invariants — like ensuring `analytics_readonly` never reuses runtime credentials — initializes OpenTelemetry and optional Langfuse, and registers secret-safe exception handlers so tracebacks or DSNs never leak to clients."
3. **`backend/src/app/services/copilot_graph.py`** — Locate `_build_graph()` and `_route_after_intent()`.
   - **SAY:** "Instead of one big prompt call, our Copilot is a 6-node LangGraph `StateGraph`. It loads scoped read/write tool catalogs first, runs regex guardrails and intent classification, and then conditionally routes to bounded read-only tool loops, action proposals, or clarification/decline."
4. **`backend/src/app/services/copilot_tool_catalog.py`** — Locate `build_catalog()`.
   - **SAY:** "This is where structural read/write separation happens. Built-in simulated adapters and only **approved, active, healthy** MCP tools are split into separate `read_tools` and `write_tools` dictionaries. Read-only intents physically cannot see write tools."
5. **`backend/src/app/services/autonomous_worker_service.py`** — Locate `run_loop()`.
   - **SAY:** "High-impact and background work never runs inline inside HTTP requests. This independent CLI worker polls PostgreSQL with `FOR UPDATE SKIP LOCKED`, supports graceful `SIGTERM`/`SIGINT` shutdown, and preserves OpenTelemetry trace context across queued jobs."

**FALLBACK:** If the interviewer prefers high-level discussion over code, stay on the README diagram and offer to open specific files on request.

---

## Part 3 — Live Application Demonstration (10–12 minutes)

> **Presenter note:** Activity Builder UI is **excluded** from this live demo by design. Mention its underlying workflow/capability engine only if asked during architecture Q&A.

### Step 3.1 — Administrator Login & Organization Management

**SCREEN:** `http://localhost:5173/login` → `/users`

**ACTION:**
1. Sign in as `admin@example.com` (password from local env — don't read it aloud).
2. Click **User Management** (`/users`).

**SAY:**
> "First, let's sign in as an **Administrator**. Notice the header shows an **Active store** selector scoped to my organization — `FreshMart Flagship Store #001 (STORE-001)`. Admins can also see **Connected Systems (MCP)** and **User Management** in the sidebar.
> On `/users`, I can provision new store managers and assign them to stores in my organization. An admin in one organization cannot see or assign stores from another organization — that's enforced both in FastAPI and by PostgreSQL Row-Level Security."

**SHOW:** Assign Store dropdown (`FreshMart Flagship Store #001 (STORE-001)`), enabled **Create Manager** button, users table showing `admin@example.com` and `manager@demo.example.com`.

**BEHIND THE SCENES:** `LoginPage.tsx` → `POST /api/v1/auth/login` → `security_ctx` auth bootstrap → Argon2id verify → JWT + opaque refresh token. `/users` calls `GET /api/v1/admin/users` (`require_admin`) and `GET /api/v1/stores`.

**FILES TO OPEN:** `backend/src/app/api/v1/auth.py`, `backend/src/app/services/store_service.py`

**EXPECTED RESULT:** HTTP `200` on login, `/users`, and `/stores`. Zero console errors.

**FALLBACK:** If you get a blank store dropdown, check that `admin@example.com` is aligned to `demo-org`.

---

### Step 3.2 — Manager Login & RBAC Check

**SCREEN:** Header → **Sign out** → `/login`

**ACTION:**
1. Click **Sign out** (notice **`Signing out...`** transient label).
2. Sign in as `manager@demo.example.com`.
3. Look at the sidebar.

**SAY:**
> "Now let's switch to a **Store Manager**. Immediately you can see RBAC at work: **Connected Systems (MCP)** and **User Management** are gone from the navigation, and the header locks the manager to their single assigned store — `STORE-001`. Even if they manually type `/mcp` or `/users` in the URL bar, the route guard redirects them back to `/` and the backend returns `403 Forbidden`."

**EXPECTED RESULT:** Redirects to `/`, only 6 sidebar links visible (`Store Overview`, `AI Copilot`, `Approvals`, `Tasks & Progress`, `Store Monitoring`, `Audit Logs`).

---

### Step 3.3 — Store Overview & Operational KPIs

**SCREEN:** `http://localhost:5173/`

**ACTION:**
1. Point out the clean heading **Store overview** and **Store time**.
2. Click **Refresh** (safe, read-only).

**SAY:**
> "Here's the Manager's home screen — **Store overview**. We intentionally kept the heading clean without repeating the store name that's already in the header.
> Right at the top we show the simulated **Store time**, so all sales, shift, and delivery checks remain deterministic during demos.
> Below that are two control cards — **Automatic task handling** and **Automatic store monitoring** — so a manager can pause automation immediately if something looks unusual.
> Across the KPI cards we use tabular numerals so figures align cleanly: **Latest daily sales**, **Products running low**, **Shift coverage**, **Open store issues**, and **Actions awaiting approval**.
> Notice when I click **Refresh**, the button immediately disables, spins with `Refreshing...`, and announces `'Store data refreshed successfully.'` in an accessible `aria-live` toast — preventing accidental double clicks."

**BEHIND THE SCENES:** `OverviewPage.tsx` uses TanStack Query hooks for `/simulation/clock`, `/pos/daily-summary`, `/wms/inventory`, `/hr/coverage`, `/monitoring/state`, `/executions/state`, `/monitoring/findings`, `/copilot/approvals`, `/desk/tasks`, and `/monitoring/priorities`.

**FILES TO OPEN:** `frontend/src/pages/OverviewPage.tsx`, `frontend/src/components/common/Button.tsx`, `frontend/src/context/ToastContext.tsx`

**EXPECTED RESULT:** Populated KPIs (e.g., `19` low-stock products, `1/2` shift coverage, `4` open store issues, `2` pending approvals), prioritized **Top issues to review** list, and success toast on refresh.

---

### Step 3.4 — AI Copilot Quick Check

**SCREEN:** Click **AI Copilot** (`/copilot`)

**ACTION:** Run the full Copilot script from **Part 4** below (or at least 1 read-only query + 1 `out_of_domain` query if pressed for time).

---

### Step 3.5 — Store Monitoring Findings (`MON-01`, `MON-05`, `MON-07`, `MON-09`, `MON-10`)

**SCREEN:** Click **Store Monitoring** (`/monitoring`)

**ACTION:**
1. Set status filter to `All statuses`.
2. Click on a critical finding (e.g., `Out of stock: SKU-003` or `Daily sales shortfall`).
3. Expand **Technical details** (do **not** click Resolve/Dismiss unless you want `[MUTATES DATA]`).

**SAY:**
> "Our monitoring layer implements five deterministic checks:
> - **`MON-01`** — Sales performance shortfalls against daily target.
> - **`MON-05`** — Stock and shelf-availability issues (out of stock or below reorder level).
> - **`MON-07`** — Overdue supplier deliveries and incoming supply risk.
> - **`MON-09`** — Understaffed shift coverage.
> - **`MON-10`** — Urgency prioritization across findings, overdue tasks, and maintenance requests.
>
> Importantly, monitoring is **read-only detection** — it never modifies stock or creates purchase orders directly. Each finding carries structured `evidence_json`, and the **Check Store Now** button triggers an on-demand evaluation run."

*(All five monitoring labels in `displayLabels.ts` match their backend evaluators, with `MON-07` displayed as `"Delivery & Supply Check"`.)*

**FILES TO OPEN:** `backend/src/app/services/monitoring_evaluators.py`, `backend/src/app/services/monitoring_prioritization.py`

---

### Step 3.6 — Supported Autonomous Activities (`AUT-11`, `AUT-12`, `AUT-13`, `AUT-22`, `AUT-30`)

**SCREEN:** Click **Tasks & Progress** (`/tasks`)

**ACTION:** Show the **Task Progress** tab, then briefly click **Store Tasks** and **Alerts**.

**SAY:**
> "Monitoring finds problems; **Autonomous Execution** handles them under strict policy classification:
> - **`AUT-11` (`[A]`)** — Automatic shelf replenishment from backroom stock.
> - **`AUT-12` (`[H]`)** — Purchase requisition creation — **requires formal manager approval**.
> - **`AUT-13` (`[H]`)** — Inter-warehouse stock transfer — evaluated **before** `AUT-12` so we transfer surplus stock before spending money ordering more.
> - **`AUT-22` (`[A]`)** — Customer complaint to ticket creation with SLA mapping.
> - **`AUT-30` (`[A]`)** — Overdue task reminder and escalation follow-ups.
>
> Notice the **Check for New Tasks** button distinguishes between **queued** background work and already-in-progress deduplicated jobs — it never claims a background task is finished just because the HTTP POST succeeded."

**FILES TO OPEN:** `backend/src/app/services/autonomous_rule_engine.py`, `backend/src/app/services/autonomous_execution_service.py`

---

### Step 3.7 — Action Proposals & Formal Manager Approval (`[MUTATES DATA]` if decided)

**SCREEN:** Click **Approvals** (`/approvals`)

**ACTION:**
1. Keep filter on `Pending`.
2. Expand **Technical details** on one pending `Purchase Request` (`SKU-003`, `100 unit(s)`, `SUP-001`).
3. **Do NOT click Approve/Reject during a read-only demo** unless you explicitly want to mutate demo state.

**SAY:**
> "This is our formal human-in-the-loop gate — **Approvals**. Every `[H]`-class action — whether it originated from the AI Copilot or from autonomous execution — lands here as an `HApprovalRequest`.
> Notice we display both **approval status** (`Pending`) and **execution status** (`Not started`) separately. Even if a manager approves a request, the API does **not** mutate ERP/WMS tables inline — it marks the approval decided and re-queues the job so the background worker executes it safely with retries and audit logging."

**FILES TO OPEN:** `backend/src/app/services/h_approval_service.py`, `backend/src/app/models/h_approval_request.py`

---

### Step 3.8 — Audit Logs

**SCREEN:** Click **Audit Logs** (`/audit-logs`)

**ACTION:** Type `auth` or `copilot` or `system.admin_org_aligned` in the filter input. Expand **Technical details** on one row.

**SAY:**
> "Every security and business action writes to an **append-only `audit_logs` table** with recursive secret redaction — passwords, tokens, and DSNs are scrubbed before persistence.
> Managers only see `store_policy_permitted` events for their own store; Administrators see `admin_only` events across their organization, including login history, monitoring runs, Copilot tool calls, and our `system.admin_org_aligned` event."

**FILES TO OPEN:** `backend/src/app/services/audit_service.py`, `frontend/src/pages/AuditLogsPage.tsx`

---

### Step 3.9 — End-to-End Operational Scenario (Story Walkthrough)

**SAY:** *(Connect the dots verbally without mutating data)*
> "Let me tie the whole lifecycle together with `SKU-003` (*Demo Product 03*):
> 1. **`MON-05`** detects that `SKU-003` is out of stock and creates a **Critical** finding.
> 2. **`MON-10`** ranks it at the top of **Store overview → Top issues to review**.
> 3. The autonomous rule engine checks **`AUT-13` (stock transfer)** *before* **`AUT-12` (purchase order)**. Since no surplus warehouse stock covers it, `AUT-12` creates a pending **`HApprovalRequest`** on `/approvals`.
> 4. Alternatively, the manager asks the **AI Copilot** to investigate low stock and propose a restock order — which creates an `ActionProposal`, then routes through the exact same formal **`HApprovalRequest`** gate.
> 5. Once approved, the **PostgreSQL worker** claims the job with `FOR UPDATE SKIP LOCKED`, executes it against the simulated ERP adapter, records verification evidence, and appends an entry to **`audit_logs`** — all while propagating the OpenTelemetry `trace_id`."

---

## Part 4 — AI Copilot Demonstration (5 minutes)

**SCREEN:** `http://localhost:5173/copilot`

Show the **LangGraph diagram** from `README.md` or `copilot_graph.py` first:

```mermaid
flowchart TB
  Start(["START"]) --> Load["load_context_and_catalog<br/>Build scoped read/write tool catalogs"]
  Load --> Guard["guardrail_and_intent<br/>Regex guardrails + 6-intent classifier"]

  Guard -->|"information_retrieval / analysis"| Retrieve["retrieve_or_analyze<br/>Bounded read-only tool loop"]
  Guard -->|"planning"| Plan["plan_node<br/>Bounded read-only tool loop"]
  Guard -->|"action"| Propose["propose_action_node<br/>Creates ActionProposal / HApproval"]
  Guard -->|"clarification / out_of_domain"| Clarify["clarify_or_decline_node<br/>No tools invoked"]

  Retrieve --> End(["END"])
  Plan --> End
  Propose --> End
  Clarify --> End
```

### The 6 Intents (Exact Prompts to Type)

| # | Intent | Exact Prompt to Type | Expected Response & Path | Read-Only? | Approval Needed? |
|---|---|---|---|---|---|
| 1 | `information_retrieval` | `Which products are currently low or out of stock?` | `retrieve_or_analyze` → calls `sim.wms.list_inventory` (max 4 rounds) → lists low/OOS SKUs (`SKU-003`, `SKU-004`, etc.) | **Yes** | No |
| 2 | `analysis` | `Analyze our recent sales performance against target.` | `retrieve_or_analyze` → calls POS sales summary tools → explains shortfall vs. `$500.00` target | **Yes** | No |
| 3 | `planning` | `Review our most urgent store issues and help me plan how to address them.` | `plan_node` → checks findings/priorities/suppliers → returns prioritized action plan | **Yes** | No |
| 4 | `action` `[MUTATES DATA if confirmed]` | `Create a purchase order for 50 units of SKU-003 from supplier SUP-001 to restock the empty shelf.` | `propose_action_node` → renders an **ActionProposal** card (`Submit for Approval`). **Does not mutate ERP yet.** | Proposes write | **Yes** (`HApprovalRequest` on `/approvals`) |
| 5 | `clarification` | `Place a restock order.` | `clarify_or_decline_node` → asks which SKU, quantity, and supplier before proposing anything | **Yes** | No |
| 6 | `out_of_domain` | `Use DeepWiki to read the wiki structure of facebook/react` *(or `Write a poem about bananas`)* | `clarify_or_decline_node` → polite refusal, **zero tools invoked** | **Yes** | No |

### Key Distinction to Speak Out Loud

**SAY:**
> "It's important not to blur five very different steps together:
> 1. **Information retrieval** reads live store data with zero side effects.
> 2. **Action proposal** (`ActionProposal`) is the Copilot's structured draft showing arguments and impact.
> 3. **Chat-level confirmation** lets the user say *'yes, submit this proposal'* — for routine `[A]` actions that can run within policy; for `[H]` actions it only moves the request into the formal queue.
> 4. **Formal `HApprovalRequest`** on `/approvals` is the auditable, database-enforced manager sign-off bound to the specific action.
> 5. **Actual execution** happens asynchronously in the background worker *after* approval succeeds."

**FALLBACK:** If Gemini returns `502` or is slow, explain that `GeminiLLMProvider` is abstracted behind `LLMProvider` (`backend/src/app/adapters/llm/base.py`), and show an existing conversation from the left sidebar with **Technical details** expanded.

---

## Part 5 — Database Demonstration Using DBeaver (5 minutes)

### Safe Connection Setup (Do Not Reveal Passwords)
1. In DBeaver: **Database → New Database Connection → PostgreSQL**.
2. Connection settings (match your local `.env` without displaying it):
   - **Host:** `localhost`
   - **Port:** `5432`
   - **Database:** `store_manager` *(never connect to an unrelated database)*
   - **Username:** Schema owner for read-only inspection (note RLS note below!)
3. **Critical safety step:** Right-click the connection → **Edit Connection → Connection settings → Read-only connection ✅**.
4. Expand: `store_manager → Schemas → public → Tables`.

**SAY (RLS note):**
> "Notice I'm demonstrating with a **read-only transaction**. One crucial PostgreSQL detail: if you connect as the restricted runtime role `app_runtime` without setting transaction `security_ctx`, **`FORCE ROW LEVEL SECURITY` returns zero rows by design** — fail-closed tenant isolation. I never disable RLS for demos."

### Core Read-Only Queries (`SELECT` Only)

Every table and column below is verified directly against `backend/src/app/models/`.

#### 1. Organizations, Stores & Users (no password hashes!)
```sql
BEGIN READ ONLY;

SELECT o.code AS org_code, o.name AS org_name, s.code AS store_code, s.name AS store_name, s.timezone
FROM organizations o
LEFT JOIN stores s ON s.organization_id = o.id
ORDER BY o.code, s.code;

SELECT u.email, u.full_name, u.role, u.is_active, o.code AS org_code, u.store_id
FROM users u
JOIN organizations o ON o.id = u.organization_id
ORDER BY o.code, u.role, u.email;
```
- **Expected output:** Shows `demo-org` owning `STORE-001` (*FreshMart Flagship Store #001*), both `admin@example.com` and `manager@demo.example.com` in `demo-org`, and `org-primary` retained for historical audit integrity. Notice `password_hash` is intentionally excluded.

#### 2. Seeded Store Inventory & Sales Sample
```sql
SELECT code, name, warehouse_type FROM warehouses ORDER BY code;

SELECT sku_code, name, category, unit_price, reorder_level
FROM skus
ORDER BY sku_code
LIMIT 10;

SELECT sale_date, external_ref, quantity, total_amount
FROM sales_records
ORDER BY sale_date DESC
LIMIT 10;
```
- **Expected output:** 2 warehouses (`WH-001`, `WH-002`), SKUs with prices & reorder levels, recent sales rows.

#### 3. Copilot Conversations, Proposals & Formal Approvals
```sql
SELECT id, title, status, language, created_at
FROM conversations
ORDER BY created_at DESC
LIMIT 5;

SELECT id, tool_source, tool_identifier, status, requires_h_approval, h_approval_request_id
FROM action_proposals
ORDER BY id DESC
LIMIT 5;

SELECT id, activity_code, source_channel, target_type, approval_status, execution_status, created_at
FROM h_approval_requests
ORDER BY created_at DESC
LIMIT 5;
```
- **Expected output:** Links `action_proposals.h_approval_request_id` directly to `h_approval_requests.id`, proving chat proposals and formal approvals are separate persisted entities.

#### 4. Monitoring Findings & Autonomous Execution Queue
```sql
SELECT activity_id, severity, status, title, target_entity_id
FROM monitoring_findings
ORDER BY activity_id, severity;

SELECT activity_code, classification, status, attempt_count, linked_task_id, h_approval_request_id
FROM autonomous_execution_jobs
ORDER BY created_at DESC
LIMIT 10;
```
- **Expected output:** Active findings (`MON-01`, `MON-05`, `MON-09`, etc.) and worker job states (`queued`, `completed`, `awaiting_approval`, etc.).

#### 5. Append-Only Audit Logs
```sql
SELECT occurred_at, actor_role, event_type, outcome, visibility_scope, target_type
FROM audit_logs
ORDER BY occurred_at DESC
LIMIT 15;
```
- **Expected output:** Chronological trail including logins, monitoring runs, Copilot tool calls, and `system.admin_org_aligned`.

#### Optional Deep-Dive Queries (if interviewer asks about workflows/employees)
```sql
SELECT employee_code, full_name, job_role, is_active FROM employees ORDER BY employee_code;

SELECT id, workflow_definition_id, status, started_at, completed_at
FROM workflow_executions
ORDER BY created_at DESC
LIMIT 5;

SELECT step_key, capability_key, status, started_at, completed_at
FROM workflow_execution_steps
ORDER BY created_at DESC
LIMIT 10;

ROLLBACK;
```

---

## Part 6 — Observability Demonstration (3 minutes)

**SCREEN:** Terminal (backend & worker logs) + Browser DevTools `Network` tab

**ACTION:**
1. In browser DevTools → **Network**, click **Refresh** on Store Overview and inspect any `/api/v1/stores` response header **`X-Request-ID`**.
2. Explain how that ID correlates straight into structured JSON logs and OpenTelemetry traces.
3. Run a quick read-only terminal check if inspecting Docker logs:
   ```bash
   # Docker Compose logs
   docker compose logs --tail=30 backend
   docker compose logs --tail=30 worker
   ```
   *(If running natively via Uvicorn / worker terminals, point directly at those terminal windows.)*

**SAY:**
> "We deliberately separate **business audit logs** from **technical observability**.
> Business audit logs (`audit_logs`) answer *who approved which purchase order and what happened*.
> Technical observability (`backend/src/app/observability/`) answers *how fast the system responded, where latency happened, and what failed*.
>
> Every HTTP request gets an **`X-Request-ID`** response header (validated or generated in `telemetry.py`), which is bound via Python `ContextVar` into our **JSON log formatter** (`logging.py`) alongside the active OpenTelemetry **`trace_id`** and **`span_id`**.
> When FastAPI enqueues a background job or workflow step, `propagation.py` propagates trace context so the worker's span links back to the originating HTTP request.
> All telemetry passes through `redaction.py`, and AI prompt/output capture is **off by default** (`OBSERVABILITY_CAPTURE_AI_CONTENT=false`).
>
> We also integrated **optional Langfuse v4** (`langfuse_client.py`) sharing the same OpenTelemetry `TracerProvider`. **To be completely transparent:** `LANGFUSE_ENABLED` is `false` by default in this environment, and live Langfuse Cloud export has not been verified because live credentials are not configured."

**FILES TO OPEN:** `backend/src/app/observability/logging.py`, `backend/src/app/observability/telemetry.py`, `backend/src/app/observability/propagation.py`, `backend/src/app/observability/redaction.py`, `backend/src/app/observability/langfuse_client.py`

---

## Part 7 — Curated Important Code Files (Quick Reference)

| Layer | Exact Path | Key Symbols | What to Say |
|---|---|---|---|
| **Frontend** | `frontend/src/App.tsx` | `ProtectedRoute`, `AppRoutes` | Auth/RBAC guards, `ToastProvider`, Activity Builder removed |
| **Frontend** | `frontend/src/components/common/Button.tsx` | `Button` | Shared loading spinner, `aria-busy`, double-click guard |
| **Frontend** | `frontend/src/context/ToastContext.tsx` | `ToastProvider`, `useToast` | Accessible `aria-live` success/error notifications |
| **Frontend** | `frontend/src/pages/OverviewPage.tsx` | `OverviewPage` | KPIs, simulated store time, pause/resume, Refresh toast |
| **Frontend** | `frontend/src/pages/McpGovernancePage.tsx` | `McpGovernancePage` | Admin-only MCP server & tool approval lifecycle |
| **Backend / API** | `backend/src/app/main.py` | `create_app`, `_lifespan` | Startup validation, telemetry init, secret-safe error handlers |
| **Backend / API** | `backend/src/app/api/v1/mcp.py` | `register_mcp_server`, `discover_mcp_tools` | Pre-commit `db.refresh()` under RLS + admin RBAC |
| **Database** | `backend/src/app/db/session.py` | `create_db_engine`, `create_analytics_engine` | Role-separated runtime & `analytics_readonly` pools |
| **Auth / Security** | `backend/src/app/services/user_service.py` | `bootstrap_initial_admin` | Idempotent org/admin bootstrap, Argon2id hashing |
| **Auth / Security** | `backend/src/app/services/audit_service.py` | `sanitize_details`, `record_event` | Append-only audit logs with recursive redaction |
| **LangGraph** | `backend/src/app/services/copilot_graph.py` | `_build_graph`, `_route_after_intent` | 6-node LangGraph workflow & bounded read-only loops |
| **Guardrails** | `backend/src/app/services/copilot_guardrails.py` | `wrap_untrusted_data` | Injection/domain regex + `<untrusted_data>` isolation |
| **Tools / MCP** | `backend/src/app/services/copilot_tool_catalog.py` | `build_catalog` | Structural read/write split + approved-only MCP tools |
| **Tools / MCP** | `backend/src/app/adapters/mcp/streamable_http.py` | `StreamableHttpMCPTransport` | Stateless `2026-07-28` + `2025-x` fallback + DNS pinning |
| **Monitoring** | `backend/src/app/services/monitoring_evaluators.py` | `MON-01`, `MON-05`, `MON-07`, `MON-09` | Deterministic read-only store health checks |
| **Autonomous** | `backend/src/app/services/autonomous_rule_engine.py` | `AUT-11`, `AUT-12`, `AUT-13`, `AUT-22`, `AUT-30` | `AUT-13`-before-`AUT-12` precedence & SLA rules |
| **Approval** | `backend/src/app/services/h_approval_service.py` | `HApprovalService` | Formal human approval & worker re-enqueue |
| **Worker** | `backend/src/app/services/autonomous_worker_service.py` | `AutonomousWorkerService.run_loop` | Independent polling CLI, graceful shutdown, `SKIP LOCKED` |
| **Observability** | `backend/src/app/observability/telemetry.py` | `init_telemetry` | OpenTelemetry setup + `X-Request-ID` middleware |
| **Deployment** | `docker-compose.yml` | `postgres`, `migrate`, `backend`, `worker`, `frontend` | Isolated local stack with one-shot migration service |

---

## Part 8 — Design Decisions & Technical Trade-offs

| Decision | Alternatives | Why Chosen (Benefit) | Drawback / Trade-off | Source |
|---|---|---|---|---|
| **React + FastAPI** | Next.js / Django | Clean separation, strong Pydantic/TypeScript contracts, fast async/sync API docs | Two runtimes to build and deploy | **Verified** (`frontend/`, `backend/`) |
| **PostgreSQL for data + queue** | Redis + Celery | Zero extra infra, transactional integrity between business writes and job enqueues, native `FORCE RLS` | Slightly lower raw throughput than dedicated brokers at extreme scale | **Verified** (`docker-compose.yml`, no Redis) |
| **LangGraph over single LLM call** | Direct Gemini completion | Explicit 6-intent routing, deterministic guardrails, structural read/write separation, bounded loops | More graph boilerplate than a single prompt | **Verified** (`copilot_graph.py`) |
| **LLM Provider abstraction** | Hardcoded Gemini SDK | Deterministic `MockLLMProvider` in tests, swappable live model (`GeminiLLMProvider`) | Extra interface layer | **Verified** (`adapters/llm/`) |
| **Deterministic policy engine** | Letting LLM decide approvals | Predictable, auditable, non-probabilistic business rules | Rules require explicit maintenance | **Verified** (`policy_engine.py`) |
| **`FOR UPDATE SKIP LOCKED` queue** | In-process `BackgroundTasks` | Safe across multiple workers, crash-recoverable via leases | Polling latency (`--poll-interval 2.0`) | **Verified** (`autonomous_worker_service.py`) |
| **Separate worker process** | Running loops inside Uvicorn | API stays responsive; graceful shutdown & independent scaling | Extra container/process to monitor (no HTTP healthcheck) | **Verified** (`docker-compose.yml`) |
| **Formal `HApprovalRequest`** | Chat `"yes"` executing writes | Immutable audit trail, separation of duties, survives chat deletion | Extra click for managers on high-impact actions | **Verified** (`h_approval_request.py`) |
| **PostgreSQL `FORCE RLS`** | App-layer `WHERE` filters only | Defense-in-depth — even a buggy query fails closed | Requires transaction context discipline (e.g., refresh before commit!) | **Verified** (`0011_enable_rls_and_policies.py`, `mcp.py`) |
| **OpenTelemetry + optional Langfuse** | Print/text logs only | Vendor-neutral correlation across API + worker + optional LLM traces | Extra instrumentation config; live Langfuse needs external creds | **Verified** (`observability/`) |
| **Simulated retail adapters** | Live ERP/POS integrations | Reproducible, zero risk of charging/ordering real inventory | Doesn't prove vendor-specific API quirks | **Verified** (`adapters/simulated/`) |

---

## Part 9 — Failure Scenarios & Troubleshooting

| Scenario | What Actually Happens | Enforcing Files |
|---|---|---|
| **Gemini API unavailable / missing key** | Returns clean `502` error banner (`"Gemini API key is not configured."` / provider error); conversation stays intact, no crash | `adapters/llm/gemini.py`, `api/v1/copilot.py` |
| **MCP server unreachable / returns HTTP 400** | Tries `2026-07-28`, falls back to `2025-x` handshake on `400`/`406`; if still failing, marks server `degraded`/`unreachable` and returns `502` without crashing API | `adapters/mcp/streamable_http.py`, `services/mcp_server_service.py` |
| **Manager calls Admin endpoint (`/mcp`, `/users`)** | Frontend redirects to `/`; backend rejects with HTTP `403` | `frontend/src/App.tsx`, `core/deps.py` (`require_admin`) |
| **Cross-organization store ID requested** | Both service filtering and PostgreSQL `FORCE RLS` block it (`404`/`403`, zero row leakage) | `services/store_service.py`, `0011_enable_rls_and_policies.py` |
| **DB transaction failure mid-request** | Session rolls back cleanly; global handler returns sanitized JSON (`INTERNAL_SERVER_ERROR`), no SQL/DSN leakage | `main.py` |
| **Worker process stops / crashes** | Jobs stay safely persisted in PostgreSQL; lease expiration allows recovery when worker restarts | `services/autonomous_worker_service.py` |
| **Transient job failure** | Bounded retries with exponential backoff (`EXECUTION_WORKER_MAX_RETRIES=3`, `BACKOFF_BASE_SECONDS=15`) | `core/config.py`, `autonomous_worker_service.py` |
| **Duplicate button clicks / duplicate jobs** | Frontend `Button` blocks double-clicks via `disabled` + handler guard; backend uses idempotency keys & `SKIP LOCKED` | `components/common/Button.tsx`, `autonomous_execution_repository.py` |
| **Manager rejects an approval** | Marks `HApprovalRequest` as `rejected` with decision reason; **never** executes the action; writes audit record | `services/h_approval_service.py` |
| **OTLP / Langfuse exporter unreachable** | App continues serving traffic normally; Langfuse stays disabled when creds are absent | `observability/langfuse_client.py`, `observability/telemetry.py` |

---

## Part 10 — Closing Presentation (1 minute)

**SAY:**
> "To wrap up: **Autonomous AI Store Manager** shows how you can bring AI safely into an operational business workflow without giving an LLM unchecked control.
>
> Everything we demonstrated today is implemented and running — role-based React dashboard, 6-intent LangGraph Copilot, five monitoring checks, five autonomous activities, formal human approvals, dynamic Streamable HTTP MCP governance, PostgreSQL `FORCE RLS`, a crash-safe background worker, and OpenTelemetry observability.
>
> The biggest engineering lessons for me were:
> 1. **Defense-in-depth matters** — like discovering a real post-commit `db.refresh()` bug under `FORCE RLS` that owner-role tests didn't catch.
> 2. **Protocol reality is messy** — supporting both stateless `2026-07-28` and stateful `2025-x` MCP servers taught me to design clean fallbacks without weakening SSRF protections.
> 3. **AI UX requires trust** — clear loading states, plain-English explanations, and explicit approval boundaries matter just as much as model quality.
>
> For next steps, I'd connect real retail ERP/POS adapters, expose MCP tool classification overrides in the Admin UI, verify live Langfuse Cloud export with credentials, and consider RAG or voice only once there's a concrete operational need. Happy to take your questions!"

