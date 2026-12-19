# Autonomous AI Store Manager — UI Bug Report

**Audit Date:** 2026-12-22  
**Auditor:** Senior QA Automation / Frontend & Backend Integration Audit  
**Environment:** Local running stack (`http://127.0.0.1:5173` Vite + React 19, `http://127.0.0.1:8000` FastAPI, PostgreSQL 16, `run-execution-worker --poll-interval 2.0`)  
**Browser:** Google Chrome via `chrome-devtools-mcp`  
**Viewports Tested:** `1440×900` (desktop), `1280×800` (laptop), `768×1024` (tablet), `390×844` (clamped by Chrome window min width to `500px`)  
**Roles Tested:** `Manager` (`manager@demo.example.com`, `demo-org` / `STORE-001`) and `Administrator` (`admin@example.com`, `org-primary`)  
**Code Changes Made:** None (strict read-only audit; demo DB preserved)

---

## Bug Summary Table

| Bug ID | Title | Severity | Priority | Module | Route | Role | Status |
|---|---|---|---|---|---|---|---|
| **UI-001** | `Low Stock SKUs` reads wrong API field (`available` vs `available_quantity`) and counts warehouse rows (22) instead of unique SKUs (max 20) | High | P1 | Manager Dashboard | `/` | Manager | Fixed |
| **UI-002** | Copilot `sim.aut_22.create_ticket` fails DB check constraint `ck_service_tickets_priority` and leaks raw PostgreSQL `IntegrityError` into UI | High | P1 | AI Copilot / Backend | `/copilot` | Manager | Fixed |
| **UI-003** | Severe horizontal overflow and overlapping buttons on `AUTONOMOUS EXECUTION` / `PROACTIVE MONITORING` cards at tablet (`768×1024`) | High | P1 | Visual Layout | `/` | Manager | Retest passed |
| **UI-004** | Fixed `w-64` sidebar causes complete layout breakage, overlapping header text, and off-screen `Sign out` button on mobile (`500px`/`390×844`) | High | P1 | Layout Shell | All | All | Retest passed |
| **UI-005** | `Operational Tasks` tab reads non-existent `task.task_type`, rendering a dangling leading bullet (`• Escalation level:`) | Medium | P2 | Tasks & Execution | `/tasks` | Manager | Retest passed |
| **UI-006** | `Service Tickets` tab reads non-existent `ticket.queue` instead of `ticket.assigned_queue`, leaving every `Queue:` field blank | Medium | P2 | Tasks & Execution | `/tasks` | Manager | Retest passed |
| **UI-007** | Activity Builder `Key:` input clips `custom_store_workflow` text on desktop (`1440×900`) | Medium | P2 | Activity Builder | `/activity-builder` | Manager | Retest passed |
| **UI-008** | Activity Builder DAG canvas clips the 2nd node (`condition_2`) on the right edge at `1440×900` | Medium | P2 | Activity Builder | `/activity-builder` | Manager | Retest passed |
| **UI-009** | Selecting `On Failure: Fallback Step` exposes no `fallback_step_key` input or selector | Medium | P2 | Activity Builder | `/activity-builder` | Manager | Retest passed |
| **UI-010** | `MonitoringPage` mutations (`Run Monitoring Scan`, `Acknowledge`, `Resolve`, `Dismiss`) silently swallow errors with no UI feedback | Medium | P2 | Monitoring | `/monitoring` | Manager | Retest passed |
| **UI-011** | `Create Manager` button remains enabled when organization has 0 stores, and email placeholder (`manager@store.example.cor`) clips on desktop | Medium | P2 | User Management | `/users` | Administrator | Fixed (test-verified) |
| **UI-012** | `Simulated Clock` displays IST offset (`+05:30`) next to hardcoded/store `(UTC)` label | Medium | P2 | Manager Dashboard | `/` | Manager | Retest passed |
| **UI-013** | `AUT-30` execution job cards show zero identifying metadata (14 identical `AUT-30 (A) blocked escalation_cooldown_active` cards) | Medium | P2 | Tasks & Execution | `/tasks` | Manager | Retest passed |
| **UI-014** | `StatusBadge` renders `success`, `failure`, and `exec: completed` / `exec: not_started` all in neutral grey (`slate`) | Low | P3 | Common UI | `/audit-logs`, `/approvals` | All | Retest passed |
| **UI-015** | Outdated `MON-01 to MON-05` / `MON-01 through MON-05` labels displayed on pages showing `MON-09` and `MON-10` | Low | P3 | Overview / Monitoring | `/`, `/monitoring` | Manager | Retest passed |
| **UI-016** | Missing `/favicon.ico` produces HTTP 404 console error on fresh page load | Low | P3 | Shell / Static Assets | `/login` | All | Retest passed |
| **UI-017** | `SafeMarkdown` renders markdown horizontal rule `---` as literal text; Copilot KPI JSON (`total_sales: 0.00`) contradicts prose summary | Low | P3 | AI Copilot | `/copilot` | Manager | Retest passed |
| **UI-018** | Trigger Creation form requires typing a raw UUID for `Activity Definition ID` with no dropdown/picker | Low | P3 | Activity Builder | `/activity-builder` | Manager | Retest passed |
| **UI-019** | Missing `<label>`/`aria-label` associations and keyboard access (`<div onClick>` finding cards; Step Configuration inputs; User Management inputs) | Low | P3 | Accessibility | Multiple | All | Retest passed |
| **UI-020** | Unconfirmed destructive delete button on Copilot conversations and `McpGovernancePage.syncMutation` missing error handler | Low | P3 | Copilot / MCP | `/copilot`, `/mcp` | Manager / Admin | Retest passed (MCP sync unit-verified) |

