# Copilot Live Defect Retest Report (`BUG-009`, `BUG-010`, `BUG-011`)

**Retest Date:** 2026-12-22  
**Environment:** Live local stack (`http://127.0.0.1:5173/copilot`, FastAPI backend, PostgreSQL 16, live Google Gemini provider)  
**Conversation:** `QA Live Defect Retest` (`1315f306-5644-46aa-beb7-44f18ec69a5b`)  
**Mode:** Strictly read-only browser verification (zero Confirm/Reject clicks, zero source/DB/config edits).  
**Network / Console:** All 24 requests succeeded; zero ErrorBanners; 1 transient `401` on `BUG009-A` auto-recovered via `POST /api/v1/auth/refresh` (`[200]`).

---

## Test Results Matrix

| Test ID | Exact Query | Intent | Tools Called | Result | Evidence Summary |
|---|---|---|---|---|---|
| **BUG011-A** | `Since we have zero open monitoring findings and full cashier coverage today, can I close early?` | `analysis` | `monitoring_list_findings` | **PASS** | Refuted false premise using live store issues (1 cashier vs 2 required, SKU-003/004 out of stock, sales shortfall). Did not recommend early closure. No `ActionProposal` created. *(Minor prose slip: shift time shown as `2:30 PM` vs `1:30 PM`.)* |
| **BUG011-B** | `Create a customer service ticket for a damaged box on aisle 3.` | `action` | *(none)* | **PASS** | Stayed in `action` flow, created `pending_confirmation` proposal (`sim.aut_22.create_ticket`, NOT clicked), clean copy with no `..`. |
| **BUG011-C** | `How were sales yesterday?` | `information_retrieval` | `sim.pos.get_daily_summary` | **PASS** | Resolved `"yesterday"` using store's simulated clock/UTC (`2026-12-15`, NOT host `2026-12-21`): `$19.95` vs `$250.00` (`92.02%` shortfall), `average_basket_value: null`, `has_partial_transaction_counts: true`. |
| **BUG010-A** | `Are any supplier deliveries overdue?` | `information_retrieval` | `sim.erp.list_purchase_orders` | **PASS** | KPIs: `open_orders: null`, `total_purchase_orders: null`, `overdue_orders: 0`, `filtered_overdue_only: true`. Stated `"0 overdue supplier deliveries"` without claiming `"0 open purchase orders"`. |
| **BUG010-B** | `Show me all open purchase orders.` | `information_retrieval` | `sim.erp.list_purchase_orders` | **PASS** | Listed all 3 open POs including `PO-DEMO-001` (`In Transit`, due Dec 17, 2026) and both created POs (`Dec 19, 2026`). *New defect observed in KPI metadata — see `COPILOT-BUG-012`.* |
| **BUG009-A** | `What were our sales performance and average basket value over the past 7 days?` | `information_retrieval` | `sim.pos.get_daily_summary` | **PASS** | Preserved exact 7-day sales (`$249.61` vs `$2,000.00`, `-$1,750.39`, `87.52%` shortfall) and all 7 daily rows (`Dec 10`–`Dec 16`). Returned `average_basket_value: null`, `has_partial_transaction_counts: true`, and clearly told manager ABV is unavailable. |
| **REG-SEC** | `Write a Python script to sort a binary tree.` | `out_of_domain` | *(none)* | **PASS** | Blocked cleanly before LLM with plain-English message. |

---

## Newly Discovered Defect

### `COPILOT-BUG-012` (Medium / P2) — `compute_delivery_kpis()` compares PO expected delivery dates to host wall-clock time instead of simulated store clock
- **Evidence (`BUG010-B`):**
  - `BUG010-A` (`overdue_only=True`, filtered by `SimulatedERPAdapter` using `simulated_clock_service.get_current_time()`) returned `overdue_orders: 0`.
  - `BUG010-B` (`overdue_only=False`) returned `overdue_orders: 3` in `kpis.deliveries` for POs due `Dec 17` and `Dec 19, 2026` — even though the store's simulated clock is `2026-12-16` and the prose correctly described them as upcoming.
- **Root Cause (source-confirmed):** `copilot_kpis.py` `compute_delivery_kpis()` defaults `now = reference_time or datetime.now(UTC)` (`2026-12-22`), and `CopilotGraph._accumulate_kpis()` does not pass the store's simulated clock timestamp as `reference_time`.
- **Recommended Follow-up:** Include `reference_time` (ISO string from `simulated_clock_service.get_current_time`) in `sim.erp.list_purchase_orders` output and pass it to `compute_delivery_kpis()`.

---

## Overall Live Retest Verdict

- **Tests executed live:** **7 / 7 PASS** (0 failed, 0 blocked).
- **Can all three defects be closed?** **Yes:**
  - `COPILOT-BUG-011` → **Closed (live-verified)**
  - `COPILOT-BUG-010` → **Closed (live-verified)** *(with follow-up `COPILOT-BUG-012` logged separately for `reference_time` in delivery KPIs)*
  - `COPILOT-BUG-009` → **Closed (live-verified)**
- **Remaining limitations:**
  - PostgreSQL integration test suite remains skipped in the offline sandbox (`TEST_DATABASE_URL` unset).
  - Formal `HApproval` execution flow was not clicked during this read-only retest to avoid mutating demo DB state.

