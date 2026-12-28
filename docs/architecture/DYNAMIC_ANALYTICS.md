# Dynamic Analytics Architecture (Path B)

> **Status:** Implemented (Milestones 0–7 + RLS Stabilization `54c056b`)
> **Default Feature Flag:** `COPILOT_DYNAMIC_ANALYTICS_ENABLED=false` (opt-in per environment)
> **Database Role:** Dedicated `analytics_readonly` (`NOBYPASSRLS`, non-superuser, zero membership in `app_runtime`)

Dynamic Analytics enables the Conversational Copilot to answer novel analytical supermarket questions (category breakdowns, trends, rankings, multi-period comparisons, and unified sales+inventory analysis) **without ever allowing the LLM to write or execute raw SQL**.

---

## 1. End-to-End Execution Flow

```mermaid
flowchart TB
    Q["Manager / Admin Question"] --> Route["decide_copilot_route()<br/>copilot_routing_eligibility.py"]
    Route -->|"Action"| Action["propose_action_node<br/>(ActionProposal / HApproval)"]
    Route -->|"Guardrail / OOD"| Clarify["clarify_or_decline_node"]
    Route -->|"Direct internal / MCP match / flag off"| PathA["retrieve_or_analyze (Path A)"]
    Route -->|"Eligible novel analytics & flag=true"| Plan["LLM emits structured AnalyticsQueryPlan<br/>(extra='forbid', strict=True)"]

    Plan -->|"needs_clarification=true"| Ask["Return clarification question<br/>(no DB query)"]
    Plan -->|"Structured plan"| Val["validate_analytics_query_plan()<br/>Catalog, types, roles, simulated clock, min_group_size=5"]
    Val -->|"Invalid / unsupported"| Reject["Return plain-English rejection"]
    Val -->|"ValidatedAnalyticsQuery"| Compile["compile_analytics_query()<br/>+ compile_comparison_query() if requested"]

    Compile --> Ticket["AnalyticsService._run_ticketed_query()<br/>1. Issue 30s single-use ticket on app_db<br/>2. Record copilot.analytics_query audit event<br/>3. app_db.commit() + restore caller security_ctx"]
    Ticket --> Exec["Execute parameterized SELECT on analytics_readonly pool<br/>1. SET LOCAL statement_timeout & idle timeout<br/>2. claim_analytics_ticket() (single-use delete)<br/>3. SET LOCAL transaction_read_only = on"]

    Exec --> Post{"aggregation_only<br/>and 0 rows?"}
    Post -->|"Yes"| Supp["Return deterministic privacy-suppression message<br/>(skips synthesis LLM)"]
    Post -->|"No"| Comp["build_comparison_payload()<br/>Exact Decimal deltas & safe zero-denominator pct_change"]
    Comp --> Synth["LLM plain-English synthesis<br/>(inside <untrusted_data>)"]
    Synth --> Guard["enforce_verified_period_text()<br/>Prevents wrong years & discloses assumed periods"]
    Supp --> Out["Manager-facing answer + audit metadata"]
    Guard --> Out
```

---

## 2. Routing Precedence

`decide_copilot_route()` in `backend/src/app/services/copilot_routing_eligibility.py` evaluates requests deterministically on the server (the LLM cannot force Dynamic Analytics for actions):

1. Out-of-domain / excluded / clarification → `clarify_or_decline_node`
2. Explicit action requests → `propose_action_node`
3. Planning requests → `plan_node`
4. `COPILOT_DYNAMIC_ANALYTICS_ENABLED=false` → `retrieve_or_analyze` (Path A unchanged)
5. Parameter-aware active approved MCP tool match (e.g., `get_supplier_delivery_eta` requires a valid `SUP-xxx` code; `calculate_reorder_quantity` requires 3 numeric inputs) → `retrieve_or_analyze` (Path A)
6. Simple direct internal capability lookups (e.g., `"What were today's sales?"`, `"Show pending purchase orders"`) → `retrieve_or_analyze` (Path A)
7. Eligible novel analytical shapes (`compare`, `trend`, `top N`, `by category`, `by resolution status`, `group ... by`, `previous period`, `sales and inventory`, etc.) → `dynamic_analytics_node` (Path B)
8. Default fallback → `retrieve_or_analyze` (Path A)

