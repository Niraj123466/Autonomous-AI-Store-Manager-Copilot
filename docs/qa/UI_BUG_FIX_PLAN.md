# UI Bug Fix Implementation Plan

**Source Report:** [UI_BUG_REPORT.md](file:///Users/nirajvaijinathmore/Desktop/autonomous-store-manager/docs/qa/UI_BUG_REPORT.md)  
**Goal:** Fix all 20 confirmed defects (`UI-001`–`UI-020`) safely in small, isolated phases without altering database schemas, API contracts, RBAC, or existing working workflows.

---

## Non-Regression Guardrails
1. **No database schema or migration changes** required.
2. **Additive/backward-compatible TypeScript fixes only** — keep existing API endpoint paths and response formats untouched.
3. **Preserve existing RBAC, cross-tenant isolation, and approval gating** (`ConfirmModal`, `canPublish`, `adminOnly` routes).
4. **Run targeted verification after every phase**:
   - Frontend: `npm test && npx tsc --noEmit && npm run build`
   - Backend (Phase 1 only): `.venv/bin/pytest tests/unit -v` and `.venv/bin/ruff check`
   - Live browser spot-check at `1440×900`, `1280×800`, `768×1024`, and `390×844`.

---

## Phase 1 — High-Severity Data Integrity & Security Fixes (P1)

| Bug ID | File(s) | Minimal Safe Change | Risk |
|---|---|---|---|
| **UI-001** | `frontend/src/types/api.ts`, `frontend/src/pages/OverviewPage.tsx` (L127) | Update `InventoryBalanceOut` to match backend (`available_quantity`, `on_hand_quantity`) while keeping optional fallback. Compute low-stock count using distinct `sku_id` values (`new Set(items.filter(i => i.shelf_quantity <= 2 \|\| (i.available_quantity ?? i.available) <= 5).map(i => i.sku_id)).size`). | Low — pure read-side calculation |
| **UI-002** | `backend/src/app/services/copilot_service.py` (L716) | Replace raw `f"{type(exc).__name__}: {str(exc)[:200]}"` persisted to `refreshed.decision_reason` with a sanitized user-facing message (e.g., `"Execution encountered an unexpected error and requires manual reconciliation."`) while logging full exception details server-side via structured logger (`logger.exception(...)`). Verify `sim.aut_22.create_ticket` validation in `copilot_tool_executor.py` (already normalizes `priority`) covers all paths. | Low — preserves `reconciliation_required` state machine |

---

## Phase 2 — Responsive Layout & Shell Fixes (P1)

| Bug ID | File(s) | Minimal Safe Change | Risk |
|---|---|---|---|
| **UI-003** | `frontend/src/pages/OverviewPage.tsx`, `frontend/src/components/layout/Header.tsx` | Change the two control cards (`AUTONOMOUS EXECUTION` / `PROACTIVE MONITORING`) from `flex items-center justify-between` to `flex flex-wrap items-center justify-between gap-3` and add `shrink-0` / `whitespace-nowrap` on action buttons and `Header` user/sign-out controls so buttons never overflow or overlap at `768×1024`. | Low — CSS-only |
| **UI-004** | `frontend/src/components/layout/AppShell.tsx`, `frontend/src/components/layout/Sidebar.tsx`, `frontend/src/components/layout/Header.tsx` | Keep `Sidebar` permanently visible on `md:` (`>= 768px`) as today, and collapse it into a slide-over drawer toggled by a hamburger button in `Header` below `md:` (`< 768px`). Close drawer on navigation. | Low-Med — zero desktop change |

---

## Phase 3 — Medium-Severity Functional & Field-Mismatch Fixes (P2)

| Bug ID | File(s) | Minimal Safe Change | Risk |
|---|---|---|---|
| **UI-005** | `frontend/src/types/api.ts`, `frontend/src/pages/TasksExecutionPage.tsx` (L253) | Add optional `task_ref?: string` to `OperationalTaskOut` and render `[task.task_ref \|\| task.task_type, `Escalation level: ${task.escalation_level}`, task.due_at ? `Due: ${task.due_at}` : null].filter(Boolean).join(" • ")` to eliminate the dangling leading bullet. | Low |
| **UI-006** | `frontend/src/types/api.ts`, `frontend/src/pages/TasksExecutionPage.tsx` (L277) | Add `assigned_queue?: string` to `ServiceTicketOut` and display `ticket.assigned_queue ?? ticket.queue ?? "—"`. | Low |
| **UI-007** | `frontend/src/pages/ActivityBuilderPage.tsx` | Give the `Key:` `<input id="wf-key-input">` a flexible width (`w-56 min-w-0 sm:w-64`) so `custom_store_workflow` displays without clipping at `1440×900`. | Low — CSS-only |
| **UI-008** | `frontend/src/pages/ActivityBuilderPage.tsx` | Adjust 3-pane grid proportions (e.g., `lg:col-span-3` palette, `lg:col-span-6` canvas, `lg:col-span-3` inspector) or tighten node width/horizontal spacing slightly (`w-44`, `col * 204`) so 2 connected nodes fit cleanly inside the canvas at `1440×900` without right-edge clipping. | Low — CSS-only |
| **UI-009** | `frontend/src/pages/ActivityBuilderPage.tsx` | When `selectedStep.on_failure === "fallback"`, render a **Fallback Step** `<select>` listing the other step keys in `steps` (bound to `selectedStep.fallback_step_key`). Clear `fallback_step_key` when switching away from `"fallback"`. | Low — matches existing workflow JSON spec |
| **UI-010** | `frontend/src/pages/MonitoringPage.tsx` | Add `actionError` state + `onError` handlers on `runMutation` and `findingActionMutation` rendering `<ErrorBanner message={actionError} />`, cleared on next success. | Low |
| **UI-011** | `frontend/src/pages/UserManagementPage.tsx`, `frontend/src/components/layout/Header.tsx` | In `Header.tsx`, show a disabled `<option value="">No stores available</option>` when `stores.length === 0`. In `UserManagementPage.tsx`, disable `Create Manager` when `stores.length === 0` (with helper note) and switch the form grid from `md:grid-cols-5` to `lg:grid-cols-5 sm:grid-cols-2` so email placeholder never clips. | Low |
| **UI-012** | `frontend/src/pages/OverviewPage.tsx` | Display the simulated clock cleanly using the timestamp's own offset or `new Date(clock.current_sim_time).toLocaleString(...)` without hardcoding/mismatched `(${activeStore.timezone})` next to an offset ISO string. | Low |
| **UI-013** | `frontend/src/pages/TasksExecutionPage.tsx` | On each Execution Job card, display short job ID (`job.id.slice(0, 8)`), target reference (from `linked_task_id` / `linked_ticket_id` / `payload_json`), and formatted `created_at` timestamp so `AUT-30` jobs are distinguishable. | Low |

---

## Phase 4 — Low-Severity Polish, Accessibility & Safety Fixes (P3)

| Bug ID | File(s) | Minimal Safe Change | Risk |
|---|---|---|---|
| **UI-014** | `frontend/src/components/common/StatusBadge.tsx` | Normalize label (`normalized.replace(/^exec:\s*/, "")`), map `"success"` → `"green"`, and `"failure"` → `"red"` (leaving all existing mappings intact). | Low |
| **UI-015** | `frontend/src/pages/OverviewPage.tsx`, `frontend/src/pages/MonitoringPage.tsx` | Update copy from `MON-01 to MON-05` / `MON-01 through MON-05` to `MON-01, 05, 07, 09, 10`. | Trivial |
| **UI-016** | `frontend/index.html` (and optional `frontend/public/favicon.svg`) | Add a minimal inline SVG `<link rel="icon" ...>` referencing the indigo Store icon so browsers stop requesting `/favicon.ico` and hitting 404. | Trivial |
| **UI-017** | `frontend/src/components/common/SafeMarkdown.tsx`, backend KPI helper (verify) | Support markdown horizontal rule lines (`/^[-*_]{3,}$/`) rendering `<hr className="my-2 border-slate-200" />`. Separately audit Copilot sales KPI aggregation so `evidence.kpis.sales.total_sales` matches the POS daily summary rows returned to the LLM. | Low |
| **UI-018** | `frontend/src/components/workflows/TriggerManagementPanel.tsx` | Keep raw UUID input fallback for compatibility, and (optionally, if a read endpoint exists) offer a dropdown of known `activity_definitions`. Do **not** add trigger editing UI (explicitly out of scope / API-only). | Low |
| **UI-019** | `frontend/src/pages/MonitoringPage.tsx`, `frontend/src/pages/ActivityBuilderPage.tsx`, `frontend/src/pages/UserManagementPage.tsx` | Add `role="button"`, `tabIndex={0}`, and `onKeyDown` (Enter/Space) to finding cards; add `htmlFor`/`id` or `aria-label` to unlabeled inputs in Step Configuration, Monitoring note input, and User Management form. | Low |
| **UI-020** | `frontend/src/pages/CopilotPage.tsx`, `frontend/src/pages/McpGovernancePage.tsx` | Wire the existing `ConfirmModal` before executing `deleteMutation` in `CopilotPage` (and disable `+` while creating). Add `onError` handler on `syncMutation` in `McpGovernancePage` to show `ErrorBanner`. | Low |

---

## Execution Order & Verification Checklist
1. **Phase 1** (`UI-001`, `UI-002`) → run backend unit tests + frontend tests + build.
2. **Phase 2** (`UI-003`, `UI-004`) → verify `1440×900`, `1280×800`, `768×1024`, `390×844` screenshots.
3. **Phase 3** (`UI-005`–`UI-013`) → verify `/tasks`, `/activity-builder`, `/monitoring`, `/users`, `/` in browser.
4. **Phase 4** (`UI-014`–`UI-020`) → run full `npm test && npx tsc --noEmit && npm run build`, re-check console for zero 404s, and re-run affected QA checks.
5. **No existing working tests should break**; add focused unit tests only for new logic (`UI-001` distinct SKU count, `UI-002` sanitized `decision_reason`, `UI-014` `StatusBadge`, `UI-017` `SafeMarkdown` `<hr>`).

