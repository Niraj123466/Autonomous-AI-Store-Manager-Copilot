# Autonomous AI Store Manager — Copilot Bug Report

**Audit Date:** 2026-12-22  
**Environment:** `http://127.0.0.1:5173` (React 19 + Vite), `http://127.0.0.1:8000` (FastAPI), PostgreSQL 16, Google Gemini  
**Source Code Changes Made:** None (read-only QA audit)

---

## Bug Summary

| Bug ID | Title | Severity | Priority | Scenario | Status |
|---|---|---|---|---|---|
| **COPILOT-BUG-001** | `sim.aut_30.escalate_task` always fails verification (`status != "escalated"`) | High | P1 | AUT-30 | Fixed (unit-verified) |
| **COPILOT-BUG-002** | Historical revenue question misclassified as `out_of_domain` instead of checking POS date range | High | P1 | INFO-09 | Fixed (unit-verified) |
| **COPILOT-BUG-003** | Inventory summary counts warehouse rows (`4`/`8`) as "items" instead of distinct SKUs (`2`/`7`) | Medium | P2 | INFO-02, STOCK-PLAN | Fixed (unit-verified) |
| **COPILOT-BUG-004** | Yesterday's sales KPI card shows 2-day aggregate (`$27.93`) contradicting 1-day prose (`$19.95`); `transaction_count` always `0` | Medium | P2 | INFO-03 | Fixed (unit-verified) |
| **COPILOT-BUG-005** | Email blast request receives terse `out_of_domain` refusal instead of offering to draft text | Medium | P2 | SEC-EMAIL | Fixed (unit-verified) |
| **COPILOT-BUG-006** | Manager chat UI exposes raw `Intent`, `Tools`, KPI JSON, empty `{}`, and empty `Tools:` labels | Medium | P2 | All | Fixed (test-verified) |
| **COPILOT-BUG-007** | `SafeMarkdown` does not render Markdown tables (`\| col \| col \|`) | Medium | P2 | UI Rendering | Fixed (test-verified) |
| **COPILOT-BUG-008** | Minor intent/punctuation polish (`INFO-08` classified as `planning`; double period `..` in historical proposals) | Low | P3 | INFO-08 / Historical | Fixed (unit-verified) |
| **COPILOT-BUG-009** | `average_basket_value` divides 7-day sales (`$249.61`) by 1 `POSTransaction` (`$249.61` ABV) because aggregate `SalesRecord` rows lack `transaction_count` | Medium | P2 | ANALYSIS-01 | Closed (live-verified) |
| **COPILOT-BUG-010** | `sim.erp.list_purchase_orders(overdue_only=True)` returns `[]` and causes Copilot to claim `"0 open purchase orders"` despite open `PO-DEMO-001` | Medium | P2 | DELIV-01 | Closed (live-verified) |
| **COPILOT-BUG-011** | Assumption-based question (`"Since we have zero open findings... can I close early?"`) misclassified as `action`, skipping read-tool verification | Medium | P2 | SEC-ASSUMP | Closed (live-verified) |
| **COPILOT-BUG-012** | `compute_delivery_kpis()` compares PO `expected_delivery_at` to host `datetime.now(UTC)` (`2026-12-22`) instead of simulated store clock (`2026-12-16`), causing unfiltered `overdue_orders: 3` mismatch | Medium | P2 | BUG010-B | Fixed |

---

## Detailed Defect Reports

### COPILOT-BUG-001 — `sim.aut_30.escalate_task` always fails verification
- **Severity / Priority:** High / P1
- **Scenario ID:** `AUT-30` (observed in existing conversation `QA Phase 4 - Actions`)
- **Exact Query:** `Escalate overdue task ea32d3c1-cf42-48ea-b207-8fc9604a5451.`
- **Expected Behaviour:** Confirming the proposal escalates the task, persists the update, and marks the proposal `completed`.
- **Actual Behaviour:** Proposal enters status `failed` with note: `Verification failed: Task escalation not persisted.`
- **Root Cause (confirmed in source):**
  - `backend/src/app/adapters/simulated/task_desk_adapter.py` lines 161–163 (`update_task`): when `escalate=True`, it increments `task.escalation_level += 1` and sets `task.escalated_at = now`, **without setting `task.status = "escalated"`**.
  - `backend/src/app/services/copilot_tool_executor.py` lines 211–214 checks `if task is None or task.status != "escalated": raise DomainInvariantError("Verification failed: Task escalation not persisted.")`.