---

## 3. Approved Semantic Catalog (`analytics_catalog.py`)

Migration `0019_copilot_analytics_views` adds 9 curated `security_invoker=true` views (16 total) plus the simulated-clock-aware `analytics.fn_sales_inventory_window(start_date, end_date)` function.

| Dataset Key | SQL Source | Mode | Notes |
|---|---|---|---|
| `daily_sales` | `analytics.v_daily_sales` | Standard | Sales revenue & quantity by SKU/category/date |
| `pos_transactions` | `analytics.v_pos_transactions` | Standard | POS transaction headers |
| `pos_transaction_items` | `analytics.v_pos_transaction_items` | Standard | Line-item POS sales |
| `inventory_health` | `analytics.v_inventory_health` | Standard | Warehouse-level backroom, shelf, reserved, available stock |
| `sku_catalog` | `analytics.v_sku_catalog` | Standard | SKU catalog reference |
| `sales_targets` | `analytics.v_sales_targets` | Standard | Daily sales targets |
| `stock_movements` | `analytics.v_stock_movements` | Standard | Inventory movement deltas |
| `purchase_orders` | `analytics.v_purchase_orders` | Standard | PO status, quantities, expected/received dates |
| `purchase_requisitions` | `analytics.v_purchase_requisitions` | Standard | Requisition status and quantities |
| `transfer_requests` | `analytics.v_transfer_requests` | Standard | Internal transfer requests (no requester IDs or free text) |
| `shift_coverage` | `analytics.v_shift_coverage` | Standard | Shift coverage by role/status/date |
| `shift_coverage_requirements` | `analytics.v_shift_coverage_requirements` | Standard | Required headcount per shift |
| `monitoring_findings` | `analytics.v_monitoring_findings` | Standard | MON finding counts by activity/severity/status |
| `operational_tasks` | `analytics.v_operational_tasks` | **Aggregation-only** | `count` only, max 3 filters, `min_group_size=5`, no assignee/title/description |
| `customer_complaints` | `analytics.v_customer_complaints` | **Aggregation-only** | `count` only, max 3 filters, `min_group_size=5`, no `status`, no customer name/text |
| `service_tickets` | `analytics.v_service_tickets` | **Aggregation-only** | `count` only, max 3 filters, `min_group_size=5`, no assignee/title/ref |
| `sales_inventory` | `analytics.fn_sales_inventory_window` | Pre-aggregated function | Joins multi-warehouse stock and sales without Cartesian fan-out; retains zero-sale SKUs |

---

## 4. Worked Example: Previous-Period Comparison

**Manager Question:** `"Compare the previous 7-day period with the last 7 days of sales."` (simulated store clock = `2026-12-16`)

1. **Validated Plan (`AnalyticsQueryPlan`):**
   - `dataset`: `"daily_sales"`
   - `dimensions`: `[]`
   - `metrics`: `[{"agg": "sum", "field": "total_amount", "alias": "total_sales"}, {"agg": "sum", "field": "quantity", "alias": "total_quantity"}]`
   - `date_range`: `{"date_field": "sale_date", "relative_period": "last_7_days"}` → resolved to `2026-12-10`–`2026-12-16`
   - `comparison`: `{"type": "previous_period"}` → resolved to `2026-12-03`–`2026-12-09`
2. **Compiled Parameterized SQL (two independent read-only queries):**
   - Current: `SELECT SUM(total_amount) AS total_sales, SUM(quantity) AS total_quantity FROM analytics.v_daily_sales WHERE sale_date >= :p_0 AND sale_date <= :p_1 LIMIT :lim` (`p_0=2026-12-10`, `p_1=2026-12-16`, `lim=11`)
   - Previous: same query with `p_0=2026-12-03`, `p_1=2026-12-09`, `lim=11`
