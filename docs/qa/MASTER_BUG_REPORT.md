# Autonomous AI Store Manager — Master Bug Report

**Date:** 2026-12-22  
**Consolidates:** `COPILOT_BUG_REPORT.md` (`COPILOT-BUG-001`–`012`), `UI_BUG_REPORT.md` (`UI-001`–`020`), and new campaign discoveries (`SYS-BUG-001`–`003`).

---

## 1. Open Confirmed Defects (Fix Queue)

### High / P1
| Bug ID | Feature / File | Summary | Status |
|---|---|---|---|
| **UI-001** | Overview (`OverviewPage.tsx`) | `Low Stock SKUs` reads wrong field (`available` vs `available_quantity`) and counts rows (`22`) instead of unique SKUs (max 20) | Fixed |
| **UI-002** | Copilot / Backend (`sim.aut_22`) | Historical persisted `service_tickets` check-constraint `IntegrityError` leaked raw SQL error to UI | Fixed |
| **UI-003** | Overview (`768×1024`) | Horizontal overflow & overlapping Pause buttons on tablet | Retest passed |
| **UI-004** | Layout Shell (`Sidebar.tsx`) | Fixed `w-64` sidebar breaks mobile layout and pushes `Sign out` off-screen | Retest passed |

### Medium / P2
| Bug ID | Feature / File | Summary | Status |
|---|---|---|---|
| **COPILOT-BUG-012** | `copilot_kpis.py` / `copilot_graph.py` | `compute_delivery_kpis()` compares PO expected delivery dates to host `datetime.now(UTC)` (`2026-12-22`) instead of simulated store clock (`2026-12-16`), causing `overdue_orders: 3` mismatch on unfiltered queries | Fixed |
| **SYS-BUG-003** | `docker-compose.yml` / `config.py` | Hardcoded fallback DB passwords and dev `JWT_SECRET_KEY` defaults present without production guardrails | Fixed (unit/YAML-verified; live Compose CLI BLOCKED) |
| **UI-005** | `TasksExecutionPage.tsx` | Reads non-existent `task.task_type` (dangling bullet) | Retest passed |
| **UI-006** | `TasksExecutionPage.tsx` | Reads non-existent `ticket.queue` instead of `ticket.assigned_queue` (blank Queue) | Retest passed |
| **UI-007–UI-009** | `ActivityBuilderPage.tsx` | Text clipping (`Key:`), DAG node clip (`condition_2`), missing fallback step selector | Retest passed |
| **UI-010–UI-013** | Monitoring / Users / Overview / Tasks | Silent monitoring mutation errors, enabled `Create Manager` with 0 stores, IST vs `(UTC)` clock label, `AUT-30` missing identifying metadata | Retest passed (`UI-011` unit-verified; live Admin session N/A) |

### Low / P3
| Bug ID | Feature / File | Summary | Status |
|---|---|---|---|
| **SYS-BUG-001** | `tests/integration/test_mcp_b5_governance.py:351` | `test_concurrent_health_updates_row_locked` lacks `pytest.skip` when `TEST_DATABASE_URL` is `None`, crashing with `ArgumentError` | Fixed (skip-verified; live DB run BLOCKED) |
| **SYS-BUG-002** | `backend/src/` (5 files) | `mypy backend/src` reports 26 strict `Literal`/type errors (`capability_registry_service.py`: 21, `monitoring_policy_service.py`: 2, `gemini.py`: 1, `autonomous_policy_service.py`: 1, `copilot_service.py`: 1) | Fixed |
| **UI-014–UI-020** | Common UI / Assets / A11y | Neutral grey badges, outdated `MON-01 to MON-05` copy, 404 `/favicon.ico`, raw UUID input for triggers, missing `<label>`/`id`/`name` a11y attributes, unconfirmed delete & missing MCP sync error handler | Retest passed (`UI-020` MCP sync error unit-verified) |

---

## 2. Closed / Fixed Copilot Defects

| Bug ID | Summary | Status |
|---|---|---|
| **COPILOT-BUG-001** | `sim.aut_30.escalate_task` verification checked invalid `status == "escalated"` instead of `escalation_level` & `escalated_at` | **Fixed (unit-verified)** |
| **COPILOT-BUG-002** | Historical revenue query misclassified as `out_of_domain` | **Closed (live-verified)** |
| **COPILOT-BUG-003** | Inventory KPI counted warehouse rows instead of distinct SKUs | **Closed (live-verified)** |
| **COPILOT-BUG-004** | Yesterday's sales KPI card spanned 2 days; `transaction_count` always `0` | **Closed (live-verified)** |
| **COPILOT-BUG-005** | Email blast received terse refusal instead of draft offer | **Closed (live-verified)** |
| **COPILOT-BUG-006** | UI exposed raw `Intent`, `Tools`, KPI JSON, and empty `{}` | **Closed (live-verified)** |
| **COPILOT-BUG-007** | `SafeMarkdown` lacked GFM pipe-table rendering | **Closed (live-verified)** |
| **COPILOT-BUG-008** | General best-practice intent & double-period (`..`) polish | **Closed (live-verified)** |
| **COPILOT-BUG-009** | Misleading `average_basket_value` (`$249.61`) from incomplete historical transaction counts | **Closed (live-verified)** |
| **COPILOT-BUG-010** | Filtered `overdue_only=True` PO query implied `0 open purchase orders` | **Closed (live-verified)** |
| **COPILOT-BUG-011** | Assumption-based query routed to `action` (skipping read tools) & missing simulated clock context | **Closed (live-verified)** |

---

## 3. Recommended Fix Order
1. **`COPILOT-BUG-012`** (pass store simulated clock as `reference_time` to `compute_delivery_kpis()`).
2. **`UI-001`, `UI-002`** (fix `OverviewPage` field mapping & sanitize historical/persisted error display).
3. **`UI-003`, `UI-004`** (responsive tablet/mobile shell fixes).
4. **`SYS-BUG-001`, `SYS-BUG-002`** (skip guard in `test_mcp_b5_governance.py` and clear 26 `mypy` errors across `backend/src`).
5. **`SYS-BUG-003`** (require explicit secrets in non-dev Compose/deployment profiles).
6. Remaining `UI-005`–`UI-020` polish items.