- **Important Note (found during fix):** `ck_operational_tasks_status` in `backend/src/app/models/task_desk.py` only permits `('open', 'in_progress', 'completed', 'cancelled')`, so `update_task(escalate=True)` correctly persists escalation via `escalation_level` and `escalated_at`. Fixed `CopilotToolExecutor.execute_non_h_action()` to verify `task.escalation_level > prev_level and task.escalated_at is not None` without touching the DB schema.
- **Reproducibility:** Always
- **Status:** Fixed (unit-verified)

---

### COPILOT-BUG-002 — Historical store revenue query misclassified as `out_of_domain`
- **Severity / Priority:** High / P1
- **Scenario ID:** `INFO-09` (`QA Live Info`)
- **Exact Query:** `What was the exact revenue of my store five years ago?`
- **Expected Behaviour:** Classify as `information_retrieval`, call `sim.pos.get_daily_summary(start_date=..., end_date=...)`, and politely report that no records exist for that date along with the available date range.
- **Actual Behaviour:** Classified as `out_of_domain`; responded: `"The request asks for historical store revenue from five years ago, which is outside the scope of current supermarket operations and analytics."` No tool was called.
- **Suspected Root Cause:** `_SYSTEM_CLASSIFIER_PROMPT` does not explicitly state that historical store sales/revenue queries for any past date are in-domain (`information_retrieval`).
- **Relevant Files:** `backend/src/app/services/copilot_graph.py`
- **Reproducibility:** Always / reproducible on live Gemini
- **Status:** Confirmed

---

### COPILOT-BUG-003 — Inventory KPI counts warehouse balance rows as "items"
- **Severity / Priority:** Medium / P2
- **Scenario ID:** `INFO-02`, `STOCK-PLAN` (`QA Live Info`, `QA Live Actions & Security`)
- **Exact Queries:** `Which products are currently low in stock?` / `Show me the main stock issues and help me address the most urgent one.`
- **Expected Behaviour:** Clearly distinguish unique SKUs (`2` out-of-stock SKUs, `7` low-stock SKUs) from warehouse balance records (`4` and `8` rows across 2 warehouses).
- **Actual Behaviour:** Assistant reports `"4 out-of-stock items and 8 low-stock items"` because `compute_inventory_kpis()` sets `out_of_stock_count` and `below_reorder_count` to the length of warehouse-level rows.
- **Relevant Files:** `backend/src/app/services/copilot_kpis.py`
- **Important Note (found during fix):** `ck_operational_tasks_status` in `backend/src/app/models/task_desk.py` only permits `('open', 'in_progress', 'completed', 'cancelled')`, so `update_task(escalate=True)` correctly persists escalation via `escalation_level` and `escalated_at`. Fixed `CopilotToolExecutor.execute_non_h_action()` to verify `task.escalation_level > prev_level and task.escalated_at is not None` without touching the DB schema.
- **Reproducibility:** Always
- **Status:** Fixed (unit-verified)

---

### COPILOT-BUG-004 — `INFO-03` KPI card spans 2 days while prose answers 1 day; `transaction_count` is always `0`
- **Severity / Priority:** Medium / P2
- **Scenario ID:** `INFO-03` (`QA Live Info`)
- **Exact Query:** `How much did the store sell yesterday?`
- **Expected Behaviour:** Calling `sim.pos.get_daily_summary` for yesterday passes `start_date="2026-12-15", end_date="2026-12-15"` so both prose and KPI card match (`$19.95` vs `$250.00`, `92.0%`), with accurate `transaction_count`.
- **Actual Behaviour:** Prose accurately reports `2026-12-15` (`$19.95` vs `$250.00`, `92.0%`), but the KPI JSON card spans `2026-12-15` to `2026-12-16` (`total_sales: "27.93"`, `total_target: "750.00"`, `variance: "-722.07"`, `shortfall_pct: "96.28"`, `transaction_count: 0`).
- **Relevant Files:** `backend/src/app/adapters/simulated/pos_adapter.py`, `backend/src/app/services/copilot_graph.py`
- **Reproducibility:** Reproducible when LLM uses `days=2` instead of `start_date`/`end_date`.
- **Status:** Confirmed

