# Manager-Friendly UI — Phase 1.1, Batch B Report

**Date:** 2026-12-23  
**Scope:** Remaining technical language cleanup identified in live acceptance testing and [MANAGER_FRIENDLY_UI_PHASE_1_1_BATCH_A_REPORT.md](file:///Users/nirajvaijinathmore/Desktop/autonomous-store-manager/docs/qa/MANAGER_FRIENDLY_UI_PHASE_1_1_BATCH_A_REPORT.md)  
**Backend / DB / API / Security Changes:** None (strictly frontend-focused)  
**Git Status:** No commits or pushes performed

---

## 1. Files Changed

- [displayLabels.ts](file:///Users/nirajvaijinathmore/Desktop/autonomous-store-manager/frontend/src/utils/displayLabels.ts)
- [CopilotPage.tsx](file:///Users/nirajvaijinathmore/Desktop/autonomous-store-manager/frontend/src/pages/CopilotPage.tsx)
- [TasksExecutionPage.tsx](file:///Users/nirajvaijinathmore/Desktop/autonomous-store-manager/frontend/src/pages/TasksExecutionPage.tsx)
- [ActivityBuilderPage.tsx](file:///Users/nirajvaijinathmore/Desktop/autonomous-store-manager/frontend/src/pages/ActivityBuilderPage.tsx)
- [AuditLogsPage.tsx](file:///Users/nirajvaijinathmore/Desktop/autonomous-store-manager/frontend/src/pages/AuditLogsPage.tsx)
- [ApprovalsPage.tsx](file:///Users/nirajvaijinathmore/Desktop/autonomous-store-manager/frontend/src/pages/ApprovalsPage.tsx)
- [copilot-and-approvals.test.tsx](file:///Users/nirajvaijinathmore/Desktop/autonomous-store-manager/frontend/tests/copilot-and-approvals.test.tsx)
- [tasks-and-monitoring.test.tsx](file:///Users/nirajvaijinathmore/Desktop/autonomous-store-manager/frontend/tests/tasks-and-monitoring.test.tsx)
- [admin-governance.test.tsx](file:///Users/nirajvaijinathmore/Desktop/autonomous-store-manager/frontend/tests/admin-governance.test.tsx)

---

## 2. Before-and-After Wording Examples

| Page | Before | After |
|---|---|---|
| AI Copilot (`/copilot`) | `Proposed Action: sim.aut_22.create_ticket` | `Proposed Action: Create Store Issue Follow-up` (raw ID in collapsed `Technical details`) |
| Tasks & Progress — Task Progress | `escalation_cooldown_active` + visible `#96a349aa` / `Target: 52146823-1992-40b0` | `A reminder was recently sent. Another reminder is not due yet.` (job/activity/target/reason code in collapsed `Technical details`) |
| Tasks & Progress — Store Tasks | `aut11:5780a274-...:demo-scenb-aut11-1` | `Automatic restock task` |
| Tasks & Progress — Maintenance Requests | `Complaint [product_quality]: DEMO-CMP-001`, `Queue: customer_service`, `Queue: CUSTOMER_COMPLAINTS` | `Customer reported a product-quality problem.`, `Queue: Customer Service`, `Queue: Customer Complaints` |
| Tasks & Progress — Alerts | `escalation (manager)`, `Task aut11:... escalated (overdue_past_escalation_sla).` | `Escalation (Manager)`, `Task restock task escalated (passed its follow-up deadline).` |
| Activity Builder (`/activity-builder`) | `Search capabilities...`, `Run a read-only SQL query against curated analytics.v_* views via analytics_readonly pool.`, `reporting_bi`, `risk: low`, `AUT-12`, `MON-05`, `cryptographically bound HApprovalRequest` | `Search available actions...`, `Run a read-only report query on store data.`, `Reports`, `Low risk`, `Needs Approval`, plain-language business descriptions with raw key/source under collapsed `Technical details` |
| Audit Logs (`/audit-logs`) | `Filter event type...`, `monitoring.run_executed`, `copilot.turn`, `copilot.tool_call`, `auth.login_success` | `Filter activity...`, `Store monitoring completed`, `Manager interacted with AI Copilot`, `AI Copilot checked store data`, `User signed in` (raw `event_type` under collapsed `Technical details`) |
| Approvals (`/approvals`) | Long `Reason` truncated with ellipsis in 4-column grid | `Reason` spans full row width (`sm:col-span-2 lg:col-span-4 break-words`) so full text is readable on desktop, tablet, and touch devices |

---

## 3. Actual Mappings Implemented (Verified Against Backend Code)

All mappings in `frontend/src/utils/displayLabels.ts` were derived directly from the real backend codebase:

- **Copilot Tools** (`backend/src/app/services/copilot_tool_catalog.py`):
  - `sim.aut_11.replenish_shelf` → `Restock Shelves`
  - `sim.aut_12.create_requisition` → `Create Purchase Request`
  - `sim.aut_13.create_transfer_request` → `Request Stock Transfer`
  - `sim.aut_22.create_ticket` → `Create Store Issue Follow-up`
  - `sim.aut_30.escalate_task` → `Escalate Overdue Task`
- **Execution Reasons** (`backend/src/app/services/autonomous_rule_engine.py`): 18 explicit rule reason codes mapped (including `escalation_cooldown_active`, `reminder_cooldown_active`, `overdue_past_escalation_sla`, `overdue_past_reminder_sla`, `within_grace_period`, `max_escalation_level_reached`, `missing_assignee`, `cooldown_active`, `no_eligible_active_employee`, `shelf_below_threshold_backroom_available`, `insufficient_backroom_or_shelf_ok`, `single_warehouse_only`, `no_feasible_surplus_transfer`, `no_distinct_surplus_warehouse`, `surplus_below_min_transfer_qty`, `local_shortage_with_warehouse_surplus`, `deferred_to_active_aut_13`, `total_stock_above_reorder`).
- **Complaint Categories**: `product_quality`, `checkout_wait`, `service`, `pricing`, `availability` (only rewritten when matching `^Complaint \[([a-z_]+)\]:\s*(.+)$` with a known category).
- **Queues**: `customer_service`, `customer_complaints`, `store_operations`, `maintenance`.
- **Notifications & Recipients**: `escalation` → `Escalation`, `reminder` → `Reminder`, `manager` → `Manager`, `employee` → `Staff Member`.
- **Capabilities** (`backend/alembic/versions/0015_capability_registry_schema.py`): All 12 built-in capabilities mapped to plain-language business descriptions (explicitly noting `(requires manager approval)` for `internal.erp.create_purchase_order` and `internal.wms.transfer_stock`), plus all 12 department labels and risk labels (`Low risk`, `Medium risk`, `High risk`).
- **Audit Event Types** (`grep` across `backend/src/`): 50+ real event keys mapped across `auth.*`, `admin.*`, `monitoring.*`, `copilot.*`, `autonomous.*`, `desk.*`, `erp.*`, `wms.*`, `pos.*`, and `workflow.*`.

---

## 4. Unknown-Value Fallback Behaviour

- **Unknown tools**: `formatToolLabel` returns generic `"Store Action"` without inventing what the tool does; raw `tool_identifier` remains under `Technical details`.
- **Unknown execution reasons**: `formatExecutionReason` returns the original string unchanged so real errors are never misrepresented.
- **Unknown complaint categories**: `formatComplaintTitle` returns the original title unchanged.
- **Unknown capabilities**: `formatCapabilityDescription` returns the backend-supplied description (or empty string if `null`).
- **Unknown audit events**: `formatAuditEventLabel` returns the original `event_type` string unchanged.
- **Unknown queues / task refs / notification types**: Formatted cleanly with underscores replaced by spaces or left as-is.

---

## 5. Technical Information Retained for Administrators

No technical data was discarded. Original identifiers remain accessible inside collapsed **`Technical details`** `<details>` elements:
- **Copilot**: Raw `Action ID` (`tool_identifier`) on Proposed Action cards + intent/tools/KPIs on assistant messages.
- **Tasks & Progress**: Short job ID, activity code, full target reference/UUID, raw reason code (when translated), and verification evidence JSON.
- **Activity Builder**: Raw `capability_key` and `capability_source`.
- **Audit Logs**: Raw `event_type` key (and raw values remain accepted by the filter box).
- **Approvals**: Raw `activity_code`, `target_id`, and `payload_json`.

---

## 6. Verification, Test & Build Results

- **Frontend Tests (`npm --prefix frontend test`)**: **Passed** — 8/8 test files, 29/29 tests.
- **Production Build (`npm --prefix frontend run build`)**: **Passed** — `tsc -b && vite build` completed in `1.09s` with 0 errors (`dist/assets/index-Cx9Lvg8Q.js`, 443.48 kB).
- **Live Browser Verification (`http://localhost:5173`, read-only, zero mutations)**:
  - **AI Copilot (`/copilot`) — PASS**: Heading reads `Proposed Action: Create Store Issue Follow-up`; raw tool ID inside collapsed `Technical details`.
  - **Tasks & Progress (`/tasks`) — PASS**: All 4 tabs verified (`A reminder was recently sent...`, `Automatic restock task`, plain complaint titles, `Customer Service` / `Customer Complaints`, `Escalation (Manager)`).
  - **Activity Builder (`/activity-builder`) — PASS**: `Search available actions...` placeholder; all 12 capability cards show plain-language business descriptions and readable tags with raw keys collapsed.
  - **Audit Logs (`/audit-logs`) — PASS**: `Filter activity...` placeholder; plain-language event rows with raw keys collapsed.
  - **Approvals (`/approvals`) — PASS**: Long `Reason` wraps cleanly across its own row with zero truncation.
  - **Responsive Spot-Check (`/tasks` at `768×1024` & `390×844`) — PASS**: Zero whole-page horizontal overflow.

---

## 7. Remaining Usability Limitations

- Historical AI Copilot messages persisted in PostgreSQL still display raw UUIDs embedded inside assistant prose (intentionally untouched to avoid rewriting stored conversation history).
- Minor alert wording nit: `"Task restock task escalated (passed its follow-up deadline)."` repeats the word `task` because the backend prefix is `"Task "`.
- Minor accessibility nit on `/audit-logs`: the filter input's `aria-label` still says `"Filter by event type"` while its visible placeholder says `"Filter activity..."`.
- `TriggerManagementPanel.tsx` still requires a manual `Activity Definition ID` UUID when creating a trigger (needs a backend listing endpoint in a future phase).
- Store Overview's `Top Issues to Review` card shows raw backend-generated titles (e.g., `Complaint [product_quality]: DEMO-CMP-001`) because `formatComplaintTitle` was scoped to `TasksExecutionPage` in Batch B.

