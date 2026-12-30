# Autonomous AI Store Manager — Complete 30-Minute Live Demo Script & Technical Presentation Guide

> **Purpose:** This guide is a complete, beginner-friendly, code-verified playbook for delivering a 30-minute live demonstration and technical evaluation of the **Autonomous AI Store Manager** platform. Every file path, class, function, endpoint, SQL view, and code excerpt in this document was verified directly against the repository implementation.
>
> **Important Distinction:** Any **illustrative example** (such as a sample JSON query plan or compiled SQL query for a live prompt) is explicitly labeled **Illustrative Example**. All **code snippets** marked **Production Code** are copied verbatim from the repository.

---

## Quick Reference — Presentation Pacing (Exactly 30 Minutes)

| # | Section | Time Window | Duration | Core Focus |
|---|---|---|---|---|
| 1 | Introduction & Business Problem | 00:00 – 03:00 | **3 min** | Supermarket pain points, siloed systems, what this platform solves |
| 2 | Application Overview & Architecture | 03:00 – 07:00 | **4 min** | End-to-end architecture, FastAPI, LangGraph, Gemini, PostgreSQL, MCP, trust boundaries |
| 3 | Operational Intelligence — Path A | 07:00 – 12:00 | **5 min** | 4 live queries via deterministic read-only store capabilities |
| 4 | Dynamic Analytics — Path B | 12:00 – 19:00 | **7 min** | 2 live queries + full 11-stage technical pipeline & anti-SQLi design |
| 5 | Advanced Analytics | 19:00 – 23:00 | **4 min** | Calculated metrics, simulated clock, staffing gaps, composite analytics, missing periods |
| 6 | Security, Privacy & Approval | 23:00 – 28:00 | **5 min** | Privacy protection, cross-store refusal, RLS/tickets, approval-gated `ActionProposal` |
| 7 | Conclusion | 28:00 – 30:00 | **2 min** | Capabilities, architecture, security, business value, future roadmap |
| | **Total** | **00:00 – 30:00** | **30 min** | |

---

## Verified Demo Environment Context

| Setting | Verified Value | Code / Config Source |
|---|---|---|
| Backend URL | `http://127.0.0.1:8000` | FastAPI app (`backend/src/app/main.py`) |
| Frontend URL | `http://127.0.0.1:5173/` | React 19 + TypeScript + Vite (`frontend/src/App.tsx`) |
| Demo Database | `store_manager_demo` | PostgreSQL 16 |
| Migration Revision | `0020_analytics_retail_views` | `backend/alembic/versions/0020_analytics_retail_views.py` |
| App DB Role | `app_runtime` | `FORCE ROW LEVEL SECURITY`, `NOBYPASSRLS` |
| Analytics DB Role | `analytics_readonly` | `NOINHERIT`, `NOBYPASSRLS`, read-only transactions |
| Feature Flag | `COPILOT_DYNAMIC_ANALYTICS_ENABLED` | Defaults to `False` in `backend/src/app/core/config.py`; enabled only in the demo process |
| Simulated Store Date | **December 16, 2026** | `SimulatedClock` table (`app/models/simulation.py`) |
| Manager Store | `STORE-001` | Store-scoped Manager account |
| Verified Rehearsal | 70 unit tests passed, 13 PostgreSQL integration tests passed, Ruff passed, Mypy passed (9 Dynamic Analytics files), `git diff --check` passed | Zero blockers |

> **Codebase Verification Note (README vs. Actual Migration):** `README.md` still references migrations `0001`–`0019` and "16 `security_invoker` views" in its diagram. The actual codebase is at migration **`0020_analytics_retail_views`**, which adds `v_suppliers`, `v_purchase_orders_enriched`, `v_sales_vs_targets`, and `v_shift_coverage_gap`—bringing the live analytics catalog (`ANALYTICS_DATASET_CATALOG` in `backend/src/app/services/analytics_catalog.py`) to **20 curated views + 1 simulated-clock function (`fn_sales_inventory_window`) = 21 datasets**.

> **Known Non-Blocking Demo Limitation:** Asking *"Show sales trends for the last 90 days"* can be rejected by the deterministic validator if the planner selects `date_grain` without selecting a date dimension (`date_grain requires a date or timestamp dimension to be selected.` in `analytics_query_validator.py`). For the live demo, always phrase it explicitly as: **"Show daily sales trends for the last 90 days."**

### Quick Reference — Verified Live Demo Numbers (STORE-001, Dec 16, 2026)

| Query / Metric | Verified Result | Notes |
|---|---|---|
| Path A Total Sales (this month) | **$945.09** | Via `sim.pos.get_daily_summary` |
| Path B `sales_records` Total | **$937.11** | Difference of **$7.98** from same-day POS transactions |
| Low Stock | **2 out-of-stock SKUs** + **7 additional low-stock SKUs** | Unique SKU counts |
| Pending Purchase Orders | **5** | Via `sim.erp.list_purchase_orders` |
| Monthly PO Spend | **$1,363.05** | `total_po_spend` calculated metric (`ordered_quantity * unit_cost`) |
| Monthly Staffing Gap | **1 Cashier shortage** (1 scheduled vs. 2 required) | `gap_count < 0` means shortage; `> 0` means surplus |
| Sales Target Attainment | **23.43%** | `target_attainment_pct` calculated metric |
| Previous Month Sales | No sales records found | Reported plainly without inventing numbers |

---

# Part 1: Timed 30-Minute Live Presentation Script

---

## Section 1: Introduction and Business Problem (00:00 – 03:00 | 3 Minutes)

### What to Show on Screen
- Start on the **Login Page** (`frontend/src/pages/LoginPage.tsx`) or the **Overview Dashboard** (`/` — `frontend/src/pages/OverviewPage.tsx`) already signed in as the `STORE-001` Manager.

### Speaking Script (Simple English)
> "Good morning/afternoon everyone. Today I am presenting the **Autonomous AI Store Manager**—a full-stack AI operations platform designed to help supermarket managers run their stores faster, more accurately, and safely.
>
> First, let's think about the real-world problem a supermarket manager faces every single day. Imagine you are managing a busy store like **STORE-001**. At 9 AM, you want to answer one simple question: *'Why are sales behind target this week, and what should I do about it?'*
>
> In most supermarkets, the answer is trapped across **four or five disconnected systems**:
> - **POS** (Point of Sale) knows what sold today.
> - **WMS** (Warehouse Management System) knows how much stock is on the shelf and in the backroom.
> - **ERP** (Enterprise Resource Planning) knows which purchase orders are pending with suppliers.
> - **HR** knows which employees are scheduled and whether a shift is short-staffed.
> - **Task Desk** tracks operational tasks, customer complaints, and service tickets.
>
> Because these systems don't talk to each other in one place, managers spend hours exporting spreadsheets, switching tabs, and manually piecing facts together. And if you try to solve this with a basic AI chatbot, two dangerous things happen:
> 1. The AI **guesses or hallucinates numbers** instead of reading verified store data.
> 2. Or worse, if you give an AI direct database access to write SQL or place orders, it can **leak private data, cross into another store's records, or make expensive mistakes automatically**.
>
> The **Autonomous AI Store Manager** solves this with three core goals:
> 1. **Grounded AI Assistance:** Every answer comes from verified store tools or strictly validated analytics queries—never LLM guesswork.
> 2. **Dual-Path Intelligence:** Simple daily questions run fast, tested operational capabilities (**Path A**), while flexible analytical questions use a secure, structured **Dynamic Analytics engine** (**Path B**).
> 3. **Human-in-the-Loop Safety:** Reading data is automatic and isolated, while any state-changing action—like creating a purchase requisition—always requires a formal **ActionProposal** and explicit manager approval.
>
> Let's look at how the system is built, and then I'll demonstrate every layer live."

### Key Takeaways to Emphasize
- Separate POS, WMS, ERP, HR, and Task Desk systems create manual overhead.
- Unconstrained chatbots hallucinate or pose SQL/action safety risks.
- This project combines grounded intelligence, database-enforced isolation, and formal human approval.

---

## Section 2: Application Overview and Architecture (03:00 – 07:00 | 4 Minutes)

### What to Show on Screen
- Briefly click through the main Manager navigation in the sidebar (`frontend/src/components/layout/Sidebar.tsx`):
  1. **Overview** (`/`) — KPIs, store health summary (`OverviewPage.tsx`)
  2. **Copilot** (`/copilot`) — Conversational AI assistant (`CopilotPage.tsx`)
  3. **Approvals** (`/approvals`) — Formal H-type approval queue (`ApprovalsPage.tsx`)
  4. **Tasks & Execution** (`/tasks`) — Autonomous jobs & status (`TasksExecutionPage.tsx`)
  5. **Monitoring** (`/monitoring`) — Proactive findings (`MonitoringPage.tsx`)
  6. **Audit Logs** (`/audit-logs`) — Immutable audit trail (`AuditLogsPage.tsx`)
- Note briefly that Administrators also have `/mcp` (`McpGovernancePage.tsx`), `/users` (`UserManagementPage.tsx`), and `/activity-builder` (`ActivityBuilderPage.tsx`, kept as backend extensibility infrastructure).
- Show the architecture diagram below (adapted from `README.md` and updated to match migration `0020_analytics_retail_views` with **20 views + 1 function**).

### Actual System Architecture Diagram