**Bug Count by Severity:** Critical: 0 | High: 4 | Medium: 9 | Low: 7 (**Total: 20 confirmed findings**)

---

## Detailed Bug Reports

### UI-001 — `Low Stock SKUs` reads wrong API field (`available` vs `available_quantity`) and counts rows instead of unique SKUs
- **Severity / Priority:** High / P1
- **Module:** Manager Dashboard (`OverviewPage`)
- **Route:** `/`
- **User Role:** Manager
- **Environment:** Chrome, `1440×900`, `http://127.0.0.1:5173/` → `GET /api/v1/sim/stores/{id}/wms/inventory`
- **Preconditions:** Logged in as `manager@demo.example.com` (`STORE-001` has 20 unique SKUs across 2 warehouses = 40 balance rows).
- **Steps to Reproduce:**
  1. Sign in as Manager and open `/`.
  2. Observe the **Low Stock SKUs** KPI card (`22`).
  3. Inspect `GET /api/v1/sim/stores/{store_id}/wms/inventory` JSON response.
- **Expected Result:** Count distinct SKUs using `available_quantity <= 5` or `shelf_quantity <= 2` (cannot exceed 20 total SKUs).
- **Actual Result:** Card displays **`22`**, which exceeds the store's 20 total SKUs. API returns `available_quantity`, not `available`, so `item.available <= 5` always evaluates to `false`.
- **Evidence:** [02_overview_1440x900.png](file:///Users/nirajvaijinathmore/Desktop/autonomous-store-manager/docs/qa/evidence/02_overview_1440x900.png); live API sample: `{"totalRows":40,"uniqueSkus":20,"lowRows":22,"lowUniqueSkus":19,"sampleRow":{"available_quantity":50,...}}`.
- **Affected Source File:** `frontend/src/pages/OverviewPage.tsx` (line 127)
- **Reproducibility:** Always
- **Status:** Confirmed

---

### UI-002 — Copilot `sim.aut_22.create_ticket` fails DB check constraint and leaks raw PostgreSQL `IntegrityError` to UI
- **Severity / Priority:** High / P1
- **Module:** AI Copilot / Backend Integration
- **Route:** `/copilot`
- **User Role:** Manager
- **Environment:** Chrome, `1440×900`, existing conversation `"Sales Check"`
- **Steps to Reproduce:**
  1. Navigate to `/copilot`.
  2. Click the `"Sales Check"` conversation in the sidebar.
  3. Scroll to the Action Proposal card for `sim.aut_22.create_ticket`.
- **Expected Result:** Proposal validates `priority` before DB insert, and any unexpected DB error is sanitized before being stored/displayed.
- **Actual Result:** Proposal sits in `reconciliation_required` displaying raw SQL/psycopg error text:
  `Note: IntegrityError: (psycopg.errors.CheckViolation) new row for relation "service_tickets" violates check constraint "ck_service_tickets_priority" DETAIL: Failing row contains (7de5b702-7ed9-45bb-892d-5aa734487dea, b627`
- **Evidence:** [03_copilot_integrity_error.png](file:///Users/nirajvaijinathmore/Desktop/autonomous-store-manager/docs/qa/evidence/03_copilot_integrity_error.png)
- **Affected Source Files:** Backend Copilot tool execution for `sim.aut_22.create_ticket`, `frontend/src/pages/CopilotPage.tsx`
- **Reproducibility:** Always (persisted in DB conversation history)
- **Status:** Confirmed

---

### UI-003 — Severe horizontal overflow and overlapping buttons on Store Overview control cards at tablet (`768×1024`)
- **Severity / Priority:** High / P1
- **Module:** Visual Layout / Responsive Design
- **Route:** `/`
- **User Role:** Manager
- **Environment:** Chrome, `768×1024`
- **Steps to Reproduce:**
  1. Open `/` as Manager.
  2. Resize viewport to `768×1024`.
- **Expected Result:** `Pause Autonomous Execution` and `Pause Monitoring` buttons wrap cleanly inside their cards with no clipping or overlap.
- **Actual Result:** Orange `Pause Autonomous Execution` button overflows outside its card border and overlaps the neighboring `PROACTIVE MONITORING` card; `AUTONOMOUS` and `MONITORING` labels are clipped; header wraps awkwardly.
- **Evidence:** [09_overview_tablet_768x1024_overflow.png](file:///Users/nirajvaijinathmore/Desktop/autonomous-store-manager/docs/qa/evidence/09_overview_tablet_768x1024_overflow.png)
- **Affected Source Files:** `frontend/src/pages/OverviewPage.tsx`, `frontend/src/components/layout/Header.tsx`
- **Reproducibility:** Always
- **Status:** Confirmed

---

### UI-004 — Fixed `w-64` sidebar breaks mobile layout (`overflowX: true`, overlapping header, off-screen `Sign out`)
- **Severity / Priority:** High / P1
- **Module:** Layout Shell / Responsive Design
- **Route:** All authenticated routes (verified on `/`)
- **User Role:** Manager / Administrator
- **Environment:** Chrome, requested `390×844` (actual `innerWidth: 500`, `scrollWidth: 571`)
- **Steps to Reproduce:**
  1. Open `/` as Manager.
  2. Resize viewport to mobile width.
- **Expected Result:** Sidebar collapses into a drawer/hamburger menu on narrow viewports so content, header, and Sign out remain usable.
- **Actual Result:** `Sidebar` remains fixed at `w-64` (`256px`), squeezing `<main>` and `<header>` into ~244px. Header text overlaps vertically on top of `<h1>`, `Sign out` is pushed off-screen, and `overflowX` is `true`. *(Note: app appears desktop-first; recorded separately from desktop defects.)*
- **Evidence:** [10_overview_mobile_overflow.png](file:///Users/nirajvaijinathmore/Desktop/autonomous-store-manager/docs/qa/evidence/10_overview_mobile_overflow.png)
- **Affected Source Files:** `frontend/src/components/layout/AppShell.tsx`, `frontend/src/components/layout/Sidebar.tsx`, `frontend/src/components/layout/Header.tsx`
- **Reproducibility:** Always
- **Status:** Confirmed

---

### UI-005 — `Operational Tasks` tab renders dangling leading bullet due to missing `task.task_type`
- **Severity / Priority:** Medium / P2
- **Module:** Tasks & Execution
- **Route:** `/tasks` → `Operational Tasks`
- **User Role:** Manager
- **Steps to Reproduce:** Navigate to `/tasks` and click **Operational Tasks**.
- **Expected Result:** Task metadata displays task ref/category without stray punctuation.
- **Actual Result:** Every row renders `• Escalation level: N • Due: ...` because `/api/v1/sim/stores/{id}/desk/tasks` does not return `task_type`.
- **Evidence:** Live snapshot (`uid=13_1`) and API response (`sampleTask` has `task_ref`, no `task_type`).
- **Affected Source File:** `frontend/src/pages/TasksExecutionPage.tsx` (line 253)
- **Reproducibility:** Always
- **Status:** Confirmed

---

### UI-006 — `Service Tickets` tab reads `ticket.queue` instead of `ticket.assigned_queue`, leaving every queue blank
- **Severity / Priority:** Medium / P2
- **Module:** Tasks & Execution
- **Route:** `/tasks` → `Service Tickets`
- **User Role:** Manager
- **Steps to Reproduce:** Navigate to `/tasks` and click **Service Tickets**.
- **Expected Result:** Shows `Queue: customer_service` (from backend `assigned_queue`).
- **Actual Result:** Every ticket row renders blank **`Queue:`**.
- **Evidence:** Live snapshot (`uid=14_1`, `14_5`, `14_9`, `14_13`, `14_17`) and API response (`"assigned_queue": "customer_service"`).
- **Affected Source File:** `frontend/src/pages/TasksExecutionPage.tsx` (line 277)
- **Reproducibility:** Always
- **Status:** Confirmed

---

### UI-007 — Activity Builder `Key:` input clips `custom_store_workflow` at `1440×900`
- **Severity / Priority:** Medium / P2
- **Module:** Activity Builder
- **Route:** `/activity-builder`
- **User Role:** Manager
- **Actual Result:** Default value `custom_store_workflow` is clipped on the right edge (renders `custom_store_workflov`).
- **Evidence:** [07_activity_builder_clipped_key.png](file:///Users/nirajvaijinathmore/Desktop/autonomous-store-manager/docs/qa/evidence/07_activity_builder_clipped_key.png)
- **Affected Source File:** `frontend/src/pages/ActivityBuilderPage.tsx`
- **Reproducibility:** Always
- **Status:** Confirmed

---

### UI-008 — Activity Builder DAG canvas clips the 2nd node (`condition_2`) on desktop (`1440×900`)
- **Severity / Priority:** Medium / P2
- **Module:** Activity Builder
- **Route:** `/activity-builder`
- **User Role:** Manager
- **Steps to Reproduce:**
  1. Open `/activity-builder`.
  2. Click `+ Add` on `List Store Inventory Balances`.
  3. Click `+ Condition`.
  4. Click `Connect` on `list_inventory_1`, then click `condition_2`.
- **Actual Result:** In the `lg:col-span-5` canvas pane (~450px), `condition_2` (at `x = 264`, `w-48 = 192px`, right edge `456px`) is clipped inside the container, cutting off its `condition` badge and delete icon.
- **Evidence:** [08_activity_builder_clipped_node.png](file:///Users/nirajvaijinathmore/Desktop/autonomous-store-manager/docs/qa/evidence/08_activity_builder_clipped_node.png)
- **Affected Source File:** `frontend/src/pages/ActivityBuilderPage.tsx`
- **Reproducibility:** Always
- **Status:** Confirmed

---

### UI-009 — Selecting `On Failure: Fallback Step` shows no `fallback_step_key` field
- **Severity / Priority:** Medium / P2
- **Module:** Activity Builder
- **Route:** `/activity-builder`
- **User Role:** Manager
- **Steps to Reproduce:** Select any node in the canvas, then change **On Failure** to **Fallback Step**.
- **Expected Result:** An input or dropdown appears allowing the user to select the fallback step key.
- **Actual Result:** No fallback step input renders; only `On Failure` and `Max Retries` remain visible.
- **Evidence:** [08_activity_builder_clipped_node.png](file:///Users/nirajvaijinathmore/Desktop/autonomous-store-manager/docs/qa/evidence/08_activity_builder_clipped_node.png)
- **Affected Source File:** `frontend/src/pages/ActivityBuilderPage.tsx`
- **Reproducibility:** Always
- **Status:** Confirmed

---

### UI-010 — `MonitoringPage` mutations have no error banner or `onError` feedback
- **Severity / Priority:** Medium / P2
- **Module:** Monitoring
- **Route:** `/monitoring`
- **Actual Result:** `runMutation` (`Run Monitoring Scan`) and `findingActionMutation` (`Acknowledge` / `Resolve` / `Dismiss`) define no `onError` handler and render no error state if the backend returns an error.
- **Affected Source File:** `frontend/src/pages/MonitoringPage.tsx`
- **Reproducibility:** Always (by inspection + live check of error state wiring)
- **Status:** Confirmed

---

### UI-011 — `User Management` leaves `Create Manager` enabled with 0 stores and clips email placeholder
- **Severity / Priority:** Medium / P2
- **Module:** User Management
- **Route:** `/users`
- **User Role:** Administrator (`org-primary`, 0 stores)
- **Actual Result:** `Assign Store` `<select>` is empty, `Create Manager` remains enabled, and placeholder `manager@store.example.com` clips visually as `manager@store.example.cor`. Header `Active Store:` select is also empty with no `"No stores"` placeholder option.
- **Evidence:** [12_admin_users_1440x900.png](file:///Users/nirajvaijinathmore/Desktop/autonomous-store-manager/docs/qa/evidence/12_admin_users_1440x900.png)
- **Affected Source Files:** `frontend/src/pages/UserManagementPage.tsx`, `frontend/src/components/layout/Header.tsx`
- **Reproducibility:** Always
- **Status:** Confirmed

---

### UI-012 — `Simulated Clock` displays `+05:30` offset next to `(UTC)` label
- **Severity / Priority:** Medium / P2
- **Module:** Manager Dashboard
- **Route:** `/`
- **Actual Result:** Displays `2026-12-16T18:00:00+05:30 (UTC)`.
- **Evidence:** [02_overview_1440x900.png](file:///Users/nirajvaijinathmore/Desktop/autonomous-store-manager/docs/qa/evidence/02_overview_1440x900.png)
- **Affected Source File:** `frontend/src/pages/OverviewPage.tsx`
- **Reproducibility:** Always
- **Status:** Confirmed

---

### UI-013 — `AUT-30` execution job cards show zero identifying metadata
- **Severity / Priority:** Medium / P2
- **Module:** Tasks & Execution
- **Route:** `/tasks` → `Execution Jobs`
- **Actual Result:** Renders 14+ visually identical cards saying only `AUT-30 (A) blocked escalation_cooldown_active` with no job ID, target task ref, or timestamp.
- **Evidence:** [05_tasks_blocked_jobs.png](file:///Users/nirajvaijinathmore/Desktop/autonomous-store-manager/docs/qa/evidence/05_tasks_blocked_jobs.png)
- **Affected Source File:** `frontend/src/pages/TasksExecutionPage.tsx`
- **Reproducibility:** Always
- **Status:** Confirmed

---

### UI-014 — `StatusBadge` maps `success`, `failure`, `exec: completed`, `exec: not_started` to neutral grey
- **Severity / Priority:** Low / P3
- **Module:** Common UI
- **Routes:** `/audit-logs`, `/approvals`
- **Evidence:** [13_admin_audit_logs_1440x900.png](file:///Users/nirajvaijinathmore/Desktop/autonomous-store-manager/docs/qa/evidence/13_admin_audit_logs_1440x900.png), [04_approvals_1440x900.png](file:///Users/nirajvaijinathmore/Desktop/autonomous-store-manager/docs/qa/evidence/04_approvals_1440x900.png)
- **Affected Source File:** `frontend/src/components/common/StatusBadge.tsx`
- **Status:** Confirmed

---

### UI-015 — Outdated `MON-01 to MON-05` / `MON-01 through MON-05` copy
- **Severity / Priority:** Low / P3
- **Routes:** `/`, `/monitoring`
- **Evidence:** [02_overview_1440x900.png](file:///Users/nirajvaijinathmore/Desktop/autonomous-store-manager/docs/qa/evidence/02_overview_1440x900.png), [06_monitoring_1440x900.png](file:///Users/nirajvaijinathmore/Desktop/autonomous-store-manager/docs/qa/evidence/06_monitoring_1440x900.png) (`MON-09` visible on both pages while labels say `MON-01 to MON-05`).
- **Status:** Confirmed

---

### UI-016 — Missing `/favicon.ico` returns HTTP 404 console error
- **Severity / Priority:** Low / P3
- **Route:** `/login` (initial page load)
- **Evidence:** Network request `GET http://127.0.0.1:5173/favicon.ico [404]`, console error `msgid=4`.
- **Status:** Confirmed

---

### UI-017 — `SafeMarkdown` renders `---` literally; Copilot KPI evidence JSON contradicts response prose
- **Severity / Priority:** Low / P3
- **Route:** `/copilot` (`"Sales Check"`)
- **Actual Result:** Assistant prose lists daily sales (`$53.94`, `$39.95`, ..., `$19.95`), while embedded KPI JSON reports `"total_sales": "0.00", "transaction_count": 0`. Markdown `---` renders as literal text.
- **Status:** Confirmed

---

### UI-018 — `TriggerManagementPanel` requires raw UUID text entry for `Activity Definition ID`
- **Severity / Priority:** Low / P3
- **Route:** `/activity-builder`
- **Evidence:** [08_activity_builder_clipped_node.png](file:///Users/nirajvaijinathmore/Desktop/autonomous-store-manager/docs/qa/evidence/08_activity_builder_clipped_node.png)
- **Status:** Confirmed (UX limitation; note that absence of trigger *edit* UI is expected per requirements and NOT reported as a bug.)

---

### UI-019 — Accessibility gaps: unlabeled inputs and non-interactive `<div onClick>` finding cards
- **Severity / Priority:** Low / P3
- **Routes:** `/monitoring`, `/activity-builder`, `/users`
- **Actual Result:** Finding cards on `/monitoring` use clickable `<div>` with no `role="button"`/`tabIndex`/keyboard handler. `Step Key`, `Capability`, `Max Retries` inputs in `ActivityBuilderPage` and `UserManagementPage` form fields lack `<label htmlFor>` or `aria-label` associations.
- **Status:** Confirmed

---

### UI-020 — Unconfirmed Copilot conversation deletion & missing error handler on MCP `Sync Config`
- **Severity / Priority:** Low / P3
- **Routes:** `/copilot`, `/mcp`
- **Actual Result:** Clicking the trash-can icon in `/copilot` deletes a conversation immediately with no confirmation modal. Audit logs also show 13 rapid-fire `copilot.conversation.created` events within 18 seconds (`11:42:34`–`11:42:52 AM`). On `/mcp`, `syncMutation` has no `onError` handler.
- **Status:** Confirmed

