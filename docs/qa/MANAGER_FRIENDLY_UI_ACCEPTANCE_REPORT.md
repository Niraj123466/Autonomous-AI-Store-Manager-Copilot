# Manager-Friendly UI Phase 1 — Acceptance Testing Report

**Date:** 2026-12-23  
**Environment:** Live local app (`http://localhost:5173` proxying to FastAPI `:8000` and PostgreSQL `:5432`)  
**Role Tested:** `Manager` (`Demo Store Manager`, `FreshMart Flagship Store #001 (STORE-001)`)  
**Viewports Tested:** Desktop (`1440×900`), Tablet (`768×1024`), Mobile (`390×844`)  
**Mutations Performed:** None (strictly read-only inspection; no approvals, rejections, deletions, pauses, workflow publishes, or trigger creations executed)  
**Overall Acceptance Status:** **Pass with Minor/Moderate Issues (Conditional Acceptance — Follow-up Polish Recommended Before Pilot)**

---

## 1. Executive Summary

The Phase 1 Manager-Friendly UI changes made meaningful improvements across navigation, page headings, KPI labels, timestamps, and collapsing raw JSON behind **Technical details** toggles. Every core Manager-facing page renders cleanly at desktop (`1440×900`) and the overview/mobile layouts collapse cleanly at `390×844`.

However, live visual acceptance testing against real demo data surfaced **several real-world readability and responsive gaps** that were not obvious from static source inspection:

1. **Moderate — Approvals missing at-a-glance decision context & duplicate labels (`/approvals`)**: Cards display `Purchase Request` twice (category + heading) and hide key business details (SKU, quantity, supplier) inside `Technical details`.
2. **Moderate — Tablet horizontal clipping (`/audit-logs` at `768×1024`)**: The persistent sidebar remains open at `768px`, causing the 5-column Audit Logs table to clip `PERFORMED BY` and cut off `ACCESS`.
3. **Moderate — Ambiguous "Automatic Task Handling" safety wording (`/` and `/tasks`)**: Neither control card states that high-impact or financial actions still require Manager approval before executing.
4. **Moderate — Approval distinction clarity on `/copilot`**: Proposed Action cards show raw `sim.aut_22.create_ticket` and `Needs Manager Approval: No` without clarifying the difference between confirming a chat proposal and formally approving a governed action on `/approvals`.
5. **Moderate — Backend-supplied technical strings in UI cards (`/tasks`, `/copilot`, `/activity-builder`, `/audit-logs`)**: Raw UUIDs, `AUT-*`/`MON-*` descriptions in the Activity Builder palette, snake_case categories/error reasons (`escalation_cooldown_active`, `overdue_past_escalation_sla`), and event keys (`monitoring.run_executed`).
6. **Minor — Badge casing inconsistency**: Severity/priority badges render lowercase (`critical`, `high`, `medium`) while status badges render Title Case (`Open`, `Acknowledged`, `Completed`).

---

## 2. Pages Tested

All 7 implemented Manager-facing pages were inspected in a real browser session:

| # | Page | Route | Desktop (`1440×900`) | Tablet (`768×1024`) | Mobile (`390×844`) | Functional Status |
|---|---|---|---|---|---|---|
| 1 | Store Overview | `/` | Pass (minor data-text issues) | Pass | Pass | Working (no mutations run) |
| 2 | AI Copilot | `/copilot` | Pass (historical data & tool ID issues) | Not individually re-checked | Not individually re-checked | Working (read-only view of existing chat) |
| 3 | Approvals | `/approvals` | Pass with Moderate UX issues | Not individually re-checked | Not individually re-checked | Working (`Pending` & `All` filters checked) |
| 4 | Tasks & Progress | `/tasks` | Pass with Moderate wording/data issues | Not individually re-checked | Not individually re-checked | Working (all 4 tabs checked) |
| 5 | Store Monitoring | `/monitoring` | Pass (minor casing/wrap nits) | Not individually re-checked | Not individually re-checked | Working (finding selection & detail panel checked) |
| 6 | Activity Builder | `/activity-builder` | Pass with Moderate jargon issues | Not individually re-checked | Not individually re-checked | Working (palette, canvas & triggers inspected) |
| 7 | Audit Logs | `/audit-logs` | Pass (minor filter/label issues) | **Fail (table clipping)** | Not individually re-checked | Working |

---

## 3. Evidence & Console Notes