3. **Deterministic Delta Calculation (`build_comparison_payload`):**
   - Uses `Decimal` arithmetic: `total_sales` `$241.63` vs `$593.54` (`delta="-351.91"`, `pct_change="-59.29"`), `total_quantity` `37` vs `46` (`delta="-9"`, `pct_change="-19.57"`).
   - Zero denominators safely return `pct_change: null`; empty/`NULL` previous periods set `previous_has_data: false`.
4. **Manager-Facing Answer:**
   - Verified period header (`Reporting period: December 10, 2026 to December 16, 2026 (compared with December 3, 2026 to December 9, 2026).`) + plain-English summary with exact dollars, units, and percentages. No raw SQL, dataset keys, or internal UUIDs are exposed.

---

## 5. Security, Privacy & Reliability Guarantees

- **No raw SQL from LLM:** `AnalyticsService.execute_compiled_query()` accepts only `CompiledAnalyticsQuery` instances (rejecting raw strings with `TypeError`).
- **Role separation & RLS:** Analytics runs on a dedicated pooled `analytics_readonly` engine (`NOBYPASSRLS`, non-superuser, `NOINHERIT`, zero membership in `app_runtime`). All views use `security_invoker=true`.
- **Single-use tickets & audit logging:** Each query issues a 30-second hashed ticket on `app_db`, records a `copilot.analytics_query` audit event, commits, and **immediately restores the caller's transaction-scoped `security_ctx`** (`54c056b`) so subsequent `app_db` writes (e.g., `conversation_messages`) succeed under `FORCE ROW LEVEL SECURITY`. Failed queries still commit ticket deletion so tickets cannot be replayed.
- **Privacy suppression:** `operational_tasks`, `customer_complaints`, and `service_tickets` enforce `HAVING COUNT(*) >= :min_group_size` (`>= 5` in production). Empty suppressed results skip the synthesis LLM and return a deterministic message stating smaller groups are hidden for privacy.
- **Path A PII & UUID hygiene:** `sim.task_desk.list_complaints` strips `customer_name` and `description` before entering the LLM or `evidence` while preserving `copilot.injection_suspected` audit logging via safe signal labels. `sim.erp.list_purchase_orders` enriches store-scoped `sku_code`/`sku_name`/`supplier_code`/`supplier_name` and strips internal UUIDs.
- **Bounded Gemini retries:** `GeminiLLMProvider` honors `Retry-After` / `retryDelay` on HTTP `429` capped at `10.0s`, with bounded exponential backoff and at most `2` retries (`3` total calls). Non-retryable `400`/schema errors fail immediately, and completed DB queries are never re-executed on synthesis failure.

---

## 6. Configuration

| Variable | Default | Purpose |
|---|---|---|
| `COPILOT_DYNAMIC_ANALYTICS_ENABLED` | `false` | Enables Path B Dynamic Analytics when `true` |
| `ANALYTICS_DATABASE_URL` | `None` (required when enabled / in `production`) | Dedicated `analytics_readonly` PostgreSQL URL (no fallback to `DATABASE_URL`) |
| `ANALYTICS_MIN_GROUP_SIZE` | `5` (floor of `5` enforced in `production`) | Minimum group size for aggregation-only datasets |
| `ANALYTICS_STATEMENT_TIMEOUT_MS` | `5000` | Per-query `statement_timeout` (`500`–`30000` ms) |
| `ANALYTICS_POOL_SIZE` / `ANALYTICS_MAX_OVERFLOW` | `3` / `2` | Isolated analytics engine pool bounds |

---

## 7. Known Scope Boundaries

- **Not supported by design:** Arbitrary SQL, write queries via analytics, individual customer/employee PII queries, complaint `status` (not present in `v_customer_complaints`).
- **Gemini phrasing note:** Queries combining inventory and sales work most reliably when phrased `"Show combined inventory and sales performance by category over the last 30 days."`
- **Free-tier RPM pacing:** Space live demo prompts by ~5 seconds to stay within Gemini free-tier rate limits.