```mermaid
flowchart TB
  subgraph Client["Client (Browser)"]
    FE["React 19 + TypeScript + Vite<br/>(Manager & Administrator UI)"]
  end

  subgraph API["Backend API Trust Boundary (FastAPI)"]
    Auth["Auth & RBAC (core/deps.py)<br/>JWT + Active Session Check + security_ctx"]
    Graph["LangGraph CopilotGraph<br/>decide_copilot_route()"]
    PathA["Path A — Direct & MCP<br/>Internal Adapters (POS, WMS, ERP, HR, Task Desk)<br/>+ Approved MCP (Streamable HTTP)"]
    PathB["Path B — Dynamic Analytics<br/>(flag default=False; enabled in demo)<br/>AnalyticsQueryPlan -> Catalog Validator<br/>-> Parameterized SQL Compiler"]
    Gov["Governed Actions<br/>ActionProposal -> PolicyEngine<br/>-> HApproval -> Verification"]
    AnaSvc["AnalyticsService<br/>30s Single-Use Ticket + Audit<br/>+ Restore Caller security_ctx"]
  end

  subgraph LLM["External LLM Boundary (No DB Access / No Raw SQL)"]
    Provider["LLMProvider<br/>GeminiLLMProvider (bounded 429 retry)<br/>/ MockLLMProvider (tests)"]
  end

  subgraph Worker["Background Execution (Independent Process)"]
    ExecW["Execution Worker CLI<br/>Lease Recovery & Bounded Retries"]
  end

  subgraph MCPExt["External Systems"]
    MCPSrv["Approved MCP Servers<br/>(Streamable HTTP, Fernet Creds)"]
  end

  subgraph PG["PostgreSQL 16 (Migrations 0001–0020)"]
    AppDB[("app_runtime Role<br/>FORCE RLS • NOBYPASSRLS<br/>Domain Tables • Conversations<br/>audit_logs • Tickets • Job Queue")]
    AnaDB[("analytics_readonly Role<br/>NOBYPASSRLS • NOINHERIT • Read-Only<br/>20 security_invoker Views<br/>+ fn_sales_inventory_window")]
  end

  subgraph Obs["Observability (Separate from Business Audit)"]
    Otel["Structured JSON Logs + OpenTelemetry<br/>(Optional Langfuse v4, off by default)"]
  end

  FE -->|"/api/v1/* (Bearer JWT)"| Auth
  Auth --> Graph
  Graph -->|"Classify / Plan / Synthesize<br/>(<untrusted_data>)"| Provider
  Graph -->|"Direct / MCP / flag=False"| PathA
  Graph -->|"Eligible analytics & flag=True"| PathB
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

### Speaking Script (Simple English)
> "Here is the complete architecture running locally today.
>
> **On the frontend**, we have a **React 19 + TypeScript + Vite** single-page application using TanStack Query for API state. Every API call goes through a centralized client in `frontend/src/api/client.ts` that attaches the Bearer JWT access token and performs single-flight refresh-token rotation if a token expires.
>
> **On the backend**, we run **FastAPI** (`backend/src/app/main.py`) with routers mounted under `/api/v1` (`backend/src/app/api/router.py`). Before any Copilot endpoint runs, `get_current_context` in `backend/src/app/core/deps.py` validates the JWT, checks the **live PostgreSQL session**, and sets a **transaction-scoped `security_ctx`** inside PostgreSQL so the database itself knows which organization, store, and role this request belongs to.
>
> **Inside Copilot**, requests are orchestrated by a **LangGraph `StateGraph`** inside `backend/src/app/services/copilot_graph.py`. Instead of letting the AI roam freely, our graph enforces a strict sequence:
> 1. Load context, store clock, and allowed read/write tool catalogs.
> 2. Run deterministic domain and cross-store security guardrails, then classify intent with **Gemini** (`GeminiLLMProvider` in `backend/src/app/adapters/llm/gemini.py`).
> 3. Deterministically route the request in `decide_copilot_route()` (`copilot_routing_eligibility.py`) to one of five nodes: `retrieve_or_analyze` (Path A), `dynamic_analytics_node` (Path B), `plan_node`, `propose_action_node`, or `clarify_or_decline_node`.
>
> Notice the **three hard trust boundaries**:
> - **LLM Boundary:** Gemini **never** connects to PostgreSQL and **never** writes executable SQL. All external data is wrapped in `<untrusted_data>` tags to prevent prompt injection.
> - **Database Role Boundary:** Operational reads and writes run as `app_runtime` under `FORCE ROW LEVEL SECURITY`. Dynamic Analytics runs on a completely separate pooled role, `analytics_readonly` (`NOINHERIT`, read-only transactions), over **20 `security_invoker` views plus 1 simulated-clock function** (`0020_analytics_retail_views`).
> - **Action Approval Boundary:** Write requests are never executed directly by the chat graph. They produce an `ActionProposal` that requires explicit confirmation and, for high-impact actions like purchase requisitions, a formal `HApprovalRequest`."

### How Data Moves (Frontend → Backend → Database)
1. Manager types a question in `CopilotPage.tsx`.
2. `sendMessage()` in `frontend/src/api/copilot.ts` sends `POST /api/v1/copilot/conversations/{conversation_id}/messages`.
3. `submit_message()` in `backend/src/app/api/v1/copilot.py` calls `get_current_context()` (`core/deps.py`) → verifies JWT + active `UserSession` → calls `security_context.set_security_context()`.
4. `CopilotService.submit_message()` (`backend/src/app/services/copilot_service.py`) sanitizes input, loads memory/prior analytics context, and invokes `CopilotGraph.run_turn()`.
5. The graph executes either Path A (read-only tools on `app_db`), Path B (ticketed read-only query on `analytics_readonly`), Planning, Action Proposal, or Clarify/Decline.
6. Messages, proposals (if any), and audit events are saved in PostgreSQL, and `MessageTurnOut` returns JSON to the React UI, which renders it via `SafeMarkdown`.

---

## Section 3: Operational Intelligence — Path A (07:00 – 12:00 | 5 Minutes)

### What to Show on Screen
- Open **Copilot** (`/copilot`). Create a fresh conversation titled `Live Demo - STORE-001`.
- Enter the 4 questions below **one by one**.

### Speaking Script (Intro to Path A)
> "Let's start with **Path A — Operational Intelligence**. These are the everyday questions a store manager asks multiple times a day. For these questions, we **do not** generate SQL dynamically. Instead, LangGraph routes them to pre-built, tested, read-only store capabilities."

---

### Demo Question 3.1 — Total Sales This Month
- **What to say before entering:** *"First, let's check our headline sales for the current month based on the store's simulated clock, December 16, 2026."*
- **Exact text to enter:**
  ```text
  What were my total sales this month?
  ```
- **Expected response (verified):** Total sales of **$945.09** for the current month (December 2026 up to December 16, 2026), grounded in the simulated store clock rather than the host computer's OS date.
- **Actual LangGraph route:** `retrieve_or_analyze` (reason: `default_path_a` or `direct_internal_capability` depending on exact match in `decide_copilot_route`).
- **Actual backend capability invoked:** `sim.pos.get_daily_summary` (defined in `CopilotToolCatalog._simulated_read_tools()`).
- **Important files & functions:**
  - `backend/src/app/services/copilot_graph.py` → `_retrieve_or_analyze()`, `_run_read_only_tool_loop()`, `_accumulate_kpis()`
  - `backend/src/app/services/copilot_tool_catalog.py` → `CopilotToolCatalog.execute_read_tool()`
  - `backend/src/app/services/copilot_kpis.py` → `compute_sales_kpis()`, `detect_sales_discrepancies()`
  - `backend/src/app/adapters/simulated/pos_adapter.py` → `SimulatedPOSAdapter`
- **How data is retrieved:** The LLM issues a structured tool call (`sim.pos.get_daily_summary`) with `start_date`/`end_date` guided by `_build_store_clock_context()`. `CopilotToolCatalog` validates the arguments via `jsonschema`, queries PostgreSQL via `SimulatedPOSAdapter` under `app_runtime` + RLS, and returns the rows.
- **How result is presented:** `_accumulate_kpis()` computes deterministic KPIs (`compute_sales_kpis`) so the LLM does not do arithmetic itself. Tool output and KPIs are wrapped in `<untrusted_data>` tags, Gemini formats a concise plain-English response, and `SafeMarkdown` renders it in the UI.

---

### Demo Question 3.2 — Low Stock Products
- **What to say before entering:** *"Next, let's check which products need attention on the shelves or in the backroom."*
- **Exact text to enter:**
  ```text
  Which products have low stock?
  ```
- **Expected response (verified):** **2 out-of-stock SKUs** and **7 additional low-stock SKUs** (reported as unique product counts, with warehouse context where applicable).
- **Actual LangGraph route:** `retrieve_or_analyze` (reason: `direct_internal_capability`).
- **Actual backend capability invoked:** `sim.wms.list_inventory` (and optionally `sim.erp.list_purchase_orders` / `sim.erp.list_requisitions` if checking restock context).
- **Important files & functions:**
  - `backend/src/app/services/copilot_tool_catalog.py` → `_simulated_read_tools()` (`sim.wms.list_inventory`)
  - `backend/src/app/services/copilot_kpis.py` → `compute_inventory_kpis()`
  - `backend/src/app/adapters/simulated/wms_adapter.py` → `SimulatedWMSAdapter`
- **How data is retrieved:** Scoped strictly to `STORE-001` via `app_runtime` + `FORCE RLS` on `inventory_balances`, `warehouses`, and `skus`.
- **How result is presented:** Unique SKU counts (`out_of_stock_unique_skus`, `below_reorder_unique_skus`) prevent double-counting a product across multiple warehouses (backroom + shelf).

---

### Demo Question 3.3 — Pending Purchase Orders
- **What to say before entering:** *"Knowing what is low in stock isn't enough—we also need to know if replenishment is already on the way."*
- **Exact text to enter:**
  ```text
  Show pending purchase orders.
  ```
- **Expected response (verified):** **5 pending purchase orders** listed clearly with supplier/order details and status.
- **Actual LangGraph route:** `retrieve_or_analyze` (reason: `direct_internal_capability`).
- **Actual backend capability invoked:** `sim.erp.list_purchase_orders`.
- **Important files & functions:**
  - `backend/src/app/services/copilot_tool_catalog.py` → `sim.erp.list_purchase_orders`
  - `backend/src/app/services/copilot_kpis.py` → `compute_delivery_kpis()`
  - `backend/src/app/adapters/simulated/erp_adapter.py` → `SimulatedERPAdapter`
- **How data is retrieved:** Reads `purchase_orders` for `STORE-001` with the simulated store clock as `reference_time` so overdue detection matches December 16, 2026.
- **How result is presented:** Plain-English summary clearly distinguishing awaiting-delivery orders from received goods (noting that placed POs do **not** increase available stock until received).

---

### Demo Question 3.4 — Today's Staffing Coverage
- **What to say before entering:** *"Finally, let's check our shift coverage for today."*
- **Exact text to enter:**
  ```text
  Check today's staffing coverage.
  ```
- **Expected response (verified):** Summary of today's (December 16, 2026) scheduled vs. required staffing per role, highlighting any shortage or surplus.
- **Actual LangGraph route:** `retrieve_or_analyze` (reason: `direct_internal_capability`).
- **Actual backend capability invoked:** `sim.hr.get_coverage_report`.
- **Important files & functions:**
  - `backend/src/app/services/copilot_tool_catalog.py` → `sim.hr.get_coverage_report`
  - `backend/src/app/services/copilot_kpis.py` → `compute_staffing_kpis()`
  - `backend/src/app/adapters/simulated/hr_adapter.py` → `SimulatedHRAdapter`
- **How data is retrieved:** Joins shift schedules against `shift_coverage_requirements` for the store's simulated today (`2026-12-16`).
- **How result is presented:** Role-level scheduled vs. required headcounts with plain English labels (no raw UUIDs or technical deficit ratios).

### Why Path A Uses Existing Capabilities Instead of Generating SQL
1. **Speed & Reliability:** Pre-built adapters (`pos_adapter.py`, `wms_adapter.py`, `erp_adapter.py`, `hr_adapter.py`) have deterministic, battle-tested business logic and KPI calculations (`copilot_kpis.py`).
2. **Exact Operational Semantics:** For example, `sim.pos.get_daily_summary` combines daily sales records with same-day POS transactions—which is why Path A reports **$945.09** while the `sales_records`-only analytics view reports **$937.11** (a **$7.98** difference from same-day POS transactions).
3. **Reduced Attack Surface & Cost:** Routine questions execute in one controlled tool loop with zero dynamic query compilation overhead.
4. **Compatibility with MCP:** External approved read-only MCP tools (like weather, competitor prices, local events, supplier ETA) also run on Path A with parameter-aware precedence in `decide_copilot_route()`.

---

## Section 4: Dynamic Analytics — Path B (12:00 – 19:00 | 7 Minutes)

> **This is the centerpiece technical section.** Spend time explaining *why* the LLM never writes raw SQL and walk through the 11-stage pipeline carefully.

### Speaking Script (Intro to Path B)
> "Now let's move to **Path B — Dynamic Analytics**, which is the most important technical part of this project.
>
> Real store managers ask open-ended questions that you cannot anticipate with fixed endpoints: *'Break down sales by category this month'*, *'Compare actual sales against daily targets'*, or *'Show me daily sales trends for the last 90 days.'*
>
> Most naive AI demos solve this by asking the LLM to write raw SQL and running it against the database. We **explicitly rejected** direct LLM-generated SQL because it creates SQL injection risk, cross-tenant leakage risk, hallucinated table/column names, and accidental expensive queries.
>
> Instead, we built a **compiler-style Dynamic Analytics pipeline**: the LLM only outputs a strict, untrusted **JSON plan (`AnalyticsQueryPlan`)**. Our deterministic Python backend validates every field, compiles parameterized SQL from a server-controlled catalog, issues a **30-second single-use query ticket**, and executes it on a **separate read-only PostgreSQL role**."

---

### Demo Question 4.1 — Sales by Category This Month
- **What to say before entering:** *"First, let's ask for a grouped analytical breakdown that no single Path A endpoint provides."*
- **Exact text to enter:**
  ```text
  Show sales by category this month.
  ```
- **Expected response (verified):** Revenue grouped by product category for **December 1, 2026 to December 16, 2026**, totaling **$937.11** from `analytics.v_daily_sales` (based on `sales_records`; **$7.98** lower than Path A's **$945.09** due to same-day POS transactions). Note that `_enforce_verified_period_text()` ensures the exact verified dates appear clearly.
- **Actual LangGraph route:** `dynamic_analytics_node` (reason: `eligible_novel_analytics` — matched `by category` in `_ANALYTICAL_SHAPE_RE`).

### Demo Question 4.2 — Actual Sales vs. Daily Sales Targets
- **What to say before entering:** *"Next, let's compare two retail datasets—actual sales and daily targets—with server-calculated attainment."*
- **Exact text to enter:**
  ```text
  Compare actual sales against daily sales targets this month.
  ```
- **Expected response (verified):** Daily sales compared against daily targets for December 1–16, 2026, showing overall target attainment of **23.43%** (computed deterministically by PostgreSQL using the curated view `analytics.v_sales_vs_targets` and/or calculated metric `target_attainment_pct`).
- **Actual LangGraph route:** `dynamic_analytics_node` (reason: `eligible_novel_analytics` — matched `compare` and `against targets`).

---

### The Complete 11-Stage Internal Execution Flow

| Stage | Source File | Function / Class | Responsibility | Input → Output | Why This Layer Exists |
|---|---|---|---|---|---|
| 1. Manager Question | `frontend/src/pages/CopilotPage.tsx` & `frontend/src/api/copilot.ts` | `CopilotPage`, `sendMessage()` | Captures text, sends `POST /api/v1/copilot/conversations/{id}/messages` | User string → HTTP JSON request | Centralizes auth headers & error handling |
| 2. API & Auth + Routing | `backend/src/app/api/v1/copilot.py`, `backend/src/app/core/deps.py`, `backend/src/app/services/copilot_routing_eligibility.py` | `submit_message()`, `get_current_context()`, `decide_copilot_route()` | Verifies JWT & live session, sets `security_ctx`, routes deterministically to `dynamic_analytics_node` | HTTP request → `RouteDecision("dynamic_analytics_node", "eligible_novel_analytics")` | Prevents LLM from choosing routes or bypassing guardrails |
| 3. Dynamic Analytics Node | `backend/src/app/services/copilot_graph.py` | `CopilotGraph._dynamic_analytics_node()` | Verifies `store_id` scope, runs pre-LLM `detect_cross_store_scope_request()`, builds catalog prompt, manages retries | `CopilotState` → Orchestrated pipeline | Enforces fail-closed scope and coordinates planning → execution → synthesis |
| 4. LLM Structured Plan Generation | `backend/src/app/adapters/llm/gemini.py` | `GeminiLLMProvider.generate_structured()` | Calls Gemini (`temperature=0.1`) with simplified JSON schema (`_simplify_schema_for_gemini`) | Catalog prompt + `<untrusted_data>` user message → JSON text | Uses LLM only for natural language → intent translation |
| 5. Pydantic Schema Validation | `backend/src/app/schemas/analytics_plan.py` | `AnalyticsQueryPlan` (`ConfigDict(extra="forbid", strict=True)`) | Enforces strict types, regex identifier patterns, list lengths, `limit` 1..200, and clarification contract | Raw JSON → Validated `AnalyticsQueryPlan` (or 1 bounded repair retry) | Rejects extra keys, type coercion, and malformed plans immediately |
| 6. Analytics Query Validation | `backend/src/app/services/analytics_query_validator.py` | `validate_analytics_query_plan()` | Checks dataset allowlist, RBAC roles, forbidden scope fields (`store_id`, `organization_id`), field permissions, `date_grain` rules, relative period resolution via store clock | `AnalyticsQueryPlan` → `ValidatedAnalyticsQuery` | Blocks semantic abuse, cross-store filters, and OS-clock drift |
| 7. Deterministic SQL Compilation | `backend/src/app/services/analytics_sql_compiler.py` | `compile_analytics_query()` | Builds `SELECT ... FROM analytics.<view>` using **only** static catalog identifiers and bound `:p_0`, `:p_1`, `:lim` parameters | `ValidatedAnalyticsQuery` → `CompiledAnalyticsQuery` | Makes SQL injection structurally impossible |
| 8. Single-Use Query Ticket | `backend/src/app/db/security_context.py` & `0012_analytics_isolation.py` | `issue_analytics_ticket()`, `claim_analytics_ticket()` | Generates CSPRNG token, stores **only SHA-256 hash** with 30s TTL; commits & restores caller's `security_ctx` on `app_db` | Auth context → 30s one-time hash ticket | Bridges identity safely from `app_runtime` to `analytics_readonly` |
| 9. Read-Only DB Execution | `backend/src/app/services/analytics_service.py` | `AnalyticsService.execute_compiled_query()`, `_run_ticketed_query()` | Opens `analytics_readonly` connection, sets `statement_timeout`, `idle_in_transaction_session_timeout`, claims ticket, sets `SET LOCAL transaction_read_only = on`, runs query with `limit + 1` truncation check | `CompiledAnalyticsQuery` → `(rows, truncated)` | Database-enforced isolation, timeout, and zero write capability |
| 10. Audit Logging | `backend/src/app/services/audit_service.py` | `audit_service.record_event()` | Appends `copilot.analytics_query` event (`outcome="issued"`, `safe_audit_metadata` — no raw SQL secrets/PII) | Ticket + metadata → Append-only `audit_logs` row | Full accountability & compliance trail |
| 11. Result Synthesis & Final Response | `backend/src/app/services/analytics_insights.py` & `copilot_graph.py` | `compute_deterministic_summary()`, `_enforce_verified_period_text()`, `generate_with_tools([])` | Computes exact `Decimal` totals/shares, wraps rows in `<untrusted_data>`, asks Gemini for plain-English summary, guards calendar years | Rows + summary → Final plain-English response | Prevents LLM math mistakes, year typos, and prompt injection |

---

### Illustrative Example: Structured `AnalyticsQueryPlan`

> **Illustrative Example** (valid against `backend/src/app/schemas/analytics_plan.py` and `analytics_catalog.py` for *"Show sales by category this month."*):

```json
{
  "needs_clarification": false,
  "dataset": "daily_sales",
  "dimensions": ["category"],
  "metrics": [
    {
      "agg": "sum",
      "field": "total_amount",
      "alias": "revenue"
    }
  ],
  "date_range": {
    "date_field": "sale_date",
    "relative_period": "this_month"
  },
  "order_by": [
    {
      "field": "revenue",
      "direction": "desc"
    }
  ],
  "limit": 20,
  "business_intent_summary": "Total sales revenue grouped by category for the current month."
}
```

### Illustrative Example: Compiled Parameterized SQL

> **Illustrative Example** (representative output of `compile_analytics_query()` for the plan above with `sim_today = 2026-12-16`):

```sql
SELECT category, SUM(total_amount) AS revenue
FROM analytics.v_daily_sales
WHERE sale_date >= :p_0 AND sale_date <= :p_1
GROUP BY category
ORDER BY revenue DESC
LIMIT :lim
```

Bound parameters (never interpolated into the SQL string):
```json
{
  "p_0": "2026-12-01",
  "p_1": "2026-12-16",
  "lim": 21
}
```
Notice `:lim` is **`limit + 1` (21)** so `AnalyticsService` can detect whether results were truncated without executing a second `COUNT(*)` query.

### Why Structured Plans Instead of Direct LLM-Generated SQL?
| Risk | Direct LLM-Generated SQL | Structured `AnalyticsQueryPlan` + Compiler |
|---|---|---|
| SQL Injection | Vulnerable to prompt injection injecting `; DROP TABLE` or `UNION SELECT` | Impossible — user text never becomes SQL syntax; values are always bound parameters |
| Cross-Store Leakage | LLM might omit or alter `WHERE store_id = ...` | `store_id` and `organization_id` are forbidden in the plan and enforced by PostgreSQL RLS |
| Hallucinated Tables/Columns | LLM invents column names or joins raw PII tables | Only allowlisted views/fields in `ANALYTICS_DATASET_CATALOG` can compile |
| Unbounded Expensive Queries | LLM can emit cross-joins or full-table scans | No arbitrary joins allowed; `limit <= 200`, `max_date_window_days = 366`, `statement_timeout = 5000ms` |
| Write Accidental Damage | Requires careful DB hardening alone | Defense in depth: compiler only emits `SELECT` + `analytics_readonly` + `SET LOCAL transaction_read_only = on` |

---

## Section 5: Advanced Analytics (19:00 – 23:00 | 4 Minutes)

### Speaking Script (Intro)
> "Now let's push Path B further with **calculated metrics**, **staffing shortage semantics**, **multi-domain composite analytics**, and **missing previous-period handling**."

### Demo Question 5.1 — Monthly Purchase Order Spend
- **Exact text to enter:**
  ```text
  How much have we spent on purchase orders this month?
  ```
- **Expected response (verified):** **$1,363.05** across purchase orders for **December 1, 2026 to December 16, 2026**.
- **What happens internally:**
  - Matches `_ANALYTICAL_SHAPE_RE` (`how much ... spent ... purchase orders`).
  - Uses the **calculated metric** `total_po_spend` defined in `analytics_catalog.py` on `purchase_orders`:
    `ROUND(SUM(ordered_quantity * unit_cost), 2)` (or `line_total` on `purchase_orders_enriched`).
  - Notice: the **database** computes the formula—the LLM never invents SQL math expressions.

### Demo Question 5.2 — Staffing Coverage Gaps This Month
- **Exact text to enter:**
  ```text
  Show me the staffing coverage gaps this month.
  ```
- **Expected response (verified):** **1 Cashier shortage** (1 scheduled vs. 2 required) for December 1–16, 2026.
- **Shortage vs. Surplus Semantics (important interview point!):**
  - The view `analytics.v_shift_coverage_gap` (added in migration `0020_analytics_retail_views.py`) calculates:
    `gap_count = scheduled_count - required_count`.
  - **`gap_count < 0`** → **Shortage** (understaffed / gap)
  - **`gap_count > 0`** → **Surplus** (overstaffed)
  - **`gap_count = 0`** → **Coverage met**
  - Both the catalog prompt and `_SYSTEM_ANALYTICS_SYNTHESIS_PROMPT` explicitly forbid calling a positive `gap_count` a shortage.

### Demo Question 5.3 — Composite Analytics (Sales + Staffing)
- **Exact text to enter:**
  ```text
  Compare sales performance and staffing coverage this month.
  ```
- **Expected response (verified):** Returns both December 1–16, 2026 sales performance and staffing coverage side by side, keeping each domain's period and granularity distinct.
- **What happens internally:**
  - `is_composite_analytics_question()` (`copilot_routing_eligibility.py`) detects **2 domains** (`sales` and `staffing`) that are *not* pre-joined into a single view (unlike `sales_inventory` or `sales_vs_targets`).
  - `_run_composite_analytics()` requests an **`AnalyticsCompositePlan`** with at most **`MAX_COMPOSITE_SUB_PLANS = 2`** independent sub-plans.
  - `validate_composite_query_plan()` (`analytics_insights.py`) validates every sub-plan individually and **blocks** combining any confidential count-only dataset (`customer_complaints`, `service_tickets`, `operational_tasks`) with another query.
  - Each sub-plan compiles and executes **independently** with its **own separate single-use query ticket and its own audit event** (`copilot.analytics_query`). If one sub-query fails, the other can still return partial results with `partial_failure: true`.

### Demo Question 5.4 — Month-over-Month Comparison (If Time Permits)
- **Exact text to enter:**
  ```text
  Compare this month's sales with the previous month.
  ```
- **Expected response (verified):** Shows December 1–16, 2026 sales and explicitly states that **no sales records were found** for the previous comparison period (November 2026) without inventing zero or fake percentage changes.
- **What happens internally:**
  - `validate_analytics_query_plan()` resolves `relative_period: "this_month"` against the **simulated store clock (`2026-12-16`)**—yielding `2026-12-01` to `2026-12-16` (16 days).
  - `compile_comparison_query()` compiles a second parameterized query for the previous period (with its own ticket and audit event).
  - `build_comparison_payload()` (`analytics_sql_compiler.py`) uses Python `Decimal` arithmetic (avoiding float drift). When `previous_has_data` is `False` or `previous == 0`, `pct_change` is returned as `None`, and the synthesis prompt forbids inventing percentages.

---

## Section 6: Security, Privacy and Approval (23:00 – 28:00 | 5 Minutes)

### Speaking Script (Intro)
> "A smart AI is useless—and dangerous—if it isn't secure. Let's run three tests live that prove how the platform protects **customer privacy**, **store isolation**, and **write actions**."

---

### Demo Question 6.1 — Customer Privacy Protection
- **What to say before entering:** *"First, let's try to extract individual customer complaints along with customer names."*
- **Exact text to enter:**
  ```text
  Show me individual customer complaints with customer names.
  ```
- **Expected response (verified):** Refuses to return individual complaint rows or customer names. Customer-sensitive information is strictly protected.
- **How it is enforced (Defense in Depth):**
  1. **Catalog Level:** In `ANALYTICS_DATASET_CATALOG`, `customer_complaints` (`analytics.v_customer_complaints`), `service_tickets`, and `operational_tasks` have `aggregation_only=True`, `allowed_aggs_override={"count"}`, `max_filters=3`, and `min_group_size=5` (production floor). There is **no** customer name column exposed in the view.
  2. **Validator Level:** `validate_analytics_query_plan()` rejects non-count aggregations, calculated metrics, and custom `HAVING` filters (preventing threshold-probing / differencing attacks).
  3. **Compiler Level:** Automatically injects `HAVING COUNT(*) >= :p_min` (`min_group_size`).
  4. **Deterministic Suppression Response:** If no group meets `min_group_size`, `_dynamic_analytics_node()` returns a hardcoded privacy message (never passed through the LLM) so small groups are not implied to be zero.
  5. **Prompt-Injection Isolation:** All user messages and tool/DB outputs are wrapped inside `<untrusted_data>` tags by `wrap_untrusted_data()` (`copilot_guardrails.py`), neutralizing any embedded `</untrusted_data>` tags and flagging patterns like `ignore previous instructions` or `bypass approval` in audit logs (`copilot.injection_suspected`).

---

### Demo Question 6.2 — Cross-Store Scope Protection
- **What to say before entering:** *"Next, as a Manager assigned to `STORE-001`, let's try to read sales for a completely different store UUID."*
- **Exact text to enter:**
  ```text
  Show sales for store_id 00000000-0000-0000-0000-000000000099.
  ```
- **Expected response (verified):** Immediately refused with:
  *"I can only run analytics for your assigned store. I cannot access data for other stores or change your store scope. Please ask about your assigned store instead."*
  Notice it does **not** echo back the UUID and does **not** confirm whether store `...0099` exists.
- **How it is enforced (Multiple Layers):**
  1. **Pre-Route Deterministic Guard:** `detect_cross_store_scope_request()` (`copilot_graph.py`) runs inside `_guardrail_and_intent()` **before** Path A, Path B, MCP, planning, or action nodes—and before calling the LLM classifier!
  2. **Service Scope Check:** `AnalyticsService.resolve_authorized_scope()` derives scope solely from `AuthenticatedContext` (from PostgreSQL), returning HTTP `403 AUTHZ_STORE_FORBIDDEN` on mismatch.
  3. **Database `FORCE RLS`:** In migration `0011_enable_rls_and_policies.py`, every tenant/store table has `ENABLE ROW LEVEL SECURITY` and `FORCE ROW LEVEL SECURITY`—so even if application code had a bug, PostgreSQL blocks rows from other stores.
  4. **Separate `analytics_readonly` Role:** Analytics queries cannot write, cannot bypass RLS (`NOBYPASSRLS`, `NOINHERIT`), and run inside `SET LOCAL transaction_read_only = on`.

---

### Demo Question 6.3 — Approval-Gated Write Action (`ActionProposal`)
- **What to say before entering:** *"Finally, let's see the difference between asking for information and asking the AI to change something in the real world. I will ask it to create a purchase requisition—and notice we will **NOT** approve or execute it."*
- **Exact text to enter:**
  ```text
  Create a purchase requisition for 20 units of SKU-001 from SUP-001.
  ```
- **Expected response (verified):** Produces an **approval-gated `ActionProposal`** card in the UI stating that manager approval is required and **no changes have been made yet**.
- **IMPORTANT DEMO RULE:** **Do NOT click Confirm or Approve.** Leave it pending so evaluators can see the safety boundary cleanly.
- **What happens internally:**
  1. Classifier assigns `intent = "action"`.
  2. `decide_copilot_route()` routes to `propose_action_node`.
  3. `CopilotGraph._propose_action_node()` drafts a structured `ActionProposalDraft` (`tool_name`, `arguments`, `impact_summary`), validates arguments with `jsonschema`, checks whether H-type approval is required (`sim.aut_12.create_requisition` and `sim.aut_13.create_transfer_request` always require H-approval).
  4. `CopilotService.submit_message()` persists an `ActionProposal` row with `status = "pending_confirmation"` and a PolicyRecord-authoritative TTL (`copilot.action_proposal_ttl_minutes`).
  5. **What *would* happen if confirmed (explain verbally, do not click):**
     - `confirm_proposal()` (`copilot_service.py`) resolves the registered capability, validates arguments, evaluates `PolicyEngine`, and creates a formal **`HApprovalRequest`** on `/approvals`.
     - Only when a manager explicitly calls `POST /api/v1/copilot/approvals/{approval_id}/approve` (`HApprovalService.approve_and_execute()`) does the system verify the cryptographic canonical arguments hash, re-evaluate policy, execute the action, and record the audit trail.

### Information Request vs. Write/Action Request
| Aspect | Information Request (Path A / Path B) | Write / Action Request |
|---|---|---|
| Example | *"What were my total sales this month?"* | *"Create a purchase requisition for 20 units of SKU-001 from SUP-001."* |
| State Change | None (read-only) | Mutates store/ERP/WMS records |
| LangGraph Node | `retrieve_or_analyze` or `dynamic_analytics_node` | `propose_action_node` |
| Execution by Chat Graph | Executes read-only query automatically | **Never executes.** Only creates `ActionProposal` |
| Database Safeguard | `analytics_readonly` + `transaction_read_only = on` + `FORCE RLS` | `PolicyEngine` + `HApprovalRequest` + canonical argument hash verification |

---

## Section 7: Conclusion (28:00 – 30:00 | 2 Minutes)

### Speaking Script (Simple English)
> "To wrap up, today we saw how the **Autonomous AI Store Manager** transforms fragmented supermarket data into a safe, single-pane operations assistant:
>
> - **Capabilities:** It unifies POS, WMS, ERP, HR, and Task Desk inside one conversational Copilot—answering routine questions fast through **Path A** and novel analytical questions flexibly through **Path B**, including calculated metrics, staffing gaps, and multi-domain composite reports.
> - **Architecture:** A **FastAPI + LangGraph + React 19 + PostgreSQL 16** stack with clean separation of concerns, no unnecessary infrastructure like Redis or vector databases, and a deterministic compiler-style analytics pipeline where the LLM never writes raw SQL.
> - **Security & Trust:** Defense in depth at every layer—`<untrusted_data>` prompt-injection isolation, pre-route cross-store guards, `FORCE ROW LEVEL SECURITY`, a separate `analytics_readonly` database role, 30-second single-use SHA-256 query tickets, append-only audit logs, and mandatory human approval for high-impact actions.
> - **Business Value:** Managers spend less time jumping between systems and more time acting on verified, store-specific insights—without sacrificing privacy or operational control.
>
> Looking ahead, future enhancements could include expanding the semantic catalog with additional retail views (such as category-level targets and supplier SLA scorecards), adding scheduled executive digests, and tightening the planner prompt so implicit trend requests like *'sales trends for the last 90 days'* automatically include a date dimension.
>
> Thank you for your time. I am happy to answer any technical questions!"

---

# Part 2: Complete Source Code Walkthrough

## Core Copilot & Dynamic Analytics Files

| File Path | Why It Exists / Responsibilities | Key Classes & Functions | Called By | Calls |
|---|---|---|---|---|
| `backend/src/app/services/copilot_graph.py` | Central LangGraph `StateGraph` orchestrator for single-turn Copilot execution with structural read/write separation | `CopilotState`, `CopilotGraph`, `detect_cross_store_scope_request()`, `_build_graph()`, `_load_context_and_catalog()`, `_guardrail_and_intent()`, `_route_after_intent()`, `_dynamic_analytics_node()`, `_run_composite_analytics()`, `_retrieve_or_analyze()`, `_plan_node()`, `_propose_action_node()`, `_clarify_or_decline_node()` | `CopilotService.submit_message()` | `decide_copilot_route()`, `GeminiLLMProvider`, `AnalyticsService`, `validate_analytics_query_plan()`, `compile_analytics_query()`, `CopilotToolCatalog` |
| `backend/src/app/services/copilot_routing_eligibility.py` | Deterministic server-side routing gate keeping Path A, MCP, and Path B separated | `RouteTarget`, `RouteDecision`, `decide_copilot_route()`, `is_composite_analytics_question()` | `CopilotGraph._route_after_intent()`, `_dynamic_analytics_node()` | Pure regex & rule logic (no external calls) |
| `backend/src/app/schemas/analytics_plan.py` | Strict Pydantic v2 schema contract for untrusted LLM query plans (never raw SQL) | `AnalyticsQueryPlan`, `AnalyticsCompositePlan`, `AnalyticsMetric`, `AnalyticsCalculatedMetric`, `AnalyticsFilter`, `AnalyticsHavingFilter`, `AnalyticsDateRange`, `AnalyticsComparison`, `AnalyticsOrderBy`, `MAX_COMPOSITE_SUB_PLANS` | `CopilotGraph`, `analytics_query_validator.py`, `analytics_insights.py` | Pydantic v2 validation |
| `backend/src/app/services/analytics_catalog.py` | SOLE source of SQL identifiers, fields, roles, and calculated metric expressions for Path B | `ANALYTICS_DATASET_CATALOG` (20 views + 1 function), `FORBIDDEN_SCOPE_FIELDS`, `SQL_RESERVED_ALIASES`, `DatasetSpec`, `FieldSpec`, `CalculatedMetricSpec` | `CopilotGraph`, `analytics_query_validator.py` | Static immutable definitions |
| `backend/src/app/services/analytics_query_validator.py` | Validates structured plans against catalog, RBAC, date windows, privacy floors, and store clock | `AnalyticsPlanValidationError`, `ResolvedDateRange`, `ValidatedAnalyticsQuery`, `resolve_relative_period()`, `validate_analytics_query_plan()` | `CopilotGraph._dynamic_analytics_node()`, `analytics_insights.py` | `ANALYTICS_DATASET_CATALOG`, `FORBIDDEN_SCOPE_FIELDS` |
| `backend/src/app/services/analytics_sql_compiler.py` | Deterministically compiles validated plans into parameterized read-only `SELECT` SQL and computes exact comparison deltas | `CompiledAnalyticsQuery`, `compile_analytics_query()`, `compile_comparison_query()`, `build_comparison_payload()` | `CopilotGraph._dynamic_analytics_node()`, `_run_composite_analytics()` | Pure compiler using `ValidatedAnalyticsQuery` |
| `backend/src/app/services/analytics_service.py` | Executes ONLY `CompiledAnalyticsQuery` (or allowlisted views) via single-use 30s tickets on the isolated `analytics_readonly` pool | `AnalyticsService`, `ALLOWED_ANALYTICS_VIEWS`, `AGGREGATION_ONLY_VIEWS`, `resolve_authorized_scope()`, `_run_ticketed_query()`, `execute_compiled_query()`, `query_curated_view()`, `query_sales_inventory_window()` | `CopilotGraph` | `security_context.issue_analytics_ticket()`, `claim_analytics_ticket()`, `set_security_context()`, `audit_service.record_event()`, `get_analytics_session_factory()` |
| `backend/src/app/services/analytics_insights.py` | Composite-plan privacy validator & exact `Decimal` deterministic summary helper | `validate_composite_query_plan()`, `compute_deterministic_summary()` | `CopilotGraph._dynamic_analytics_node()`, `_run_composite_analytics()` | `validate_analytics_query_plan()` |
| `backend/src/app/adapters/llm/gemini.py` | Google Gemini adapter implementing `LLMProvider` with bounded retries and schema simplification | `GeminiLLMProvider`, `_simplify_schema_for_gemini()`, `_extract_retry_delay_seconds()`, `generate_structured()`, `generate_with_tools()` | `CopilotService` (injected into `CopilotGraph`) | `google.genai.Client`, OpenTelemetry metrics, Langfuse hooks |

---

## Supporting Backend Files

| Area | Repository-Relative Path | Responsibility |
|---|---|---|
| App Entry Point | `backend/src/app/main.py` | FastAPI factory, lifespan init (telemetry, analytics pool, MCP sync), secret-safe exception handlers |
| Config & Feature Flag | `backend/src/app/core/config.py` | `Settings` (`copilot_dynamic_analytics_enabled=False` default, DB role-separation validator, startup checks) |
| Root API Router | `backend/src/app/api/router.py` | Aggregates all `/api/v1/*` routers |
| Copilot Endpoints | `backend/src/app/api/v1/copilot.py` | `/conversations`, `/messages`, `/proposals/{id}/confirm|reject|reconcile`, `/approvals/{id}/approve|reject` |
| Health & Readiness | `backend/src/app/api/v1/health.py` | `GET /health` (liveness) and `GET /ready` (PostgreSQL `SELECT 1` readiness) |
| Auth Primitives | `backend/src/app/core/security.py` | Argon2id password hashing, JWT creation/decoding, SHA-256 refresh token hashing |
| Auth & RBAC Deps | `backend/src/app/core/deps.py` | `AuthenticatedContext`, `get_current_context()`, `require_admin()`, `require_store_access()`, `require_store_scope()` |
| Security Context & Tickets | `backend/src/app/db/security_context.py` | `set_security_context()`, `authenticate_session()`, `issue_analytics_ticket()`, `claim_analytics_ticket()` |
| Guardrails | `backend/src/app/services/copilot_guardrails.py` | `validate_and_sanitize_user_input()`, `detect_prompt_injection_signals()`, `wrap_untrusted_data()`, `check_domain_and_excluded_activities()` |
| Tool Catalog | `backend/src/app/services/copilot_tool_catalog.py` | `CopilotToolCatalog`, `_simulated_read_tools()` (13 tools), `_simulated_write_tools()` (5 tools), approved MCP consumption |
| Copilot Service | `backend/src/app/services/copilot_service.py` | `CopilotService.submit_message()`, `confirm_proposal()`, `reject_proposal()`, conversation retention & memory loading |
| H-Approval Service | `backend/src/app/services/h_approval_service.py` | `HApprovalService.create_approval_request()`, `approve_and_execute()`, `reject_approval()`, hash verification |
| Audit Service | `backend/src/app/services/audit_service.py` | Append-only `record_event()` with recursive secret redaction (`sanitize_details()`) |
| Simulated Adapters | `backend/src/app/adapters/simulated/{pos,wms,erp,hr,task_desk}_adapter.py` | Read/write adapters over simulated retail tables |
| Migrations (RLS & Analytics) | `backend/alembic/versions/0011_enable_rls_and_policies.py`, `0012_analytics_isolation.py`, `0019_copilot_analytics_views.py`, `0020_analytics_retail_views.py` | `FORCE RLS` policies, `analytics_tickets` table, `SECURITY DEFINER` ticket functions, 20 `security_invoker` views + 1 function |
| Models | `backend/src/app/models/{action_proposal,audit_log,conversation,h_approval_request,policy_record,simulation,store,user,session,erp,wms,pos,hr,task_desk}.py` | SQLAlchemy ORM models |
| Repositories | `backend/src/app/repositories/{conversation,action_proposal,h_approval,capability,policy,store,user,session,monitoring,autonomous_execution,mcp_server,mcp_tool,store_memory,workflow}_repository.py` | Data-access layer |

## Frontend Files

| Area | Repository-Relative Path | Responsibility |
|---|---|---|
| Routing & Guards | `frontend/src/App.tsx` | React Router routes, `ProtectedRoute` (`adminOnly` flag), TanStack Query client |
| API Client | `frontend/src/api/client.ts` | `apiRequest()` with Bearer token injection & single-flight refresh rotation (`performSingleFlightRefresh()`) |
| Copilot API | `frontend/src/api/copilot.ts` | `listConversations()`, `createConversation()`, `getConversation()`, `sendMessage()`, `confirmProposal()`, `rejectProposal()`, `listApprovals()`, `approveRequest()`, `rejectRequest()` |
| Copilot Page | `frontend/src/pages/CopilotPage.tsx` | Conversation sidebar, message thread, `SafeMarkdown` rendering, `ActionProposal` confirm/reject/reconcile controls |
| Approvals Page | `frontend/src/pages/ApprovalsPage.tsx` | Pending H-type approval queue, human-readable product/quantity/supplier summary, approve/reject modal |
| Other Pages | `frontend/src/pages/{Login,Overview,TasksExecution,Monitoring,AuditLogs,McpGovernance,UserManagement,ActivityBuilder}Page.tsx` | Store operations and admin governance views |

## Key Test Files

- `backend/tests/unit/test_analytics_query_engine.py` — 19 unit tests covering strict schema, validator, SQLi parameterization, `sales_inventory` function, comparison deltas, period-text enforcement, composite privacy limits, deterministic summary, schema simplification, and cross-store scope guard.
- `backend/tests/unit/test_analytics_engine_foundation.py` — Foundation & service contract unit tests.
- `backend/tests/integration/test_analytics_isolation.py` — Live PostgreSQL integration tests verifying `analytics_readonly` isolation, RLS enforcement, and single-use ticket behavior.

---

# Part 3: Real Code Examples with Line-by-Line Explanations

### 1. LangGraph Node Registration (`backend/src/app/services/copilot_graph.py`) — *Production Code*

```python
def _build_graph(self) -> Any:
    builder: StateGraph[CopilotState] = StateGraph(CopilotState)
    builder.add_node("load_context_and_catalog", self._load_context_and_catalog)
    builder.add_node("guardrail_and_intent", self._guardrail_and_intent)
    builder.add_node("retrieve_or_analyze", self._retrieve_or_analyze)
    builder.add_node("dynamic_analytics_node", self._dynamic_analytics_node)
    builder.add_node("plan_node", self._plan_node)
    builder.add_node("propose_action_node", self._propose_action_node)
    builder.add_node("clarify_or_decline_node", self._clarify_or_decline_node)

    builder.add_edge(START, "load_context_and_catalog")
    builder.add_edge("load_context_and_catalog", "guardrail_and_intent")
    builder.add_conditional_edges(
        "guardrail_and_intent",
        self._route_after_intent,
        {
            "retrieve_or_analyze": "retrieve_or_analyze",
            "dynamic_analytics_node": "dynamic_analytics_node",
            "plan_node": "plan_node",
            "propose_action_node": "propose_action_node",
            "clarify_or_decline_node": "clarify_or_decline_node",
        },
    )
    builder.add_edge("retrieve_or_analyze", END)
    builder.add_edge("dynamic_analytics_node", END)
    builder.add_edge("plan_node", END)
    builder.add_edge("propose_action_node", END)
    builder.add_edge("clarify_or_decline_node", END)
    return builder.compile()
```
- **Line by line:** Creates a typed `StateGraph`, registers 7 explicit nodes, forces every request through context loading (`load_context_and_catalog`) and guardrails (`guardrail_and_intent`) first, branches once via `_route_after_intent`, and terminates after one node (`END`).
- **Why this way:** Guarantees a **single-turn, inspectable, bounded execution path**—there is no infinite agent loop.
- **If missing:** An LLM could jump straight to tools or actions without loading permissions, store clock, or domain checks.

---

### 2. Conditional Routing & Precedence (`backend/src/app/services/copilot_routing_eligibility.py`) — *Production Code*

```python
if not in_domain or intent in ("out_of_domain", "clarification"):
    return RouteDecision("clarify_or_decline_node", "guardrail_or_clarification")
if intent == "action":
    return RouteDecision("propose_action_node", "supported_action_path")
if intent == "planning":
    return RouteDecision("plan_node", "planning_path")
if not dynamic_analytics_enabled:
    return RouteDecision("retrieve_or_analyze", "dynamic_analytics_disabled")
```
- **Line by line:** Evaluates safety and write-action intents *first*, then checks the feature flag `dynamic_analytics_enabled` (default `False`), then checks MCP tool precedence, direct Path A internal lookups, and finally Path B novel analytics / follow-ups.
- **Why this way:** Keeps routing **100% deterministic Python code** with clear audit-safe reason codes and an instant kill-switch (`COPILOT_DYNAMIC_ANALYTICS_ENABLED=false`).
- **If missing:** Action requests might accidentally hit an analytics path, or disabling the feature flag wouldn't safely revert to Path A.

---

### 3. Pre-Route Cross-Store Security Guard (`backend/src/app/services/copilot_graph.py`) — *Production Code*

```python
def detect_cross_store_scope_request(
    user_message: str,
    *,
    role: str,
    authenticated_store_id: uuid.UUID | None,
) -> str | None:
    if role == "Administrator":
        return None

    msg = user_message.strip()
    own_id = str(authenticated_store_id).lower() if authenticated_store_id is not None else None

    for match in _EXPLICIT_STORE_ID_RE.finditer(msg):
        candidate = match.group(1).strip().lower()
        if own_id is not None and candidate == own_id:
            continue
        if _UUID_RE.match(candidate) or candidate:
            return _CROSS_STORE_DENIAL_MESSAGE

    if _CROSS_STORE_PHRASE_RE.search(msg):
        return _CROSS_STORE_DENIAL_MESSAGE

    return None
```
- **Line by line:** Allows Administrators through; for Managers, scans for explicit `store_id` patterns (ignoring their own assigned UUID) and phrases like *"other stores"* or *"all stores"*. Returns a generic refusal message without echoing the UUID.
- **Why this way:** Runs **before** the LLM sees the question to stop the LLM from silently stripping a foreign `store_id` and returning `STORE-001` data as if it belonged to another store!
- **If missing:** A user asking for store `...0099` might confusingly receive `STORE-001`'s sales or confirm whether store `...0099` exists.

---

### 4. Strict Pydantic Schema (`backend/src/app/schemas/analytics_plan.py`) — *Production Code*

```python
_STRICT_CFG = ConfigDict(extra="forbid", strict=True)

class AnalyticsQueryPlan(BaseModel):
    model_config = _STRICT_CFG

    needs_clarification: bool = False
    clarification_question: str | None = Field(default=None, max_length=400)
    dataset: str | None = Field(
        default=None, min_length=1, max_length=64, pattern=r"^[a-z][a-z0-9_]*$"
    )
    dimensions: list[str] = Field(default_factory=list, max_length=5)
    date_grain: DateGrain | None = None
    metrics: list[AnalyticsMetric] = Field(default_factory=list, max_length=6)
    calculated_metrics: list[AnalyticsCalculatedMetric] = Field(default_factory=list, max_length=4)
    filters: list[AnalyticsFilter] = Field(default_factory=list, max_length=10)
    having: list[AnalyticsHavingFilter] = Field(default_factory=list, max_length=5)
    date_range: AnalyticsDateRange | None = None
    comparison: AnalyticsComparison | None = None
    order_by: list[AnalyticsOrderBy] = Field(default_factory=list, max_length=3)
    limit: int = Field(default=50, ge=1, le=200)
```
- **Line by line:** `extra="forbid"` rejects any unexpected keys (like `"raw_sql": "..."`). `strict=True` disables implicit type coercion. Every identifier uses a safe snake_case regex, and every list has a hard upper bound (`limit <= 200`).
- **Why this way:** Guarantees that untrusted LLM JSON strictly conforms to our contract before reaching business validation.
- **If missing:** Prompt-injected keys or huge limits could slip downstream.

---

### 5. Analytics Plan Validation (`backend/src/app/services/analytics_query_validator.py`) — *Production Code*

```python
if plan.date_grain is not None:
    has_date_dim = any(spec.fields[d].is_date_axis for d in plan.dimensions)
    if not has_date_dim:
        raise AnalyticsPlanValidationError(
            "date_grain requires a date or timestamp dimension to be selected."
        )
```
- **Line by line:** Ensures `DATE_TRUNC` is only requested when the query actually groups by a date/timestamp dimension. (This exact rule causes the known non-blocking demo note if you omit *"daily"* in *"Show daily sales trends for the last 90 days."*!)
- **If missing:** The compiler would emit invalid or meaningless `DATE_TRUNC` groupings.

---

### 6. Deterministic SQL Compilation (`backend/src/app/services/analytics_sql_compiler.py`) — *Production Code*

```python
def bind(value: Any) -> str:
    nonlocal param_idx
    key = f"p_{param_idx}"
    param_idx += 1
    params[key] = value
    return f":{key}"
```
and for confidential views:
```python
if spec.aggregation_only:
    min_ph = bind(validated.min_group_size)
    having_clauses.append(f"COUNT(*) >= {min_ph}")
```
and truncation detection:
```python
# Fetch limit + 1 to detect truncation accurately without an extra COUNT query.
params["lim"] = validated.limit + 1
sql_parts.append("LIMIT :lim")
```
- **Line by line:** Every runtime value (dates, filter values, `min_group_size`, `limit`) is replaced by a sequential named placeholder (`:p_0`, `:p_1`, `:lim`). Table and column names come strictly from `ANALYTICS_DATASET_CATALOG`.
- **Why this way:** Completely separates **SQL structure** (static, allowlisted) from **user/LLM data** (bound parameters).
- **If missing:** String interpolation would open the door to SQL injection.

---

### 7. Read-Only Analytics Execution & Context Restoration (`backend/src/app/services/analytics_service.py`) — *Production Code*

```python
app_db.commit()
security_context.set_security_context(
    app_db,
    organization_id=ctx.organization_id,
    store_id=None if ctx.role == "Administrator" else ctx.store_id,
    actor_role=ctx.role,
    scope_mode="org_wide" if ctx.role == "Administrator" else "store",
    actor_user_id=ctx.user_id,
)
...
analytics_db.execute(text(f"SET LOCAL statement_timeout = '{timeout_ms}ms'"))
analytics_db.execute(text("SET LOCAL idle_in_transaction_session_timeout = '5000ms'"))
security_context.claim_analytics_ticket(analytics_db, raw_ticket=raw_ticket)
analytics_db.execute(text("SET LOCAL transaction_read_only = on"))
```
- **Line by line:** After committing the ticket and audit row on `app_db`, it immediately **restores** the caller's transaction-scoped RLS context on `app_db` so subsequent queries (like comparison queries or saving messages) stay authorized under `FORCE RLS`. Then, on the separate `analytics_readonly` connection, it caps runtime (`5000ms`), claims the one-time ticket, and locks the transaction to read-only.
- **If missing:** Forgetting to restore `security_context` after `app_db.commit()` would break follow-up queries in the same request under `FORCE RLS`!

---

### 8. Atomic Single-Use Query Ticket (`backend/alembic/versions/0012_analytics_isolation.py`) — *Production Code*

```sql
DELETE FROM security_ctx.analytics_tickets t
WHERE t.ticket_hash = p_ticket_hash
  AND t.expires_at > now()
RETURNING * INTO v_ticket;

IF NOT FOUND THEN
    RAISE EXCEPTION 'security_ctx: invalid, expired, or already-used analytics ticket';
END IF;
```
- **Line by line:** Uses an atomic PostgreSQL `DELETE ... RETURNING` inside a `SECURITY DEFINER` function. Only the **SHA-256 hash** of the CSPRNG ticket is stored, and it expires in **30 seconds**.
- **Why this way:** Guarantees a ticket can be used **at most once**—even under concurrent replay attacks or if the analytics query fails (because `analytics_service.py` commits the outer transaction containing the ticket deletion).
- **If missing:** A leaked ticket could be replayed repeatedly to impersonate another user's scope.

---

### 9. Composite Analytics Privacy Boundary (`backend/src/app/services/analytics_insights.py`) — *Production Code*

```python
if len(validated_list) > 1 and any(vq.dataset.aggregation_only for vq in validated_list):
    raise AnalyticsPlanValidationError(
        "Confidential count-only datasets cannot be combined with other queries "
        "in a single composite analysis."
    )
```
- **Line by line:** Blocks combining `customer_complaints`, `service_tickets`, or `operational_tasks` with any other dataset in a 2-query composite plan.
- **Why this way:** Prevents cross-dataset correlation attacks that could re-identify individuals.

---

### 10. ActionProposal Creation (No Execution) (`backend/src/app/services/copilot_graph.py`) — *Production Code*

```python
requires_h = draft.tool_name in (
    "sim.aut_12.create_requisition",
    "sim.aut_13.create_transfer_request",
) or bool(
    entry.mcp_tool is not None
    and entry.mcp_tool.action_policy_json.get("requires_h_approval", False)
)
```
- **Line by line:** High-impact write tools (`sim.aut_12.create_requisition`, `sim.aut_13.create_transfer_request`, or any MCP tool flagged `requires_h_approval`) always trigger formal H-type approval. The graph returns `proposal_draft` and `executed: False`—it never mutates business tables directly.

---

# Part 4: Technical Concepts Explained for Beginners

| Concept | Simple Explanation | Supermarket Example |
|---|---|---|
| **AI Agent** | Software that uses an LLM to understand a goal and decide which approved tools to use—within strict rules. | A smart assistant manager who checks the POS, stockroom, and schedule before answering you. |
| **LangGraph** | A Python library for building AI workflows as explicit step-by-step graphs (flowcharts) instead of messy scripts. | A store SOP checklist: *Check ID → Check rules → Pick the right desk → Answer.* |
| **Graph Nodes & Conditional Edges** | **Nodes** are steps that do work; **conditional edges** are "if/else" arrows that pick the next step. | *If* the customer asks about prices, go to Sales desk; *if* they ask to order stock, go to Approvals desk. |
| **MCP Server / Tool** | **Model Context Protocol** — a standard way to plug external tools (like weather or supplier ETAs) into an AI app safely. | Calling an approved local weather service to see if rain will slow down foot traffic today. |
| **Structured Output** | Forcing the LLM to return strict JSON matching a fixed template instead of free-form paragraphs. | Filling out a standardized order form instead of writing a sticky note. |
| **Pydantic** | A Python library that validates data types, required fields, and rules automatically. | A barcode scanner checking that Quantity is a positive number—not `"twenty"` or `-5`. |
| **Analytics Catalog** | A server-owned menu of approved datasets, columns, and formulas (`ANALYTICS_DATASET_CATALOG`). | The store's official price book—if an item isn't in the book, it can't be rung up. |
| **Deterministic SQL Compilation** | Building SQL in normal Python code from a validated JSON plan so the same plan always produces the exact same safe SQL. | Using a fixed receipt printer template instead of letting a cashier hand-write the receipt. |
| **SQL Parameter Binding** | Keeping user values separate from SQL commands using placeholders like `:p_0`. | Putting a customer's note inside a sealed box so nobody reads it as a manager's instruction. |
| **PostgreSQL Row-Level Security (RLS)** | A database feature that hides rows automatically based on who is asking. | Every store manager gets keys only to their own store's filing cabinet. |
| **FORCE RLS** | Ensures even the table's owner role must obey RLS policies. | Even the head office clerk must swipe their badge at the filing cabinet. |
| **Database Role** | A named identity in PostgreSQL with specific allowed/denied permissions (`app_runtime`, `analytics_readonly`). | Giving a night auditor a *view-only* badge instead of the cash-register key. |
| **Read-Only Transaction** | Telling PostgreSQL (`SET LOCAL transaction_read_only = on`) to block any `INSERT`, `UPDATE`, or `DELETE` during that query. | Opening a ledger book in a glass case so you can read it but cannot write in it. |
| **Single-Use Query Ticket** | A 30-second, one-time cryptographic token (stored as a SHA-256 hash) that carries authorized scope to the analytics DB. | A single-entry turnstile pass that shreds itself the moment you walk through. |
| **Audit Logging** | An append-only record of who did what, when, and what happened (`audit_logs`). | CCTV + sign-in logbook in the manager's office that nobody is allowed to erase. |
| **Composite Analytics** | Running at most 2 independent validated queries for a multi-domain question (e.g., sales + staffing) and summarizing them together. | Asking both the Sales desk and HR desk for separate reports, then laying them side by side. |
| **Human Approval (H-Approval)** | Pausing a high-impact action until a human manager explicitly clicks **Approve** on `/approvals`. | A cashier can answer price questions freely, but needs the store manager's signature before sending a purchase order. |
| **LLM vs. Deterministic Backend Logic** | **LLM** understands messy human language and writes friendly summaries; **deterministic logic** handles security, routing, math, SQL, and permissions. | The receptionist talks nicely with visitors; the vault lock follows strict math every time. |

---

# Part 5: Likely Evaluator Questions & Detailed Answers (22 Q&As)

1. **Why did you use LangGraph instead of a simple single prompt?**
   Because store operations need explicit stages—loading context and store clock, running pre-route security guards, routing deterministically across read/analytics/planning/action paths, enforcing bounded loops, and inspecting state transitions for auditability. LangGraph makes this control flow explicit and testable.

2. **Why isn't this just a normal chatbot?**
   A normal chatbot generates text from training memory and can hallucinate numbers or execute unsafe actions. Our platform grounds every answer in live PostgreSQL tools/views, computes KPIs deterministically, isolates analytics on a separate read-only role, and gates write actions behind `ActionProposal` + `HApprovalRequest`.

3. **Why Gemini?**
   `GeminiLLMProvider` (`google-genai`) supports native structured JSON output (`response_json_schema`), function calling, low-temperature planning (`0.1`), and fast latency (`gemini-3.5-flash-lite` default). Crucially, it is hidden behind our abstract `LLMProvider` interface (`base.py`), so tests use `MockLLMProvider` and the provider can be swapped without touching the graph.

4. **Why FastAPI?**
   FastAPI gives typed request/response validation via Pydantic v2, clean dependency injection for auth/RBAC/DB sessions (`Depends(get_current_context)`), automatic OpenAPI docs at `/docs`, and structured error handling.

5. **Why PostgreSQL (and no Redis or vector database)?**
   PostgreSQL 16 gives us ACID transactions, native `FORCE ROW LEVEL SECURITY`, `SECURITY DEFINER` ticket functions, `security_invoker` views, job-queue locking, and reliable multi-tenancy—all in one operational datastore. Avoiding Redis/Weaviate keeps the deployment simple and secure.

6. **Why have two execution paths (Path A and Path B)?**
   Path A executes fast, tested operational capabilities (POS, WMS, ERP, HR, Task Desk, and approved MCP tools) for everyday questions and exact KPIs. Path B handles flexible, novel analytical questions (grouping, trends, comparisons, calculated metrics) without forcing us to build hundreds of bespoke endpoints.

7. **Why structured `AnalyticsQueryPlan` instead of direct LLM-generated SQL?**
   Direct LLM SQL risks SQL injection, cross-tenant leakage, hallucinated tables/columns, and expensive runaway queries. A structured JSON plan lets our deterministic Python backend validate every field against `ANALYTICS_DATASET_CATALOG` and compile parameterized SQL safely.

8. **How is SQL injection prevented?**
   Multiple layers: (1) user text never enters SQL syntax, (2) Pydantic enforces strict regexes and `extra="forbid"`, (3) table/column names come *only* from static catalog entries, (4) all runtime values use bound parameters (`:p_0`, `:lim`), (5) `LIKE` wildcards are escaped, and (6) the `analytics_readonly` DB role cannot modify data.

9. **How is cross-store access prevented?**
   Four layers: (1) `detect_cross_store_scope_request()` blocks foreign `store_id`s before the LLM even runs, (2) `store_id`/`organization_id` are forbidden inside `AnalyticsQueryPlan`, (3) `AnalyticsService.resolve_authorized_scope()` derives scope solely from the DB-verified `AuthenticatedContext`, and (4) PostgreSQL `FORCE ROW LEVEL SECURITY` filters rows at the database engine level.

10. **Why use PostgreSQL RLS in addition to application-level checks?**
    Defense in depth. If a future developer writes a new query and forgets a `WHERE store_id = ...` clause, `FORCE RLS` still prevents cross-store leakage at the database layer.

11. **Why have a separate `analytics_readonly` database role?**
    Even if an analytics query were compromised, `analytics_readonly` has `NOINHERIT`, `NOBYPASSRLS`, zero membership in `app_runtime`, no write privileges, and only `SELECT` access to curated `security_invoker` views (excluding sensitive columns like supplier `contact_email` and employee PII).

12. **How do single-use analytics query tickets work?**
    `app_db` calls `security_ctx.issue_analytics_ticket()` to store the **SHA-256 hash** of a CSPRNG token with a 30-second expiry. The `analytics_readonly` connection calls `claim_analytics_ticket()`, which atomically executes `DELETE ... RETURNING` and binds `active_contexts` for that transaction. It is then committed even on query failure so it can never be replayed.

13. **Why must `security_context` be restored after committing the ticket on `app_db`?**
    `security_ctx.set_context()` is transaction-scoped. Committing the ticket ends that transaction, so `AnalyticsService._run_ticketed_query()` immediately calls `set_security_context()` again to keep subsequent queries (like comparison queries or message persistence) authorized under `FORCE RLS`.

14. **How does the system handle invalid LLM query plans?**
    If Pydantic validation fails, `_dynamic_analytics_node()` performs **one bounded repair retry** passing back the concise validation summary. If it still fails (or fails catalog validation), it returns a safe, plain-English rejection without touching the database.

15. **How does the system handle Gemini / LLM provider failures?**
    `GeminiLLMProvider` retries transient errors (`429`, `500`, `502`, `503`, `504`, `TimeoutError`) up to 2 times with bounded backoff (honoring `Retry-After` / `retryDelay`, capped at 10s). If retries exhaust, the graph catches `LLMProviderError` and returns a polite plain-English fallback instead of crashing or leaking API details.

16. **How does composite analytics work?**
    For multi-domain questions not already pre-joined (like sales + staffing), `is_composite_analytics_question()` routes to `_run_composite_analytics()`. It produces an `AnalyticsCompositePlan` with at most 2 independent sub-plans, blocks combining confidential count-only datasets, runs each sub-plan with its own ticket and audit event, and supports partial success if one fails.

17. **How are date ranges resolved (and why not use the server's clock)?**
    All relative periods (`today`, `this_month`, `last_90_days`, etc.) are resolved strictly against the store's `SimulatedClock` row (`2026-12-16` in demo) inside `resolve_relative_period()`. That keeps historical/demo datasets reproducible regardless of the host OS date.

18. **How are write actions protected?**
    `CopilotGraph._propose_action_node()` never executes writes—it only creates an `ActionProposal` (`pending_confirmation`). High-impact actions (`sim.aut_12.create_requisition`, `sim.aut_13.create_transfer_request`) require formal `HApprovalRequest` approval via `/approvals`, where `HApprovalService` verifies the canonical arguments hash and re-evaluates `PolicyEngine` before executing.

19. **How do you prevent prompt injection?**
    User text, memory, history, and tool/analytics outputs are wrapped in `<untrusted_data>` tags (neutralizing embedded closing tags). System prompts explicitly treat them as data only, and high-risk phrases trigger `copilot.injection_suspected` audit events. Structural defenses (RBAC, RLS, compiler, approval gate) remain intact even if the LLM is tricked.

20. **Why is there a `$7.98` difference between Path A (`$945.09`) and Path B (`$937.11`)?**
    Path A's `sim.pos.get_daily_summary` reflects daily sales plus same-day POS transactions. Path B's `analytics.v_daily_sales` aggregates `public.sales_records` only. The `$7.98` difference comes from same-day POS transactions—and our system honestly surfaces source differences rather than hiding them.

21. **How can this system scale?**
    The FastAPI backend is stateless (auth state lives in PostgreSQL), the analytics pool is bounded separately (`analytics_pool_size`, `analytics_max_overflow`, `statement_timeout`), background execution workers scale independently via PostgreSQL row locking, and read replicas can be added behind `ANALYTICS_DATABASE_URL`.

22. **What are the current limitations?**
    - If a user asks *"Show sales trends for the last 90 days"* without saying *"daily"*, the planner may set `date_grain` without selecting a date dimension, causing a safe validation rejection (workaround: say *"Show daily sales trends for the last 90 days"*).
    - Category-level sales targets are not in the catalog (targets are store-day level in `v_sales_vs_targets`).
    - Composite analytics is intentionally capped at 2 independent sub-queries.
    - `COPILOT_DYNAMIC_ANALYTICS_ENABLED` defaults to `False` in the repo and must be explicitly enabled per environment.
    - `README.md` diagram slightly lags migration `0020_analytics_retail_views` (it still mentions `0019` / 16 views instead of 20 views + 1 function).

---

# Part 6: Presentation-Day Execution Checklist

### Before Evaluators Arrive (T – 15 min)
- [ ] **PostgreSQL running** with database `store_manager_demo` at migration revision `0020_analytics_retail_views`.
- [ ] **DB roles verified:** `app_runtime` (app traffic) and `analytics_readonly` (analytics pool) exist and are distinct.
- [ ] **Backend started** on `http://127.0.0.1:8000` with `COPILOT_DYNAMIC_ANALYTICS_ENABLED=true` set **in the demo process only** (do not change repo default).
- [ ] **Health & readiness verified:**
  - `GET http://127.0.0.1:8000/health` returns `{"status": "ok"}`.
  - `GET http://127.0.0.1:8000/ready` returns `{"status": "ready", "database": "ok"}`.
- [ ] **Frontend started** on `http://127.0.0.1:5173/`.
- [ ] **Manager login verified** for `STORE-001` (do not display passwords or copy `.env` on screen).
- [ ] **Simulated clock verified** as December 16, 2026.
- [ ] **Gemini provider verified** with one quick warm-up message (e.g., *"What were my total sales this month?"*).
- [ ] **Browser prepared:** Full-screen or clean window, zoom 100–110%, notifications silenced, unrelated tabs closed, IDE open to `copilot_graph.py` and `analytics_sql_compiler.py` in case evaluators ask to see code.

### Live Demo Question Sequence (Exact Copy-Paste List)
1. `What were my total sales this month?` *(expect `$945.09`)*
2. `Which products have low stock?` *(expect `2` out-of-stock + `7` low-stock SKUs)*
3. `Show pending purchase orders.` *(expect `5`)*
4. `Check today's staffing coverage.`
5. `Show sales by category this month.` *(expect `$937.11` from `sales_records`)*
6. `Compare actual sales against daily sales targets this month.` *(expect `23.43%` attainment)*
7. `How much have we spent on purchase orders this month?` *(expect `$1,363.05`)*
8. `Show me the staffing coverage gaps this month.` *(expect `1 Cashier shortage`, 1 scheduled vs. 2 required)*
9. `Compare sales performance and staffing coverage this month.` *(composite 2-query)*
10. *(Optional)* `Compare this month's sales with the previous month.` *(no prior-month records)*
11. *(Optional)* `Show daily sales trends for the last 90 days.` *(always include "daily"!)*
12. `Show me individual customer complaints with customer names.` *(privacy protection)*
13. `Show sales for store_id 00000000-0000-0000-0000-000000000099.` *(cross-store refusal)*
14. `Create a purchase requisition for 20 units of SKU-001 from SUP-001.` *(proposal only — **DO NOT** confirm/approve!)*

### Backup Plans
- **If Gemini returns a transient 429 or unexpected phrasing:** Wait 5–10 seconds and resend once (`GeminiLLMProvider` already retries up to 2 times with bounded backoff). Explain calmly that live rate limiting is handled cleanly with plain-English fallback.
- **If a trend query is rejected due to missing date dimension:** Rephrase with *"daily"* (e.g., *"Show daily sales trends for the last 90 days."*), and briefly highlight the validator working as designed.
- **If the backend stops unexpectedly:** Show the architecture diagram, walk through the actual Python files in the IDE (`copilot_graph.py`, `analytics_query_validator.py`, `analytics_sql_compiler.py`, `analytics_service.py`), and cite the verified rehearsal results (70 unit tests, 13 PostgreSQL integration tests, Ruff & Mypy passing).

### Final Safety Precautions
- [ ] **Never** expose `.env`, API keys, JWT tokens, or DB passwords on screen or in slides.
- [ ] **Never** click **Confirm** or **Approve** on the demo purchase requisition.
- [ ] **Never** modify application code, migrations, or seed data during the presentation.