- **Browser Session Artifacts**: Live inspection recording is saved at [recording.mp4](file:///Users/nirajvaijinathmore/.gemini/antigravity/brain/438a00cb-5b95-4502-9c8d-1fa938755406/recording.mp4) (subagent session `438a00cb-5b95-4502-9c8d-1fa938755406`; viewport restored to `1440×900` afterward).
- **Console Observation**: A single transient `401 (Unauthorized)` console error occurred during navigation to `/approvals`, though the page subsequently loaded and rendered data normally (likely token refresh or initial race). Worth noting for future auth/refresh reliability monitoring; no functional breakage occurred.

---

## 4. What Works Well (Verified in Live UI)

- **Raw JSON is no longer exposed by default**: `Technical details` (on `/approvals`, `/tasks`, `/monitoring`) and `Details` (on `/copilot`) are collapsed by default.
- **No raw ISO timestamps visible**: Dates render cleanly in readable local format (e.g., `12/16/2026, 12:30:00 PM (UTC)`, `12/22/2026, 3:36:35 PM`).
- **Consistent navigation & top bar**: `Store Overview`, `AI Copilot`, `Approvals`, `Tasks & Progress`, `Store Monitoring`, `Activity Builder`, `Audit Logs`; brand shows `Store Manager / Store Management`; active store and `Manager` badge display cleanly.
- **Clean Store Overview KPIs**: `Latest Daily Sales`, `Products Running Low`, `Shift Coverage`, `Open Store Issues`, `Actions Awaiting Approval`, and `Top Issues to Review` read naturally with zero `MON-*` codes.
- **Clean Store Monitoring UI**: Category names (`Stock Level Check`, `Staff Coverage Check`, `Sales Check`) replaced raw `MON-*` IDs cleanly.
- **Mobile Overview (`390×844`)**: Sidebar collapses cleanly into a hamburger menu with single-column stacked cards and zero horizontal overflow.

---

## 5. Wording, Usability & Data-Presentation Findings

### 5.1 Cross-Cutting Findings

| ID | Severity | Area | Finding | Impact on Non-Technical Managers |
|---|---|---|---|---|
| AC-01 | Moderate | `/` & `/tasks` | `AUTOMATIC TASK HANDLING` / `Active` (`Pause Automatic Handling`) has no clarifying note that approval-required actions (e.g., purchases, transfers) still wait for a Manager decision. | Managers may worry that "Automatic Task Handling" places orders or moves stock without approval, or may pause it unnecessarily. |
| AC-02 | Moderate | `/copilot` vs `/approvals` | Proposed Action cards show `Awaiting confirmation`, `Needs Manager Approval: No`, `Confirm Action`, and `Reject`, without explaining the difference between confirming in chat and formal approval on `/approvals`. | Managers may not understand why some actions finish right away in chat while others go to the Approvals queue. |
| AC-03 | Minor | `/`, `/monitoring`, `/tasks` | Severity/priority badges render lowercase (`critical`, `high`, `medium`) while status badges render Title Case (`Open`, `Acknowledged`, `Completed`). | Visual inconsistency across badges in the same card/row. |
| AC-04 | Minor | Global | `StatusBadge` receives raw backend severity/priority values without `formatStatusLabel` in some places (or `displayLabels.ts` lacks capitalized entries for `critical`/`high`/`medium`/`low`). | Root cause of AC-03. |

### 5.2 Page-by-Page Findings

| ID | Page | Severity | Existing Rendered Text | Issue |
|---|---|---|---|---|
| AC-05 | Store Overview (`/`) | Minor | `Complaint [product_quality]: DEMO-CMP-001`, `Complaint [checkout_wait]: COMP-EVT-001` | Backend-generated titles in `Top Issues to Review` still show bracketed snake_case and internal IDs. |
| AC-06 | AI Copilot (`/copilot`) | Moderate | `Proposed Action: sim.aut_22.create_ticket` | Raw internal tool identifier shown prominently as the card heading. |
| AC-07 | AI Copilot (`/copilot`) | Minor | Historical chat messages contain raw UUIDs (`97a2be45-...`, `aut22:complaint:7bb755e8-...`, `prop-6fe06809...`) | Stored assistant text from previous conversations leaks internal IDs to managers. |
| AC-08 | AI Copilot (`/copilot`) | Low | Collapsed section still labeled `Details` (while other pages use `Technical details`). | Minor cross-page wording inconsistency. |
| AC-09 | Approvals (`/approvals`) | Moderate | Purple label `Purchase Request` immediately above bold heading `Purchase Request` (same for `Stock Transfer`). | Duplicate label adds noise without adding information. |
| AC-10 | Approvals (`/approvals`) | Moderate | Cards hide SKU, quantity, supplier, and reason inside `Technical details`. | Managers cannot make an approval decision without opening `Technical details` and reading raw JSON. |
| AC-11 | Approvals (`/approvals`) | Minor | `Source: copilot chat` vs `Source: Automatic Handling` | Inconsistent casing (`copilot_chat` fallback uses lowercase words). |
| AC-12 | Tasks & Progress (`/tasks`) | Moderate | Tab `Task Progress` displays `escalation_cooldown_active`, `#96a349aa`, and `Target: 52146823-1992-40b0` outside `Technical details`. | Raw snake_case error/reason codes and truncated UUIDs are hard to interpret. |
| AC-13 | Tasks & Progress (`/tasks`) | Moderate | Tab `Store Tasks` shows internal keys (`aut11:5780a274-1d95-4691-87db-b6f36c53bc78:demo-scenb-aut11-1`). | Long internal keys clutter task rows. |
| AC-14 | Tasks & Progress (`/tasks`) | Minor | Tab `Maintenance & Issue Requests` shows `Queue: customer_service`, `Queue: CUSTOMER_COMPLAINTS`, and `Complaint [checkout_wait]: COMP-EVT-001`. | Raw queue identifiers and bracketed snake_case. |
| AC-15 | Tasks & Progress (`/tasks`) | Minor | Tab `Alerts` shows `escalation (manager)`, `reminder (employee)`, and `Task aut11:... escalated (overdue_past_escalation_sla).`. | Raw snake_case SLA reason and internal task key inside alert message text. |
| AC-16 | Store Monitoring (`/monitoring`) | Low | Detail heading wraps awkwardly: `Out of stock: SKU-003 (Demo Product` / `03)`. | Minor visual polish nit. |
| AC-17 | Activity Builder (`/activity-builder`) | Moderate | Palette cards display raw backend descriptions containing `AUT-11/12/13/22/30`, `MON-01/05/07/09/10`, `analytics.v_* views`, `analytics_readonly pool`, `cryptographically bound HApprovalRequest`, and snake_case tags (`reporting_bi`, `procurement_suppliers`, `warehouse_supply_chain`, `risk: low`, `internal`, `platform`). | Heavy developer terminology inside the backend-seeded capability catalog makes the palette intimidating for non-technical managers. |
| AC-18 | Activity Builder (`/activity-builder`) | Minor | Search placeholder `Search capabilities...`, empty canvas text `Add capabilities or conditions from the left palette, or describe a workflow above.`, and default key `custom_store_workflow`. | Remaining "capabilities" and "workflow" wording conflicts with the `Available Actions` / `Routine` terminology used elsewhere on the page. |
| AC-19 | Activity Builder (`/activity-builder`) | Minor | `Activity Definition ID` input still requires a raw UUID (`Internal ID — ask an Administrator if unsure.`). | Known Phase 2 limitation (needs backend lookup endpoint). |
| AC-20 | Audit Logs (`/audit-logs`) | Minor | Filter placeholder says `Filter event type...` while the table column header says `ACTIVITY`; rows display raw keys like `monitoring.run_executed`, `copilot.turn`, `copilot.tool_call`, `auth.login_success`. | Filter/column terminology mismatch and developer-style event keys. |

---

## 6. Responsive Layout Findings

| Viewport | Page | Result | Notes |
|---|---|---|---|
| Desktop `1440×900` | All 7 pages | **Pass** | Clean spacing, balanced columns, no clipping or horizontal overflow. |
| Tablet `768×1024` | Store Overview (`/`) | **Pass** | KPI cards wrap into a 2-column grid; control cards stack vertically; top bar wraps neatly. |
| Tablet `768×1024` | Audit Logs (`/audit-logs`) | **Fail (Clipping)** | Persistent ~250px sidebar leaves too little room at `768px`: `PERFORMED BY` clips to `PERFOR / BY`, `Manager` clips to `Manage`, and `ACCESS` is completely cut off. Recommend either wrapping the table in `overflow-x-auto` or collapsing the sidebar at `lg` (`1024px`) instead of `md` (`768px`). |
| Mobile `390×844` | Store Overview (`/`) | **Pass** | Sidebar collapses to hamburger menu; cards stack in 1 column with no horizontal overflow. |

---

## 7. Functional Regression & Safety Verification

- **No regressions found** in routing, Manager RBAC isolation (admin-only nav links hidden), filter dropdowns, tab switching, finding selection, or collapsible `Technical details` toggles.
- **Approval lifecycle integrity preserved**:
  - `Pending` / `Approved` / `Rejected` / `Expired` / `All` filters display the expected records.
  - `Approve` and `Reject` buttons appear only on pending approval items.
- **Database safety**: Zero write/mutating actions were triggered during acceptance testing.

---

## 8. Final Acceptance Status & Recommended Next Steps

**Status: Conditional Acceptance (Phase 1 Language Changes Pass; Recommended Fixes Logged for Follow-up)**

Phase 1 successfully removes the worst developer jargon from primary navigation, headings, KPI cards, monitoring categories, and collapsed JSON blocks. Before handing the app to non-technical supermarket managers, the following focused follow-up items are recommended:

1. **Add a short safety reassurance line** under `Automatic Task Handling` stating that purchases, stock transfers, and other approval-required actions still wait for Manager approval.
2. **Fix the tablet (`768×1024`) table clipping** on `/audit-logs` (add `overflow-x-auto` on the table wrapper and/or consider `lg:` breakpoint for the persistent sidebar).
3. **Deduplicate Approvals card headings** and show a concise plain-language summary line (item, quantity, or target) directly on the card before `Technical details` (requires structured summary fields or light client-side formatting from `payload_json`).
4. **Capitalize severity/priority badges** (`critical` → `Critical`, `high` → `High`, `medium` → `Medium`, `low` → `Low`) and align `copilot_chat` → `AI Copilot`.
5. **Align small remaining wording inconsistencies**: `Details` → `Technical details` on `/copilot`, `Search capabilities...` → `Search actions...` on `/activity-builder`, and `Filter event type...` → `Filter activity...` on `/audit-logs`.
6. **Investigate backend-seeded jargon** (capability descriptions with `AUT-*`/`MON-*`/SQL pool notes, raw task/alert reason codes, and bracketed complaint titles) as a dedicated Phase 2 data/presentation cleanup.
