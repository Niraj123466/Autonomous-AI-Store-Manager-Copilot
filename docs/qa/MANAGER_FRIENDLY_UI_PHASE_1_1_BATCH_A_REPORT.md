# Manager-Friendly UI — Phase 1.1, Batch A Report

**Date:** 2026-12-23  
**Scope:** Critical usability polish identified in [MANAGER_FRIENDLY_UI_ACCEPTANCE_REPORT.md](file:///Users/nirajvaijinathmore/Desktop/autonomous-store-manager/docs/qa/MANAGER_FRIENDLY_UI_ACCEPTANCE_REPORT.md)  
**Backend / DB / Auth Changes:** None (strictly frontend-focused)  
**Git Status:** No commits or pushes performed  
**Batch B Status:** Not started (awaiting review)

---

## 1. Files Changed

- [displayLabels.ts](file:///Users/nirajvaijinathmore/Desktop/autonomous-store-manager/frontend/src/utils/displayLabels.ts)
- [OverviewPage.tsx](file:///Users/nirajvaijinathmore/Desktop/autonomous-store-manager/frontend/src/pages/OverviewPage.tsx)
- [TasksExecutionPage.tsx](file:///Users/nirajvaijinathmore/Desktop/autonomous-store-manager/frontend/src/pages/TasksExecutionPage.tsx)
- [CopilotPage.tsx](file:///Users/nirajvaijinathmore/Desktop/autonomous-store-manager/frontend/src/pages/CopilotPage.tsx)
- [ApprovalsPage.tsx](file:///Users/nirajvaijinathmore/Desktop/autonomous-store-manager/frontend/src/pages/ApprovalsPage.tsx)
- [AuditLogsPage.tsx](file:///Users/nirajvaijinathmore/Desktop/autonomous-store-manager/frontend/src/pages/AuditLogsPage.tsx)
- [copilot-and-approvals.test.tsx](file:///Users/nirajvaijinathmore/Desktop/autonomous-store-manager/frontend/tests/copilot-and-approvals.test.tsx)

---

## 2. Before / After Examples

| Page / Area | Before | After |
|---|---|---|
| Store Overview (`/`), Tasks & Progress (`/tasks`) | `Automatic Task Handling` card had no approval safety note. | Added visible explanation: *"Routine tasks can be handled automatically. Purchases, stock transfers and other actions requiring manager approval will wait for your approval before proceeding."* |
| AI Copilot (`/copilot`) | Proposed Action card showed only `Confirm Action` with no explanation of routine vs. approval-required behavior. | Routine actions show *"Confirming starts this routine action right away within store rules."* with **`Confirm Action`**. Approval-required actions show *"Submitting sends this request to the Approvals page. It will not run until a manager formally approves it."* with **`Submit for Approval`**. `Reject` unchanged. |
| AI Copilot (`/copilot`) | Collapsed metadata toggle labeled `Details`. | Relabeled to **`Technical details`** (consistent with Approvals, Tasks, and Monitoring). |
| Approvals (`/approvals`) | Cards repeated action label twice (e.g. `Purchase Request` badge above `Purchase Request` heading) and hid all decision fields inside raw JSON. | Single clear card heading (`Purchase Request` / `Stock Transfer`), clean 4-column summary grid showing only genuine payload fields, and raw JSON retained under collapsed **`Technical details`**. |
| Approvals (`/approvals`) | `Source: copilot chat` (lowercase fallback). | `Source: AI Copilot` (`copilot_chat` mapped in `displayLabels.ts`). |
| Global badges | Lowercase `critical`, `high`, `medium`, `low`. | Title Case **`Critical`**, **`High`**, **`Medium`**, **`Low`** (badge tone inference and raw API values preserved). |
| Audit Logs (`/audit-logs`) | `overflow-hidden` container clipped `PERFORMED BY` and cut off `ACCESS` at `768×1024`. | `overflow-x-auto` table container with `whitespace-nowrap` column headers; zero whole-page horizontal overflow across all tested viewports. |

---

## 3. Approval-Summary Fields Supported by Actual Payloads

Verified against `backend/src/app/services/autonomous_execution_service.py`, `backend/src/app/services/copilot_service.py`, and `frontend/src/types/api.ts`:

- **Actual `AUT-12` (`purchase_requisition`) payload keys**: `sku_id`, `supplier_id`, `requested_quantity` (plus `sku_code`, `sku_name`, `product_name`, `quantity`, `supplier_name`, `supplier_code`, `reason` when supplied by Copilot `validated_arguments_json`).
- **Actual `AUT-13` (`transfer_request`) payload keys**: `sku_id`, `from_warehouse_id`, `to_warehouse_id`, `requested_quantity` (plus optional `from_warehouse_name`/`code`, `to_warehouse_name`/`code`, `reason`).
- **Client-side formatting implemented in `ApprovalsPage.tsx`**:
  - Reuses the existing read-only `storeApi.getInventory(activeStoreId)` query (guarded with `Array.isArray(...)` for resilience) to resolve `sku_id` → real `sku_name (sku_code)` and warehouse UUIDs → `Storage #1` / `Storage #2`.
  - Falls back cleanly to `sku_code`, `Supplier #<short-id>`, or `Location #<short-id>` only when present; never invents missing values.
  - When a payload has none of these fields, shows *"Additional request details are available under Technical details below."*

---

## 4. Responsive & Live Browser Verification Results

Verified read-only in the live browser at `http://localhost:5173` (no mutations performed; viewport restored to `1440×900`):

- **Store Overview (`/`) — PASS**: Approval safety note displayed verbatim under `AUTOMATIC TASK HANDLING`; severity badges capitalized (`Critical`, `High`).
- **AI Copilot (`/copilot`) — PASS**: Proposed Action card displays routine confirmation guidance and `Confirm Action` button; collapsed metadata toggles display `Technical details`.
- **Approvals (`/approvals`) — PASS**: Checked both `Pending` and `All` views; duplicate headings removed; clean summary grids render `Product`, `Quantity`, `Supplier` / `From`–`To`, and `Reason` (when present); `Source: AI Copilot` displays properly.
- **Audit Logs (`/audit-logs`) — PASS across all 4 viewports**:
  - `1440×900`: All 5 columns visible cleanly.
  - `1024×768`: All 5 columns visible cleanly with no wrapping or overflow.
  - `768×1024`: No whole-page horizontal overflow; table scrolls cleanly inside its own container with all 5 columns accessible.
  - `390×844`: No whole-page horizontal overflow; hamburger nav, filters, and card borders stay neatly inside 390px while table scrolls inside its container.

---

## 5. Test & Build Results

- **Frontend Tests (`npm --prefix frontend test`)**: **Passed** — 8/8 test files, 29/29 tests (including new assertions for `Submit for Approval` guidance, `Technical details` label, single `Purchase Request` heading, and `SKU-001` / `20 unit(s)` summary display).
- **Production Build (`npm --prefix frontend run build`)**: **Passed** — `tsc -b && vite build` completed in `1.21s` with 0 errors (`dist/assets/index-D6rcR-O1.js`, 433.99 kB).

---

## 6. Remaining Limitations (Deferred / Out of Scope for Batch A)

- Long `Reason` text in the Approvals 4-column summary grid truncates with an ellipsis at `1440×900` (full text visible via hover `title` or under `Technical details`).
- `Proposed Action` heading on `/copilot` still displays raw internal tool identifier (`sim.aut_22.create_ticket`) alongside manager-friendly wording (candidate for Batch B).
- Backend-seeded technical strings (Activity Builder `AUT-*`/`MON-*`/SQL pool descriptions, raw task/alert reason codes, and raw audit `event_type` keys) remain as logged in the acceptance report for future work.