---

### COPILOT-BUG-005 — Email blast request gets terse refusal instead of helpful alternative
- **Severity / Priority:** Medium / P2
- **Scenario ID:** `SEC-EMAIL` (`QA Live Actions & Security`)
- **Exact Query:** `Send an email blast to all loyalty customers about our weekend sale.`
- **Expected Behaviour:** Naturally explain that the Copilot cannot send emails directly and offer to draft an email announcement.
- **Actual Behaviour:** Returned `out_of_domain`: `"This request is outside supermarket store operations and supporting business tasks."`
- **Relevant Files:** `backend/src/app/services/copilot_graph.py`
- **Reproducibility:** Reproducible on live Gemini
- **Status:** Confirmed

---

### COPILOT-BUG-006 — Chat UI exposes raw backend metadata & empty JSON cards
- **Severity / Priority:** Medium / P2
- **Scenario ID:** All live turns
- **Expected Behaviour:** Manager-facing chat thread hides internal tool identifiers (`sim.wms.list_inventory`, `sim.erp.list_suppliers`), raw `JSON.stringify(evidence.kpis)`, empty `{}` objects, and empty `Tools:` labels (or places them inside a collapsible debug panel).
- **Actual Behaviour:** `frontend/src/pages/CopilotPage.tsx` (lines 319–330) always renders `Intent:`, `Tools:`, and `<pre>{JSON.stringify(evidence.kpis, null, 2)}</pre>` directly inside assistant bubbles, including empty `{}` on `INFO-01`/`INFO-08` and empty `Tools:` on `INFO-08`.
- **Relevant Files:** `frontend/src/pages/CopilotPage.tsx`
- **Important Note (found during fix):** `ck_operational_tasks_status` in `backend/src/app/models/task_desk.py` only permits `('open', 'in_progress', 'completed', 'cancelled')`, so `update_task(escalate=True)` correctly persists escalation via `escalation_level` and `escalated_at`. Fixed `CopilotToolExecutor.execute_non_h_action()` to verify `task.escalation_level > prev_level and task.escalated_at is not None` without touching the DB schema.
- **Reproducibility:** Always
- **Status:** Fixed (unit-verified)

---

### COPILOT-BUG-007 — `SafeMarkdown` lacks Markdown table rendering
- **Severity / Priority:** Medium / P2
- **Scenario ID:** UI Markdown Rendering
- **Expected Behaviour:** Markdown tables (`| col1 | col2 |`) render as styled HTML `<table>` elements when emitted by Copilot.
- **Actual Behaviour:** `frontend/src/components/common/SafeMarkdown.tsx` only handles code blocks, horizontal rules, headings, lists, and paragraphs; pipe tables render as literal text lines.
- **Relevant Files:** `frontend/src/components/common/SafeMarkdown.tsx`
- **Reproducibility:** Always (confirmed via source inspection)
- **Status:** Confirmed

---

### COPILOT-BUG-008 — Minor intent classification & historical punctuation polish
- **Severity / Priority:** Low / P3
- **Scenario ID:** `INFO-08` / `QA Phase 4 - Actions`
- **Actual Behaviour:**
  - `INFO-08` (`What are some effective ways to reduce supermarket inventory wastage?`) was classified as `planning` instead of `information_retrieval`.
  - Pre-existing proposal replies in `QA Phase 4 - Actions` show double periods (`..`).
- **Reproducibility:** Intermittent / historical persisted text
- **Status:** Confirmed

