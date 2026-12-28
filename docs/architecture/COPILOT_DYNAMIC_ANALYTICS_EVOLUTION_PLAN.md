# Safe Evolution of the Autonomous AI Store Manager Copilot — Architecture Assessment & Implementation Plan

> **Document Status**: Environment & Policy Readiness Audit Complete (Blocked for live Milestone 1 analytics integration tests pending env vars; Ready to investigate/implement Milestone 4 independently). No source code, schema, role, seed, policy, MCP, MON, AUT, or prompt changes applied.  
> **Scope**: Conversational Copilot evolution only. **Excludes** any Activity Builder, new workflow builder, replacement of existing deterministic monitoring (MON) or autonomous execution (AUT) engines, arbitrary LLM-generated database writes, unrestricted raw SQL execution, and breaking changes to existing Copilot API contracts.  
> **Target Path**: `docs/architecture/COPILOT_DYNAMIC_ANALYTICS_EVOLUTION_PLAN.md`  
> **Verification Basis**: Direct inspection of repository source code, SQLAlchemy ORM models, Alembic migrations `0001`–`0018`, SQL provisioning scripts, and unit/integration tests.

---

## Change Summary (Revision 3)

1. **Parameter-Aware MCP Routing (Section 9.2)**: Extended the deterministic routing eligibility gate to inspect MCP `inputSchema` / required parameters before selecting an MCP capability. Keyword matches alone never trigger a tool call (e.g., general pending POs stay on `sim.erp.list_purchase_orders`; `get_supplier_delivery_eta` requires a valid `supplier_code`; missing required parameters fall back to an internal capability or clarification).
2. **Strong Aggregation-Only Enforcement (Sections 6.2, 8.2, 13.2)**: Defined explicit allowed grouping dimensions, blocked ID/reference/exact-timestamp grouping and single-record extraction filters, added configurable minimum aggregate group size (`analytics_min_group_size`, applied via `HAVING COUNT(*) >= :min_group_size`), and added tests proving metrics cannot bypass aggregation-only rules on `v_customer_complaints`, `v_service_tickets`, and `v_operational_tasks`.
3. **Combined Sales & Inventory Analysis (Section 8.2 & Milestone 1)**: Added curated `analytics.v_sales_inventory` view at `store_id × sku_id` grain using pre-aggregated CTEs/subqueries for inventory balances and sales totals (preventing join fan-out double counting), with `WITH (security_invoker = true)` and `FORCE RLS`—no arbitrary LLM-generated joins.
4. **Administrator Scope Selection (Sections 6.3 & 8.1)**: Specified exact trusted scope resolution for Administrators (`Conversation.store_id` from server DB state, never `AnalyticsQueryPlan`). Missing or ambiguous scope on an org-level Admin conversation triggers clarification rather than silently broadening to `org_wide=True`.
5. **Clarification Schema (Sections 6.1 & 6.2)**: Made `AnalyticsQueryPlan.dataset` optional (`str | None = None`) with a strict model validator so `needs_clarification=True` requires no fabricated dataset and always executes zero DB queries.
6. **Internal Capability Routing Regression Tests (Section 13.1)**: Added explicit Path A precedence tests for all existing internal read tools (`sim.pos.*`, `sim.wms.*`, `sim.erp.*`, `sim.hr.*`, `sim.task_desk.*`, `monitoring_*`) alongside the 5 active local MCP tools with `COPILOT_DYNAMIC_ANALYTICS_ENABLED=true`.

---

## Change Summary (Revision 2)

1. **Deterministic Capability Routing (Section 9)**: Replaced LLM-only `use_dynamic_analytics` precedence with a **server-side deterministic routing eligibility gate** (`route_eligibility.py` / helper method inside `CopilotGraph`). Explicit rules guarantee active approved MCP tools, existing internal read tools, and supported action requests keep precedence. Clarified that Path B is a **fallback / explicitly eligible route** only when existing Path A / MCP tools do not cover the question. Added explicit MCP precedence regression tests for all 5 local read-only MCP tools.
2. **Dataset Authorization, Privacy & Column-Level Grants (Section 8.2)**: Added a complete per-view classification matrix for **all 9 proposed new views plus the `v_inventory_health` extension** using exact verified ORM columns. Explicitly excluded PII/freeform text/user IDs (e.g., `customer_name`, `description`, `notes`, `contact_email`, `requested_by_user_id`, `assigned_employee_id`, `employees` table rows), documented Manager vs. Administrator access, aggregation-only guidance, and exact underlying base-table `SELECT` grants required for `analytics_readonly` under `FORCE RLS` + `security_invoker = true`.
3. **Strict `AnalyticsQueryPlan` Validation (Section 6.1 & 6.3)**: Upgraded Pydantic v2 models to `ConfigDict(extra="forbid", strict=True)` with exact rules for dates, operators, value types, aggregations, aliases, comparison periods, list lengths, date-range caps, identifier sourcing from the semantic catalog, bound parameters only, and **simulated store clock** resolution for all relative periods.
4. **PolicyEngine & HApproval Remediation (Section 7 & Milestone 4)**: Separated the verified Copilot proposal governance gap as a distinct security remediation milestone. Specified the full `PolicyEngine.evaluate_and_log()` + cryptographic binding lifecycle for both immediate (A-type) and H-approval actions, with explicit tests for `DENY`, `REQUIRE_APPROVAL`, `ALLOW`, `ALLOW_WITH_CONSTRAINTS`, and modified argument hashes. Clarified it can run independently after Milestone 0 and **must** complete before expanding reliance on Copilot-originated action execution.
5. **Rollout & Performance Expectations (Sections 10, 14, 15, 16)**: Clarified that changing `COPILOT_DYNAMIC_ANALYTICS_ENABLED` via environment variable may require an application restart to take effect. Separated **DB query execution latency** from **end-to-end Copilot response latency** and removed premature hardcoded latency targets pending measured baseline.
6. **Milestone Dependencies & File Changes**:
   - *Milestone dependencies*: Milestone 4 now explicitly depends only on Milestone 0 (independent of Milestones 1–3) and is marked as a **required gate before expanding reliance on Copilot-originated action execution**.
   - *Proposed file changes*: Added `backend/src/app/services/copilot_routing_eligibility.py` (deterministic server-side routing gate) and `backend/tests/unit/test_copilot_routing_eligibility.py`; expanded `test_copilot_actions_and_h_approval.py` / `test_copilot_dynamic_analytics.py` scopes.

---

## 1. Executive Summary

The existing **Autonomous AI Store Manager Copilot** is already built on a strong, security-first foundation: a single-turn LangGraph `StateGraph` (`CopilotGraph`), strict read/write tool catalog separation (`CopilotToolCatalog`), untrusted-data isolation (`copilot_guardrails.py`), `ActionProposal` confirmation, decoupled `HApprovalService`, OpenTelemetry/Langfuse observability, and an isolated PostgreSQL analytics layer (`analytics.*` views + `analytics_readonly` role + single-use SHA-256 query tickets + `FORCE ROW LEVEL SECURITY`).

However, **dynamic business analytics is not yet connected to the Copilot**. Every supermarket question currently depends on hardcoded read-only tool wrappers (`sim.pos.*`, `sim.wms.*`, `sim.erp.*`, `sim.hr.*`, `sim.task_desk.*`, `monitoring_*`) and pre-baked KPI helpers (`copilot_kpis.py`). Meanwhile, `AnalyticsService` only executes `SELECT * FROM analytics.{view_name} LIMIT :lim` against 7 curated views, is not called by `CopilotGraph`, and creates/disposes a new SQLAlchemy engine per request when no session factory is passed.

Additionally, repository inspection uncovered a **real governance gap** in the current Copilot action path: `CopilotService.confirm_proposal()` does **not** route legacy Copilot-originated proposals through `PolicyEngine.evaluate_and_log()`, and does **not** pass `capability_definition_id`, `capability_version_id`, `canonical_arguments_hash`, or `policy_evaluation_id` when creating `HApprovalRequest` records. As a result, `HApprovalService._verify_binding_and_reevaluate()` skips policy re-evaluation and cryptographic binding checks for Copilot-initiated H-approvals.

This plan proposes an **incremental, non-breaking three-path Copilot evolution**:

- **Path A (Existing Capabilities — Unchanged)**: Existing deterministic internal tools, the 5 active read-only local MCP tools, monitoring findings, and supported actions remain primary and unchanged. Server-side routing rules prevent Path B from hijacking Path A or MCP requests.
- **Path B (Dynamic Read-Only Analytics — New, Feature-Flagged)**: For eligible in-domain analytical questions that existing capabilities cannot sufficiently answer, Gemini produces a **strict structured query plan** (`extra="forbid"`, `strict=True`—never raw SQL). A deterministic backend validator checks datasets, dimensions, metrics, operators, value types, filters, date ranges (resolved via the simulated store clock), sorting, and limits against an allowlisted semantic catalog. A parameterized SQL compiler generates safe `SELECT` queries strictly against `analytics.v_*` views, executed via the existing `analytics_readonly` role, single-use 30-second tickets, `FORCE RLS`, `security_invoker = true`, and bounded timeouts/row limits.
- **Path C (Supported Actions — Security Remediation, Same Execution Guarantees)**: Natural-language interpretation continues to select and parameterize existing supported actions (`sim.aut_11.*`, `sim.aut_12.*`, `sim.aut_13.*`, `sim.aut_22.*`, `sim.aut_30.*`, and governed `mcp.*` write tools). As a distinct security remediation (Milestone 4), Copilot-originated confirmations are wired through `PolicyEngine.evaluate_and_log()` and cryptographic `HApprovalRequest` binding without modifying MON/AUT execution logic or creating an Activity Builder.

---

## 2. Current Architecture Findings & Claim Verification

### 2.1 Repository Inspection Map

| Area | Actual Implementation (Verified) | Key Symbols / Behavior |
|---|---|---|
| Copilot API endpoints | `backend/src/app/api/v1/copilot.py` | 13 FastAPI routes under `/copilot`: conversations CRUD, `POST /conversations/{id}/messages`, proposals `GET`/`confirm`/`reject`/`reconcile`, approvals `GET`/`approve`/`reject`. All depend on `get_current_context` and `get_db`. |
| LangGraph definition & state | `backend/src/app/services/copilot_graph.py` | `CopilotGraph` compiles a single-turn `StateGraph[CopilotState]` with 6 nodes: `load_context_and_catalog` → `guardrail_and_intent` → conditional route to `{retrieve_or_analyze, plan_node, propose_action_node, clarify_or_decline_node}` → `END`. |
| Intent classification & routing | `backend/src/app/services/copilot_graph.py` (`_guardrail_and_intent`, `_route_after_intent`) | Runs deterministic `check_domain_and_excluded_activities()`, then `llm.generate_structured(..., IntentClassification)`. `IntentType` has 6 literals: `information_retrieval`, `analysis`, `planning`, `action`, `clarification`, `out_of_domain`. |
| LLM provider abstraction | `backend/src/app/adapters/llm/base.py`, `gemini.py`, `mock.py` | Protocol `LLMProvider` with `generate_structured()` and `generate_with_tools()`. `GeminiLLMProvider` uses `google-genai` with JSON schema output, bounded timeouts, and up to 2 retries on `{429, 500, 502, 503, 504}`. `MockLLMProvider` uses queues/handlers for offline pytest. |
| System prompts & structured output | `backend/src/app/services/copilot_graph.py` | `_SIMPLE_ENGLISH_POLICY`, `_DATA_ACCURACY_POLICY`, `_SYSTEM_CLASSIFIER_PROMPT`, `_SYSTEM_READ_ANALYZE_PROMPT`, `_SYSTEM_PLAN_PROMPT`, `_SYSTEM_ACTION_PROPOSAL_PROMPT`. Schemas: `IntentClassification`, `ActionProposalDraft`. |
| Internal tool registration & execution | `backend/src/app/services/copilot_tool_catalog.py` | `CopilotToolCatalog.build_catalog()` returns `(read_tools, write_tools)`. 16 simulated/monitoring read tools + 5 simulated write tools (`sim.aut_11.replenish_shelf`, `sim.aut_12.create_requisition`, `sim.aut_13.create_transfer_request`, `sim.aut_22.create_ticket`, `sim.aut_30.escalate_task`). Validates args via `jsonschema.validate`. |
| MCP governance & invocation | `backend/src/app/api/v1/mcp.py`, `backend/src/app/services/mcp_tool_service.py`, `copilot_tool_catalog.py`, `local_mcp_server/retail_mcp_server.py` | 15 API routes for servers/discovery/sync/tools approval/rejection/classification/activation. `CopilotToolCatalog` only includes MCP tools where `approval_status == "approved"`, `is_active is True`, `validation_status == "valid"`, server is active & `healthy`, and role matches `action_policy_json.allowed_roles`. Local server provides 5 read-only tools: `check_store_weather`, `check_competitor_prices`, `get_supplier_delivery_eta`, `calculate_reorder_quantity`, `get_local_events_calendar`. |
| Analytics schema & views | `backend/alembic/versions/0012_analytics_isolation.py` | Creates schema `analytics` and 7 views with `WITH (security_invoker = true)`: `v_daily_sales`, `v_pos_transactions`, `v_inventory_health`, `v_sku_catalog`, `v_purchase_orders`, `v_shift_coverage`, `v_monitoring_findings`. |
| DB roles, privileges & RLS | `backend/scripts/provision_local_db_roles.sql`, `0011_enable_rls_and_policies.py`, `0012_analytics_isolation.py` | Pre-provisioned roles `app_runtime` and `analytics_readonly` (`NOSUPERUSER`, `NOCREATEDB`, `NOCREATEROLE`, `NOREPLICATION`, `NOBYPASSRLS`, `NOINHERIT` on analytics, zero mutual membership). `FORCE ROW LEVEL SECURITY` enabled on tenant tables. Column-level `SELECT` granted on 10 safe tables + 7 views to `analytics_readonly`. |
| Single-use query tickets | `0012_analytics_isolation.py`, `backend/src/app/db/security_context.py` | Table `security_ctx.analytics_tickets`, functions `issue_analytics_ticket` (hash-only SHA-256, 30s TTL, DB-verified role/org/store) and `claim_analytics_ticket` (atomic `DELETE ... RETURNING *`, immutable transaction context). |
| Query validation, timeout & row limits | `backend/src/app/services/analytics_service.py` | `ALLOWED_ANALYTICS_VIEWS` allowlist, `SET LOCAL statement_timeout = '5000ms'`, `bounded_limit = max(1, min(int(limit), 200))`. Outer commit on nested savepoint failure preserves ticket deletion against replay. |
| ActionProposal creation & execution | `backend/src/app/services/copilot_service.py`, `backend/src/app/services/copilot_tool_executor.py` | Drafted in `_propose_action_node()`, normalized in `validate_and_normalize_proposal_args()`, persisted as `pending_confirmation` with TTL (`PolicyRecord` or config fallback). Confirmation atomically claims, executes A-type or prepares H-type, verifies DB read-back, and supports `reconcile_proposal()`. |
| Policy Engine | `backend/src/app/services/policy_engine.py`, `backend/src/app/services/capability_execution_service.py` | Pure deterministic `PolicyEngine.evaluate()` + `evaluate_and_log()` appending `PolicyEvaluationLog` and audit events. Wired in `CapabilityExecutionService` and conditionally in `HApprovalService`. **Not yet called in `CopilotService.confirm_proposal()`.** |
| HApproval integration | `backend/src/app/services/h_approval_service.py` | Decoupled from LangGraph. Atomic approval claim, commits approval before execution, syncs linked `ActionProposal` / `AutonomousExecutionJob` / `WorkflowExecutionStep`. Re-evaluates `PolicyEngine` only when `capability_definition_id is not None`. |
| Error handling, observability & audit | `backend/src/app/main.py`, `backend/src/app/services/audit_service.py`, `backend/src/app/observability/` | Global FastAPI secret-safe handlers, `audit_service.record_event()` with recursive key redaction (`sanitize_details`), OpenTelemetry metrics (`asm.copilot.tool.duration`, `asm.copilot.tool.errors.total`), Langfuse `observe_operation()` spans (`copilot.request`, `copilot.intent_classification`, `copilot.tool_execution`). |
| Tests & regression coverage | `backend/tests/unit/`, `backend/tests/integration/` | Extensive coverage including `test_analytics_isolation.py` (5 tests), `test_copilot_guardrails.py` (4 tests), `test_copilot_intents.py` (5 tests), `test_copilot_mcp_boundary.py` (3 tests), `test_copilot_actions_and_h_approval.py` (6 tests), `test_copilot_security_and_recovery.py` (3 tests), `test_db_role_config.py`, `test_qa_fix_batch4_config.py`, `test_capability_registry_rls.py`, `test_policy_engine_integration.py`, `test_workflow_schema_and_security.py`. |

### 2.2 Explicit Verification of Claims from Prior Discussion

| Claim | Exists? | Actual File / Function / Migration | How It Works | Complete & Tested? | What Is Missing | Reuse As-Is? |
|---|---|---|---|---|---|---|
| `analytics.*` views | **YES** | `backend/alembic/versions/0012_analytics_isolation.py` (lines 186–315) | 7 SQL views created with `WITH (security_invoker = true)` joining `public.*` operational tables with `stores`, `skus`, `warehouses`, `suppliers`. | Yes for the 7 views; tested in `test_analytics_isolation.py`. | No views for `sales_targets`, `pos_transaction_items`, `stock_movements`, `purchase_requisitions`, `transfer_requests`, `operational_tasks`, `customer_complaints`, `service_tickets`, or `shift_coverage_requirements`. `v_inventory_health` omits `warehouse_name` and computed `available_quantity`. | Yes for the 7 existing views; extend via a new Alembic migration with strict privacy review. |
| `analytics_readonly` PostgreSQL role | **YES** | `backend/scripts/provision_local_db_roles.sql`, `0012_analytics_isolation.py`, `backend/src/app/core/config.py`, `backend/src/app/db/session.py` | Dedicated login role with `NOSUPERUSER`, `NOBYPASSRLS`, `NOINHERIT`, zero membership with `app_runtime`. Column-level `SELECT` only on 10 safe base tables + 7 `analytics.v_*` views. `Settings.require_analytics_database_url()` fails closed with no runtime fallback. | Yes; tested across `test_analytics_isolation.py`, `test_db_role_config.py`, `test_qa_fix_batch4_config.py`, `test_security_context_foundation.py`, `test_capability_registry_rls.py`, `test_policy_engine_integration.py`, `test_workflow_schema_and_security.py`. | Analytics SQLAlchemy engine is not pooled/cached as a singleton in app lifespan and is not yet registered with `instrument_sqlalchemy_engine(..., db_role="analytics")`. | Role & grants: **YES**. Engine lifecycle: **NO** (add pooled factory). |
| Single-use query execution tickets | **YES** | `0012_analytics_isolation.py` (lines 36–183); `backend/src/app/db/security_context.py` (lines 334–375) | App issues a 32-byte CSPRNG token and persists only its SHA-256 hex digest with 30s expiry in `security_ctx.analytics_tickets`. DB validates role/org/store against `public.users` and `public.stores`. `analytics_readonly` calls `claim_analytics_ticket()` which atomically deletes and returns the row, inserting into transaction-immutable `security_ctx.active_contexts`. | Yes; tested for hash-only storage, expiry, replay after failure, and concurrent claim race in `test_analytics_isolation.py`. | Nothing missing for ticket mechanics. | **YES** — reuse unchanged. |
| Store-level analytics isolation | **YES** | `analytics_service.py` (`resolve_authorized_scope`), `0012_analytics_isolation.py` (`issue_analytics_ticket`), `0011_enable_rls_and_policies.py` | Three-layer enforcement: (1) Python derives scope solely from `AuthenticatedContext`; (2) `issue_analytics_ticket` validates caller in PostgreSQL; (3) `FORCE RLS` + `security_invoker = true` filters every row in PostgreSQL. | Yes; tested in `test_analytics_isolation.py` and `test_rls_isolation.py`. | Needs additional RLS verification tests when new analytics views and structured queries (aggregations/joins) are added. | **YES** — reuse unchanged. |
| Existing SQL query validation or execution services | **PARTIAL** | `backend/src/app/services/analytics_service.py` (`ALLOWED_ANALYTICS_VIEWS`, `query_curated_view`) | Checks `view_name` against a 7-item `frozenset`, enforces `SET LOCAL statement_timeout = '5000ms'`, caps `LIMIT` at `200`, runs `SELECT * FROM analytics.{view_name} LIMIT :lim` inside a savepoint so failed queries still burn the ticket. | Complete for flat `SELECT * ... LIMIT`; tested in `test_analytics_isolation.py`. | No structured query-plan schema, no filter/group-by/aggregation/order-by/date-window compiler, no result truncation metadata (`truncated: bool`), no audit log emission per analytics query, no engine pooling. | **Extend** `AnalyticsService` with a parameterized `execute_compiled_query()` method; keep `query_curated_view()` intact. |
| Existing dynamic analytics support | **NO** | Checked `copilot_graph.py`, `copilot_tool_catalog.py`, `0015_capability_registry_schema.py`, `capability_execution_service.py` | `analytics.query.execute` is registered in `0015_capability_registry_schema.py` and routed in `CapabilityExecutionService._execute_analytics()`, but it only accepts `view_name` + `limit` and is **not** wired into `CopilotGraph` or `CopilotToolCatalog`. | Not implemented for Copilot dynamic questions. | Entire Path B pipeline: deterministic routing eligibility gate, semantic dataset catalog, strict query-plan Pydantic schema, validator, parameterized SQL compiler, grounded synthesizer, and LangGraph route. | Reuse `AnalyticsService` & ticket flow underneath. |
| Existing `ActionProposal` generation from NL requests | **YES (with gap)** | `copilot_graph.py` (`_propose_action_node`), `copilot_service.py` (`submit_message`, `confirm_proposal`), `copilot_tool_executor.py`, `h_approval_service.py` | LLM selects a write tool from `self._write_tools` using `ActionProposalDraft`, validated with `jsonschema.validate` and `validate_and_normalize_proposal_args()`. Multi-item requests are deterministically flagged via `detect_remaining_requested_items()`. Confirmation executes A-type or creates `HApprovalRequest`. | Works and tested in `test_copilot_actions_and_h_approval.py`. | **Governance gap**: `CopilotService.confirm_proposal()` does not call `PolicyEngine.evaluate_and_log()` and does not pass `capability_definition_id` / `capability_version_id` / `canonical_arguments_hash` / `policy_evaluation_id` to `HApprovalService.create_approval_request()`, bypassing `HApprovalService._verify_binding_and_reevaluate()`. Also minor duplicate `sim.aut_22.create_ticket` branch in `CopilotToolExecutor.reconcile_proposal()`. | Reuse lifecycle & executor; remediate in standalone Milestone 4. |

---

## 3. Existing Components That Can Be Reused

- **Authentication & Context**: `AuthenticatedContext`, `get_current_context`, `security_context.set_security_context()`.
- **Analytics Isolation Layer**: `analytics.*` schema, `analytics_readonly` role, `security_ctx.analytics_tickets`, `issue_analytics_ticket()`, `claim_analytics_ticket()`, `Settings.require_analytics_database_url()`, `create_analytics_session_factory()`.
- **LLM Provider Interface**: `LLMProvider` (`generate_structured`, `generate_with_tools`), `GeminiLLMProvider`, `MockLLMProvider`.
- **Prompt-Injection & Domain Guardrails**: `validate_and_sanitize_user_input()`, `detect_prompt_injection_signals()`, `wrap_untrusted_data()`, `check_domain_and_excluded_activities()`.
- **Copilot Orchestration & Persistence**: `CopilotGraph`, `CopilotState`, `CopilotToolCatalog`, `CopilotService`, `Conversation`, `ConversationMessage`, `ActionProposal`.
- **Action Governance & Execution**: `CopilotToolExecutor`, `HApprovalService`, `PolicyEngine`, `PolicyContextBuilder`, `compute_canonical_arguments_hash()`.
- **Observability & Audit**: `audit_service.record_event()` (with secret redaction), `observe_operation()`, OpenTelemetry counters/histograms.
- **Simulated Clock Context**: `_build_store_clock_context()` and `simulated_clock_service.get_current_time()` ensuring all relative dates (`today`, `yesterday`, `last 7 days`, `last month`) resolve to the store's simulated timezone/date rather than host OS time.

---

## 4. Confirmed Gaps

1. **No dynamic analytics query planner, validator, or parameterized compiler**: Cannot answer novel ad-hoc aggregations, groupings, filters, rankings, or period comparisons without writing a new Python function.
2. **No deterministic server-side routing eligibility gate**: Must not rely solely on an LLM flag to keep active approved MCP tools and existing internal tools on Path A.
3. **Incomplete analytics view coverage & privacy classification**: Missing curated `security_invoker` views for `sales_targets`, `pos_transaction_items`, `stock_movements`, `purchase_requisitions`, `transfer_requests`, `operational_tasks`, `customer_complaints`, `service_tickets`, and `shift_coverage_requirements`. Minor column gaps in `v_inventory_health` (`warehouse_name`, computed `available_quantity`).
4. **Engine-per-request & missing analytics DB observability**: `AnalyticsService.query_curated_view()` calls `create_analytics_session_factory()` and `owned_engine.dispose()` on every call when no factory is injected, and `analytics_readonly` queries are not instrumented via `instrument_sqlalchemy_engine(..., db_role="analytics")`.
5. **No analytics audit trail**: `AnalyticsService` does not emit `audit_service.record_event(...)` records (e.g., `copilot.analytics_query`) containing dataset, row count, duration, and outcome without leaking raw values or secrets.
6. **Verified `PolicyEngine` governance gap on Copilot-originated `ActionProposal` confirmations**: `CopilotService.confirm_proposal()` bypasses `PolicyEngine.evaluate_and_log()` and leaves `HApprovalRequest.capability_definition_id` / `capability_version_id` / `canonical_arguments_hash` / `policy_evaluation_id` as `None`.
7. **Duplicate branch in `CopilotToolExecutor.reconcile_proposal()`**: `sim.aut_22.create_ticket` appears twice (dead duplicate block).
8. **No feature flag for dynamic analytics**: `Settings` lacks `copilot_dynamic_analytics_enabled` and configurable timeout/row-limit settings.

---

## 5. Proposed Architecture Diagram

```mermaid
flowchart TD
    U["Store Manager / Admin"] -->|JWT + message| API["POST /api/v1/copilot/conversations/{id}/messages"]
    API --> SVC["CopilotService.submit_message()"]
    SVC --> G["CopilotGraph (StateGraph)"]

    G --> N1["load_context_and_catalog"]
    N1 --> N2["guardrail_and_intent"]
    N2 --> RG{"Deterministic Server-Side\nRouting Eligibility Gate"}

    RG -->|out_of_domain / excluded / clarification| N6["clarify_or_decline_node"]
    RG -->|"Path C: intent == action"| N7["propose_action_node (existing + remediated)"]
    RG -->|"Path A: intent == planning"| N4["plan_node (existing read tools)"]
    RG -->|"Path A: active MCP match OR standard internal lookup\nOR flag OFF"| N3["retrieve_or_analyze (existing read tools)"]
    RG -->|"Path B: flag ON + eligible novel analytics\n+ no MCP/Path A match"| N5["dynamic_analytics_node (NEW)"]

    subgraph PathB["Path B: Safe Dynamic Read-Only Analytics"]
        N5 --> QP["Gemini generate_structured(AnalyticsQueryPlan)\n(strict=True, extra='forbid')"]
        QP --> VAL["AnalyticsQueryPlanValidator\n(allowlist, types, store clock, no scope overrides)"]
        VAL -->|ambiguous / invalid| N6
        VAL -->|valid| COMP["ParameterizedSQLCompiler\n(catalog identifiers + bound params only)"]
        COMP --> EXEC["AnalyticsService.execute_compiled_query()\n(single-use 30s ticket + timeout + LIMIT + 1)"]
        EXEC --> PG[("PostgreSQL\nanalytics_readonly + FORCE RLS\nsecurity_invoker views")]
        PG -->|rows + metadata| SYN["Grounded Synthesis\n(wrapped in <untrusted_data>, tools=[])"]
    end

    subgraph PathC["Path C: Remediated Supported Write Actions"]
        N7 --> AP["ActionProposal (pending_confirmation)"]
        AP --> CONF["POST /proposals/{id}/confirm"]
        CONF --> PE["PolicyEngine.evaluate_and_log() (Milestone 4)"]
        PE -->|DENY| BLK["Blocked + Audit"]
        PE -->|REQUIRE_APPROVAL| HA["HApprovalRequest\n(bound capability + version + args hash + eval_id)"]
        HA --> HEXEC["HApprovalService.approve_and_execute()\n(verifies hash + re-evaluates PolicyEngine)"]
        PE -->|ALLOW / ALLOW_WITH_CONSTRAINTS| AEXEC["CopilotToolExecutor.execute_non_h_action()\n(verified DB read-back)"]
    end

    N3 --> END["END → Persist ConversationMessage + Audit"]
    N4 --> END
    SYN --> END
    N6 --> END
    AP --> END
```

---

## 6. Detailed Analytics Query Lifecycle (Path B)

### 6.1 Strict Structured Query Plan Schema (`AnalyticsQueryPlan`)

All models enforce `ConfigDict(extra="forbid", strict=True)` so unexpected keys, implicit type coercions (e.g., `"10"` → `10`, `True` → `1`), and malformed structures fail closed before SQL compilation. The LLM never emits SQL tokens, table names outside the semantic catalog, joins, or `WHERE` strings.

```python
# Proposed: backend/src/app/schemas/analytics_plan.py
from typing import Literal, Union
from pydantic import BaseModel, ConfigDict, Field

_STRICT_CFG = ConfigDict(extra="forbid", strict=True)

FilterOperator = Literal[
    "eq", "neq", "gt", "gte", "lt", "lte", "in", "between",
    "ilike_prefix", "is_null", "is_not_null",
]
AggFunction = Literal["sum", "avg", "count", "count_distinct", "min", "max"]
DateGrain = Literal["day", "week", "month"]
SortDirection = Literal["asc", "desc"]
RelativePeriod = Literal[
    "today", "yesterday", "last_7_days", "last_14_days",
    "last_30_days", "this_month", "last_month", "this_quarter",
]

ScalarValue = Union[str, int, float, bool]
ListValue = Union[list[str], list[int], list[float]]

class AnalyticsFilter(BaseModel):
    model_config = _STRICT_CFG
    field: str = Field(min_length=1, max_length=64, pattern=r"^[a-z][a-z0-9_]*$")
    operator: FilterOperator
    value: Union[ScalarValue, ListValue, None] = None

class AnalyticsMetric(BaseModel):
    model_config = _STRICT_CFG
    agg: AggFunction
    field: str = Field(min_length=1, max_length=64, pattern=r"^[a-z][a-z0-9_]*$")
    alias: str = Field(pattern=r"^[a-z][a-z0-9_]{0,48}$")

class AnalyticsOrderBy(BaseModel):
    model_config = _STRICT_CFG
    field: str = Field(min_length=1, max_length=64, pattern=r"^[a-z][a-z0-9_]*$")
    direction: SortDirection = "desc"

class AnalyticsDateRange(BaseModel):
    model_config = _STRICT_CFG
    date_field: str = Field(min_length=1, max_length=64, pattern=r"^[a-z][a-z0-9_]*$")
    relative_period: RelativePeriod | None = None
    start_date: str | None = Field(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$")
    end_date: str | None = Field(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$")

class AnalyticsComparison(BaseModel):
    model_config = _STRICT_CFG
    type: Literal["previous_period", "custom_range"]
    start_date: str | None = Field(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$")
    end_date: str | None = Field(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$")

class AnalyticsQueryPlan(BaseModel):
    model_config = _STRICT_CFG
    needs_clarification: bool = False
    clarification_question: str | None = Field(default=None, max_length=400)
    dataset: str | None = Field(default=None, min_length=1, max_length=64, pattern=r"^[a-z][a-z0-9_]*$")
    dimensions: list[str] = Field(default_factory=list, max_length=5)
    date_grain: DateGrain | None = None
    metrics: list[AnalyticsMetric] = Field(default_factory=list, max_length=6)
    filters: list[AnalyticsFilter] = Field(default_factory=list, max_length=10)
    date_range: AnalyticsDateRange | None = None
    comparison: AnalyticsComparison | None = None
    order_by: list[AnalyticsOrderBy] = Field(default_factory=list, max_length=3)
    limit: int = Field(default=50, ge=1, le=200)
    business_intent_summary: str = Field(default="", max_length=300)

    # @model_validator(mode="after"):
    # - If needs_clarification is True: require clarification_question (non-blank);
    #   dataset/dimensions/metrics/filters/date_range/comparison/order_by must be empty/None
    #   so the model never fabricates a dataset and zero analytics DB queries execute.
    # - If needs_clarification is False: require dataset is not None and at least one
    #   of dimensions or metrics is non-empty.
```

### 6.2 Exact Deterministic Validation Rules (`AnalyticsQueryPlanValidator`)

| Category | Exact Rule (Fail Closed) |
|---|---|
| Extra fields / types | Enforced by `ConfigDict(extra="forbid", strict=True)`. Any unknown key or coerced type rejects the plan immediately. |
| Dataset allowlist | `dataset` must exist in `ANALYTICS_DATASET_CATALOG`. Authenticated role (`Manager` vs `Administrator`) is checked server-side against the dataset's `allowed_roles`. |
| Scope override protection | Any `field` equal to `organization_id`, `store_id`, `store_code` (for Manager), or any column not listed in the dataset's approved `dimensions`/`filterable_fields` is rejected. Server context always governs RLS scope. |
| Dates & simulated store clock | `date_range` must specify **either** `relative_period` **or** both `start_date` and `end_date` (never mixed or partial). Relative periods resolve exclusively via `simulated_clock_service.get_current_time(db, store_id)` in the store's timezone—**never** host OS `date.today()` or `datetime.now()`. Calendar dates must parse as valid ISO `YYYY-MM-DD`, satisfy `start_date <= end_date`, and span at most `366` days. |
| Comparison periods | `comparison` requires `date_range`. For `type="previous_period"`, `start_date`/`end_date` must be `None` (computed deterministically as the immediately preceding equal-length window using the resolved store-clock range). For `type="custom_range"`, both `start_date` and `end_date` are required, valid ISO dates, `start_date <= end_date`, and span ≤ `366` days. |
| Operators & value types | `eq`/`neq`: scalar matching column type (reject `bool` where `int`/`float` expected). `gt`/`gte`/`lt`/`lte`: numeric or date/timestamp scalar only (reject `bool`). `in`: non-empty list, max length `50`, all elements matching column type. `between`: list of exact length `2`, matching numeric/date type, `v[0] <= v[1]`. `ilike_prefix`: string only, max length `100`, escape `\`, `%`, `_` and append trailing `%` only. `is_null`/`is_not_null`: `value` must be `None`. |
| Aggregations | `sum`/`avg`: numeric columns only. `min`/`max`: numeric, date, or timestamp columns only. `count`/`count_distinct`: any approved dimension/ID column. Max `6` metrics per plan. |
| Aliases | Metric aliases must match `^[a-z][a-z0-9_]{0,48}$`, be unique, and not collide with SQL reserved words or selected dimension names. |
| Dimensions & `date_grain` | Max `5` unique dimensions, each in the dataset's approved `dimensions`. `date_grain` is permitted only when the dataset's `date_field` (or an explicit date/timestamp dimension) is included in `dimensions`. |
| Ordering & limits | Max `3` `order_by` entries; each `field` must match a selected dimension or metric `alias`. `limit` strictly `int` in `[1, 200]`. Deterministic tie-breaker appended when `limit` is present without full key ordering. |
| List length & complexity bounds | `dimensions <= 5`, `metrics <= 6`, `filters <= 10`, `order_by <= 3`, `in <= 50` items. Must specify at least one dimension or metric (unless `needs_clarification=True`). |
| Clarification plans | When `needs_clarification=True`, `clarification_question` must be non-blank, `dataset` must be `None`, and zero analytics DB queries execute (short-circuited before validator compilation and ticket issuance). |
| Aggregation-only datasets (`v_customer_complaints`, `v_service_tickets`, `v_operational_tasks`) | (1) `metrics` must be non-empty and limited to `count` (no `min`/`max`/`avg`/`sum` on IDs, refs, or timestamps to prevent singling out records). (2) `dimensions` may contain **only** explicitly approved coarse grouping columns (`category`/`severity`/`date_grain` for complaints; `priority`/`status`/`assigned_queue` for tickets; `priority`/`status`/`escalation_level` for tasks). (3) Grouping or filtering on `id`, `*_ref`, `due_at`/`created_at`/`updated_at`/`reported_at`/`sla_due_at` exact timestamps, or any individual-record identifier is **rejected**. (4) Compiler automatically appends `HAVING COUNT(*) >= :min_group_size` using configurable `Settings.analytics_min_group_size` (default `5`, bounded `[2, 50]` in production/demo; adjustable for small synthetic test fixtures). (5) Filter count is capped tightly (max `3` coarse enum/date-range filters) to prevent intersection attacks isolating a single record. |

### 6.3 Parameterized Compilation & Isolated Execution

1. **Identifier Source**: Every view name, column name, SQL aggregation keyword, operator token, and `ORDER BY` direction originates solely from static allowlisted mappings in `analytics_catalog.py` and `analytics_sql_compiler.py`.
2. **Bound Parameters Only**: Every filter literal, resolved date boundary, `ilike_prefix` pattern, and `LIMIT` value is bound via SQLAlchemy named parameters (`:p_0`, `:p_1`, `:lim`). Zero string interpolation of user or LLM text.
3. **Isolated Execution (`AnalyticsService.execute_compiled_query`)**:
   - Derives `(scope_mode, target_store_id)` solely from trusted server context (`resolve_authorized_scope()` using `AuthenticatedContext` + `Conversation.store_id`). **Never** read scope from `AnalyticsQueryPlan`.
   - **Administrator scope selection**:
     - If `Conversation.store_id` is set → `scope_mode="store"`, `requested_store_id=conv.store_id`.
     - If `Conversation.store_id` is `None` (org-level Admin conversation) → only execute `org_wide=True` when the trusted application context explicitly requests org-wide scope (e.g., explicit org-wide conversation flag/mode or explicit store selection); if ambiguous or missing, **ask for clarification** instead of silently broadening access to all stores.
   - Issues a 30s single-use SHA-256 ticket via `security_context.issue_analytics_ticket(app_db, ...)` and commits so it is visible to the separate `analytics_readonly` pool.
   - Executes on the **pooled** `analytics_readonly` engine with `SET LOCAL statement_timeout = '5000ms'` and `SET LOCAL idle_in_transaction_session_timeout = '5000ms'`.
   - Claims ticket atomically (`claim_analytics_ticket()`), runs inside a nested savepoint (`begin_nested()`), fetches `limit + 1` rows to compute `truncated: bool`, and slices to `limit`.
   - On failure/timeout, rolls back savepoint and commits outer transaction so the ticket is permanently consumed (no replay).
   - Emits `copilot.analytics_query` audit event (dataset, row_count, truncated, db_duration_ms, outcome—no raw values/secrets) and OTel metrics (`asm.copilot.analytics.db.duration`, `asm.copilot.analytics.errors.total`).
4. **Grounded Synthesis**: Wraps result rows, metadata, `date_range`, `truncated`, and deterministic comparison deltas in `<untrusted_data source="analytics_result">`, calling `llm.generate_with_tools(..., tools=[])` with zero tools enabled. Empty results are stated honestly without fabricating figures.

---

## 7. Supported Action Lifecycle & PolicyEngine Remediation (Path C)

Path C keeps all existing action contracts, idempotency keys, and MON/AUT logic untouched while closing the verified governance gap as a distinct security remediation (**Milestone 4**):

### 7.1 Immediate Execution (A-Type) & H-Approval Lifecycle

```mermaid
flowchart LR
    P["ActionProposal\n(pending_confirmation)"] --> C["confirm_proposal()"]
    C --> M["Map tool_identifier ->\ncapability_key + version"]
    M --> H["Compute canonical_arguments_hash"]
    H --> PE["PolicyEngine.evaluate_and_log()\n(writes PolicyEvaluationLog + audit)"]
    PE -->|DENY| D["status = blocked\n(audit policy.denied)"]
    PE -->|ALLOW / ALLOW_WITH_CONSTRAINTS\n(non-H capability)| EX["Atomic claim -> execute_non_h_action()\n-> DB read-back verify -> completed"]
    PE -->|REQUIRE_APPROVAL\n(or legacy H tool)| HA["Prepare target + create HApprovalRequest WITH:\ncapability_definition_id,\ncapability_version_id,\ncanonical_arguments_hash,\npolicy_evaluation_id"]
    HA --> AP["HApprovalService.approve_and_execute()"]
    AP --> V["Verify canonical_arguments_hash +\nactive version + PolicyEngine re-eval"]
    V -->|tampered / denied| INV["status = invalidated\n(audit h_approval.invalidated)"]
    V -->|valid| HEX["execute_approved_h_action()\n-> DB read-back verify -> completed"]
```

- **No bypass**: Legacy `sim.aut_*` tools (`sim.aut_11.replenish_shelf`, `sim.aut_12.create_requisition`, `sim.aut_13.create_transfer_request`, `sim.aut_22.create_ticket`, `sim.aut_30.escalate_task`) and governed `mcp.*` write tools are mapped to their registered capability keys (or fail closed if unmapped/disabled).
- **No Activity Builder, no arbitrary SQL writes**: Every action continues to run exclusively through `ActionProposal`, `PolicyEngine`, `HApprovalService`, and `CopilotToolExecutor`.
- **MON/AUT untouched**: This remediation modifies only the Copilot confirmation/approval boundary; `monitoring_*.py` and `autonomous_*.py` are not modified.
- **Scheduling Gate**: Milestone 4 can proceed independently immediately after Milestone 0 and **must be completed before expanding reliance on Copilot-originated action execution**.

---

## 8. Database Security, Privacy & View Governance

### 8.1 Multi-Layer Enforcement

| Layer | Enforcement Mechanism |
|---|---|
| Role isolation | `analytics_readonly` (`NOSUPERUSER`, `NOCREATEDB`, `NOCREATEROLE`, `NOREPLICATION`, `NOBYPASSRLS`, `NOINHERIT`), zero membership with `app_runtime`. |
| Schema & column least privilege | `REVOKE ALL ON ALL TABLES IN SCHEMA public FROM analytics_readonly`; explicit column-level `SELECT` grants only on approved columns + `SELECT` on `analytics.v_*`. |
| Tenant & store isolation | `FORCE ROW LEVEL SECURITY` on all base tables + `WITH (security_invoker = true)` on every `analytics.v_*` view + server-issued single-use ticket claim. |
| Role authorization (server-side) | `AnalyticsService.resolve_authorized_scope()` + catalog `allowed_roles` check run independently of the LLM query plan. Managers are locked to `ctx.store_id` (`scope_mode="store"`); Administrators may query a specific store or explicit `org_wide=True`. |
| Anti-replay & resource bounds | SHA-256 hash-only 30s tickets burned even on query failure; `SET LOCAL statement_timeout = '5000ms'`; `idle_in_transaction_session_timeout = '5000ms'`; `LIMIT <= 200` (fetch `limit + 1`). |
| Pool isolation | Dedicated `ANALYTICS_DATABASE_URL` pool; fails closed if unset (zero fallback to `DATABASE_URL`). |

### 8.2 Proposed New Views & Privacy / Classification Matrix

> **Privacy decision on `employees`**: No `analytics.v_employees` view is proposed. Employee directory lookups remain on the existing Path A internal tool (`sim.hr.list_employees`). Analytics staffing questions use aggregate shift/coverage views only (`v_shift_coverage`, `v_shift_coverage_requirements`).

| Proposed View | Classification | Approved Columns | Prohibited Columns (Excluded from View & Grants) | Manager Access | Admin Access | Store Isolation | Aggregation Sufficient? | Required Base-Table Column `SELECT` Grants for `analytics_readonly` |
|---|---|---|---|---|---|---|---|---|
| `v_inventory_health` *(extend existing)* | Internal Operational | Existing columns + `warehouse_name` (`warehouses.name`), `available_quantity` (`backroom_quantity + shelf_quantity - reserved_quantity`) | None beyond existing exclusions | Own store only | Store or org-wide | `FORCE RLS` + `security_invoker` | Row or aggregated | Add `SELECT (name)` on `public.warehouses` |
| `v_sales_targets` | Internal Financial | `id`, `organization_id`, `store_id`, `store_code`, `target_date`, `target_amount` | `created_at`, `updated_at` (optional/omit) | Own store only | Store or org-wide | `FORCE RLS` + `security_invoker` | Row or aggregated | `public.sales_targets (id, store_id, target_date, target_amount)` |
| `v_pos_transaction_items` | Internal Financial | `id`, `organization_id`, `store_id`, `store_code`, `transaction_id`, `occurred_at`, `transaction_type`, `sku_id`, `sku_code`, `category`, `quantity`, `unit_price`, `line_total` | `pos_transactions.notes`, `transaction_ref` (if unnecessary) | Own store only | Store or org-wide | `FORCE RLS` + `security_invoker` | Aggregated preferred (`sum`/`avg`/`count`) | `public.pos_transaction_items (id, transaction_id, store_id, sku_id, quantity, unit_price, line_total)` |
| `v_stock_movements` | Internal Operational | `id`, `organization_id`, `store_id`, `store_code`, `sku_id`, `sku_code`, `category`, `from_warehouse_id`, `to_warehouse_id`, `movement_type`, `quantity_delta`, `occurred_at` | `reason` (freeform text), `reference_id` (internal idempotency/ref key) | Own store only | Store or org-wide | `FORCE RLS` + `security_invoker` | Aggregated preferred | `public.stock_movements (id, store_id, sku_id, from_warehouse_id, to_warehouse_id, movement_type, quantity_delta, occurred_at)` |
| `v_purchase_requisitions` | Internal Operational | `id`, `organization_id`, `store_id`, `store_code`, `requisition_ref`, `sku_id`, `sku_code`, `supplier_id`, `supplier_code`, `requested_quantity`, `status`, `requested_at`, `updated_at` | `reason` (freeform text), `suppliers.contact_email` | Own store only | Store or org-wide | `FORCE RLS` + `security_invoker` | Row or aggregated | `public.purchase_requisitions (id, store_id, requisition_ref, sku_id, supplier_id, requested_quantity, status, requested_at, updated_at)` |
| `v_transfer_requests` | Internal Operational | `id`, `organization_id`, `store_id`, `store_code`, `transfer_ref`, `from_warehouse_id`, `to_warehouse_id`, `sku_id`, `sku_code`, `requested_quantity`, `status`, `created_at`, `updated_at` | `reason` (freeform text), **`requested_by_user_id`** (user identifier) | Own store only | Store or org-wide | `FORCE RLS` + `security_invoker` | Row or aggregated | `public.transfer_requests (id, store_id, transfer_ref, from_warehouse_id, to_warehouse_id, sku_id, requested_quantity, status, created_at, updated_at)` |
| `v_operational_tasks` | Internal Operational (Staff-adjacent) | `id`, `organization_id`, `store_id`, `store_code`, `priority`, `status`, `escalation_level`, `due_date` (`DATE(due_at)`), `created_date` (`DATE(created_at)`) | `task_ref`, `title` & `description` (freeform text / prompt-injection risk), **`assigned_employee_id`**, exact `due_at`/`created_at`/`updated_at`/`escalated_at` timestamps | Own store only (aggregates only) | Store or explicit org-wide (aggregates only) | `FORCE RLS` + `security_invoker` | **Yes — strong aggregation-only**: allowed group-by `{priority, status, escalation_level}`, `count` only, `HAVING COUNT(*) >= :min_group_size` | `public.operational_tasks (id, store_id, priority, status, due_at, escalation_level, created_at)` |
| `v_customer_complaints` | **Confidential / Customer PII-adjacent** | `id`, `organization_id`, `store_id`, `store_code`, `category`, `severity`, `reported_date` (`DATE(reported_at)`) | **`customer_name`** (PII), **`description`** (PII + indirect prompt-injection risk), `complaint_ref`, exact `reported_at` timestamp | Own store only (aggregates only) | Store or explicit org-wide (aggregates only) | `FORCE RLS` + `security_invoker` | **Yes — strong aggregation-only**: allowed group-by `{category, severity, reported_date}` (with `date_grain` week/month preferred), `count` only, `HAVING COUNT(*) >= :min_group_size` | `public.customer_complaints (id, store_id, category, severity, reported_at)` |
| `v_service_tickets` | **Confidential / Customer & Staff-adjacent** | `id`, `organization_id`, `store_id`, `store_code`, `priority`, `status`, `assigned_queue`, `created_date` (`DATE(created_at)`), `sla_due_date` (`DATE(sla_due_at)`) | `title` (potential PII), **`assigned_employee_id`**, `complaint_id`, `ticket_ref`, exact `sla_due_at`/`created_at`/`updated_at` timestamps | Own store only (aggregates only) | Store or explicit org-wide (aggregates only) | `FORCE RLS` + `security_invoker` | **Yes — strong aggregation-only**: allowed group-by `{priority, status, assigned_queue, created_date}`, `count` only, `HAVING COUNT(*) >= :min_group_size` | `public.service_tickets (id, store_id, priority, status, assigned_queue, sla_due_at, created_at)` |
| `v_shift_coverage_requirements` | Internal Operational | `id`, `organization_id`, `store_id`, `store_code`, `shift_date`, `window_start`, `window_end`, `role_required`, `required_count` | No employee identifiers exist on this table | Own store only | Store or explicit org-wide | `FORCE RLS` + `security_invoker` | Row or aggregated | `public.shift_coverage_requirements (id, store_id, shift_date, window_start, window_end, role_required, required_count)` |
| `v_sales_inventory` *(combined sales + stock)* | Internal Financial / Operational | `organization_id`, `store_id`, `store_code`, `sku_id`, `sku_code`, `sku_name`, `category`, `unit_price`, `reorder_level`, `on_hand_quantity`, `reserved_quantity`, `available_quantity`, `total_units_sold_30d`, `total_revenue_30d`, `last_sale_date` | None (pre-aggregated; no employee/customer PII or freeform text) | Own store only | Store or explicit org-wide | `FORCE RLS` + `security_invoker` | Row (SKU grain) or aggregated by `category` | Already covered by grants on `stores`, `skus`, `inventory_balances`, `sales_records` (no new table grants needed) |

**Design of `analytics.v_sales_inventory` — Milestone 0 Simulated-Clock Correction**:
- Live `simulated_clocks` reports `sim_time=2026-12-16 18:00:00+05:30` (`tz=UTC`), while the host OS date is `2026-12-28`. Therefore, a static view using PostgreSQL `CURRENT_DATE - INTERVAL '30 days'` would **silently violate the simulated-clock architecture**.
- **Approved Safe Alternative for Milestone 1**: Do **not** hardcode `CURRENT_DATE` inside a view. Instead, support combined sales + inventory at `(store_id, sku_id)` grain using one of:
  1. **Recommended**: A `STABLE`, `SECURITY INVOKER` read-only SQL function `analytics.fn_sales_inventory_window(p_start_date date, p_end_date date)` (granted `EXECUTE` only to `analytics_readonly`) where `p_start_date` and `p_end_date` are bound parameters resolved from `simulated_clock_service.get_current_time()`. Pre-aggregates `inventory_balances` and `sales_records` in separate CTEs before `LEFT JOIN`ing onto `public.skus` + `public.stores` (zero fan-out, zero-sale SKUs retained, multi-warehouse stock summed, `FORCE RLS` enforced on every underlying table).
  2. **Alternative**: Two pre-aggregated CTEs compiled by `analytics_sql_compiler.py` over existing `analytics.v_inventory_health` and `analytics.v_daily_sales` with bound store-clock dates.
- **No arbitrary LLM-generated joins**: Neither option permits model-authored `JOIN` syntax.

**Existing Base-Table RLS & `security_invoker` Check**: All 9 tables above are already in `_STORE_ONLY_TABLES` inside `0011_enable_rls_and_policies.py` with `ENABLE` + `FORCE ROW LEVEL SECURITY`. Every new view will explicitly declare `WITH (security_invoker = true)` and grant `SELECT` on only the listed safe columns to `analytics_readonly`.

---

## 9. Deterministic LangGraph Integration Design

Keep the existing `CopilotGraph` (`StateGraph[CopilotState]`) intact—do **not** rewrite the graph.

### 9.1 State & Schema Additions (Minimal, Backwards-Compatible)

- `CopilotState`: add two optional fields: `analytics_plan: dict[str, Any] | None` and `analytics_meta: dict[str, Any] | None`.
- `IntentClassification`: keep existing `IntentType` literal unchanged; add optional `needs_custom_analytics: bool = Field(default=False)` (used **only** as a weak hint when the server-side routing gate allows Path B).

### 9.2 Server-Side Deterministic Routing Eligibility Gate (`copilot_routing_eligibility.py`)

Routing precedence is enforced **in Python on the server**, never delegated solely to Gemini instructions:

1. **Out-of-domain / Excluded / Clarification**: `not in_domain` or `intent in ("out_of_domain", "clarification")` → `clarify_or_decline_node` (unchanged).
2. **Supported Actions (Path C)**: `intent == "action"` → `propose_action_node` (unchanged).
3. **Planning (Path A)**: `intent == "planning"` → `plan_node` (unchanged).
4. **Feature Flag Check**: If `settings.copilot_dynamic_analytics_enabled` is `False` → `retrieve_or_analyze` (Path A, unchanged).
5. **Parameter-Aware Active Approved MCP Tool Precedence (Path A)**: Deterministically inspect both intent match **and** each active, approved, healthy MCP tool's `input_schema_json` / required parameters before selecting it. A keyword match alone **must never** invoke a tool:
   - `get_supplier_delivery_eta` (expects `supplier_code`, e.g., `SUP-001`): route to Path A MCP **only** when a valid supplier code is present in the message/context. General pending/overdue purchase-order questions without a supplier code route to existing internal ERP capability (`sim.erp.list_purchase_orders`).
   - `calculate_reorder_quantity` (expects numeric inputs: `current_stock`, `daily_sales_rate`, `lead_time_days`): route to Path A MCP only when required numeric parameters are extractable; otherwise fall back to existing inventory/ERP check or ask for clarification.
   - `check_competitor_prices` (optional `sku_code`): route to Path A MCP for competitor price comparison questions (with or without `sku_code`).
   - `check_store_weather` (optional `day` in `today`/`tomorrow`/`weekend`) and `get_local_events_calendar` (optional `days_ahead`): route to Path A MCP only when store-weather or local-events intent matches.
   - Missing required parameters for an otherwise matching MCP tool → fall back to an appropriate existing internal capability or ask a plain-English clarification question (never route to Path B just to satisfy a missing MCP argument).
6. **Direct Existing Internal Tool Precedence (Path A)**: For standard single-endpoint questions cleanly served by existing deterministic tools (e.g., today's/yesterday's daily sales summary, low-stock listing, overdue POs, staffing coverage report, open monitoring findings, prioritized MON-10 issues, employee directory, complaint text lookup) → **force Path A (`retrieve_or_analyze`)**.
7. **Eligible Novel Analytical Questions (Path B)**: Route to `dynamic_analytics_node` **only when**:
   - `intent in ("information_retrieval", "analysis")`, AND
   - No active MCP tool rule or direct internal-tool rule matched, AND
   - Deterministic analytical-shape detector matches (e.g., grouping/breakdown, multi-condition filtering, ranking/top-N/bottom-N, period-over-period comparison, custom aggregation, or cross-period trend) **or** `state["needs_custom_analytics"]` is `True` with flag enabled.
8. **Fallback Behavior**: If Path B receives a question that is ambiguous or references unsupported datasets/metrics, `dynamic_analytics_node` routes directly to a clean clarification/unsupported response without guessing or executing SQL. On DB timeout or connection failure, it returns an honest plain-English unavailability message and logs `copilot.analytics_query` error audit + metrics.

---

## 10. Implementation Milestones

### Milestone 0 — Architecture & Security Audit *(EXECUTED — Read-Only)*
- **Objective**: Sign off on this plan, verify `analytics_readonly` vs `app_runtime` DB roles, finalize the Section 8.2 column/privacy matrix, and map legacy `sim.aut_*` identifiers to capability registry keys.
- **Dependencies**: None.
- **DB / API / Code changes**: None (read-only audit completed; see Section 17 for full audit report).
- **Acceptance decision**: **CONDITIONAL GO (VERIFIED with 1 env blocker)** — architecture, roles, RLS, grants, and capability mappings are verified safe to begin Milestone 1/4 planning and implementation; set `ANALYTICS_DATABASE_URL` in local `.env` before running live `analytics_readonly` integration tests.

### Milestone 1 — Analytics Data Foundation
- **Objective**: Add the curated privacy-reviewed `analytics.v_*` views (Section 8.2), extend `v_inventory_health` with `warehouse_name` + `available_quantity`, and introduce pooled/instrumented `analytics_readonly` engine management (`db_role="analytics"`).
- **Files**: New `backend/alembic/versions/0019_copilot_analytics_views.py`; modify `session.py`, `main.py`, `analytics_service.py`.
- **Dependencies**: Milestone 0.
- **DB changes**: Additive views + column-level `SELECT` grants to `analytics_readonly` only. Zero base-table or `app_runtime` changes.
- **Security**: Verify `WITH (security_invoker = true)`, `FORCE RLS`, excluded columns denied, and `employees` personal rows unreachable.
- **Rollback**: `alembic downgrade 0018_workflow_scheduler_ctx` and revert `session.py`/`main.py`.

### Milestone 2 — Strict Query Planner, Validator, Parameterized Compiler & Executor
- **Objective**: Build standalone Path B components (`AnalyticsQueryPlan` with `extra="forbid", strict=True`, `analytics_catalog.py`, `analytics_query_validator.py` using simulated store clock, `analytics_sql_compiler.py`, and `AnalyticsService.execute_compiled_query()` with `limit + 1` truncation check, timeouts, audit, and metrics).
- **Files**: New `schemas/analytics_plan.py`, `services/analytics_catalog.py`, `services/analytics_query_validator.py`, `services/analytics_sql_compiler.py`, `tests/unit/test_analytics_query_plan.py`; modify `services/analytics_service.py`, `core/config.py`, `tests/integration/test_analytics_isolation.py`.
- **Dependencies**: Milestone 1.
- **DB / API changes**: None.
- **Rollback**: Remove new modules and revert `analytics_service.py`.

### Milestone 3 — Deterministic Routing & LangGraph Integration Behind Feature Flag
- **Objective**: Add `copilot_routing_eligibility.py`, `dynamic_analytics_node`, optional state fields, and `COPILOT_DYNAMIC_ANALYTICS_ENABLED=false` (default off). Note: changing this environment variable in deployed environments **may require an application restart** to take effect because `get_settings()` uses `@lru_cache`.
- **Files**: New `services/copilot_routing_eligibility.py`, `tests/unit/test_copilot_routing_eligibility.py`, `tests/integration/test_copilot_dynamic_analytics.py`; modify `core/config.py`, `services/copilot_graph.py`, `services/copilot_service.py`.
- **Dependencies**: Milestone 2.
- **Rollback**: Set `COPILOT_DYNAMIC_ANALYTICS_ENABLED=false` and restart backend workers if required by cached settings.

### Milestone 4 — Security Remediation: PolicyEngine & HApproval Binding for Copilot Actions (Path C)
- **Objective**: Close the verified governance gap independently of Milestones 1–3. Route `CopilotService.confirm_proposal()` through `PolicyEngine.evaluate_and_log()` and populate `capability_definition_id`, `capability_version_id`, `canonical_arguments_hash`, and `policy_evaluation_id` on `HApprovalRequest`. Remove the duplicate `sim.aut_22.create_ticket` branch in `CopilotToolExecutor.reconcile_proposal()`. Do **not** modify MON/AUT execution logic.
- **Files**: Modify `services/copilot_service.py`, `services/copilot_tool_executor.py`, `tests/integration/test_copilot_actions_and_h_approval.py`.
- **Dependencies**: Milestone 0 only (runs independently in parallel with Milestones 1–3; **required gate before expanding reliance on Copilot-originated action execution**).
- **DB / API changes**: None (required binding columns already exist on `h_approval_requests`).
- **Rollback**: Revert `copilot_service.py` change.

### Milestone 5 — Baseline Measurement, Regression Testing & Gradual Enablement
- **Objective**: Run full regression + security verification matrix, record **measured baseline latencies** separately for (a) DB analytics execution (`asm.copilot.analytics.db.duration`) and (b) end-to-end Copilot response time (`copilot.request` span), set SLA alert thresholds *after* baseline measurement, and enable `COPILOT_DYNAMIC_ANALYTICS_ENABLED=true` gradually (`development` → `demo` → `production`, restarting services where env settings are cached).
- **Dependencies**: Milestones 3 and 4.
- **Rollback**: Set `COPILOT_DYNAMIC_ANALYTICS_ENABLED=false` and restart application processes.

---

## 11. File-Level Impact Assessment

| File | Action | Milestone |
|---|---|---|
| `docs/architecture/COPILOT_DYNAMIC_ANALYTICS_EVOLUTION_PLAN.md` | Updated (this doc) | 0 |
| `backend/alembic/versions/0019_copilot_analytics_views.py` | New | 1 |
| `backend/src/app/db/session.py` | Modify | 1 |
| `backend/src/app/main.py` | Modify | 1 |
| `backend/src/app/schemas/analytics_plan.py` | New | 2 |
| `backend/src/app/services/analytics_catalog.py` | New | 2 |
| `backend/src/app/services/analytics_query_validator.py` | New | 2 |
| `backend/src/app/services/analytics_sql_compiler.py` | New | 2 |
| `backend/src/app/services/analytics_service.py` | Modify | 1, 2 |
| `backend/src/app/core/config.py` | Modify | 2, 3 |
| `backend/src/app/services/copilot_routing_eligibility.py` | New | 3 |
| `backend/src/app/services/copilot_graph.py` | Modify | 3 |
| `backend/src/app/services/copilot_service.py` | Modify | 3, 4 |
| `backend/src/app/services/copilot_tool_executor.py` | Modify | 4 |
| `backend/tests/unit/test_analytics_query_plan.py` | New | 2 |
| `backend/tests/unit/test_copilot_routing_eligibility.py` | New | 3 |
| `backend/tests/integration/test_analytics_isolation.py` | Modify | 1, 2 |
| `backend/tests/integration/test_copilot_dynamic_analytics.py` | New | 3, 5 |
| `backend/tests/integration/test_copilot_actions_and_h_approval.py` | Modify | 4, 5 |

**Explicitly Untouched**: `monitoring_*.py`, `autonomous_*.py`, `workflow_*.py`, `nl_activity_builder_service.py`, `local_mcp_server/*`, frontend routes, and existing `/api/v1/copilot/*` API contracts.

---

## 12. API and Database Impact

- **API**: Zero breaking changes to any existing `/api/v1/copilot/*` endpoint. Safe `analytics_meta` metadata is stored in existing `ConversationMessage.evidence_json`.
- **Database**: Additive `analytics.v_*` views and column-level `SELECT` grants to `analytics_readonly` only (Milestone 1). Zero base-table changes, zero `app_runtime` changes, zero seed changes.

---

## 13. Testing and Regression Plan

### 13.1 Existing Capabilities Regression Suite

- Standard supermarket questions & KPIs (`test_copilot_intents.py`, `test_copilot_kpis.py`, `test_copilot_data_accuracy.py`, `test_copilot_e2e_scenarios.py`).
- Internal tool calls & **Path A precedence tests** (`test_copilot_intents.py`, `test_copilot_repositories_and_wms.py`, plus new cases in `test_copilot_routing_eligibility.py`): Prove normal single-capability questions for `sim.pos.*`, `sim.wms.*`, `sim.erp.*`, `sim.hr.*`, `sim.task_desk.*`, and `monitoring_*` remain on Path A even when `COPILOT_DYNAMIC_ANALYTICS_ENABLED=true`.
- **Explicit Parameter-Aware MCP Precedence Tests (all 5 local read-only MCP tools)**:
  - `check_store_weather`, `check_competitor_prices`, `get_local_events_calendar` stay on Path A with flag enabled.
  - `get_supplier_delivery_eta` triggers only when a valid `supplier_code` (e.g., `SUP-001`) is present; general pending PO questions stay on `sim.erp.list_purchase_orders`.
  - `calculate_reorder_quantity` with missing required numeric parameters falls back to internal inventory check or clarification rather than blind MCP invocation or Path B rerouting.
- DeepWiki governance & out-of-domain rejection (`test_copilot_mcp_boundary.py`, `test_copilot_guardrails.py`).
- Monitoring findings (`test_monitoring_lifecycle.py`, `test_monitoring_copilot_and_security.py`).
- Autonomous execution (`test_autonomous_foundation.py`, `test_autonomous_rules.py`, `test_phase2_b6_e2e_regression.py`).
- Prompt injection & RBAC (`test_copilot_security_and_recovery.py`, `test_data_isolation.py`, `test_rls_isolation.py`, `test_mcp_rbac_isolation.py`).
- Audit events & secret redaction (`test_observability.py`, `test_copilot_security_and_recovery.py`).

### 13.2 New Path B Tests

- Strict Pydantic rejection of extra keys, coerced scalar types (`"10"` as `int`, `True` as `int`), bad aliases, oversized lists.
- Clarification plan test: `needs_clarification=True` succeeds with `dataset=None` and executes **zero** analytics DB queries.
- Administrator scope test: org-level Admin conversation without explicit `org_wide` or `store_id` context triggers clarification rather than silently broadening to all stores; model-supplied `store_id` filter is rejected.
- Combined `v_sales_inventory` view test: verifies no Cartesian fan-out double counting when a SKU has multiple warehouse rows and multiple sales rows, plus `FORCE RLS` isolation.
- Strong aggregation-only bypass tests for `v_customer_complaints`, `v_service_tickets`, and `v_operational_tasks`:
  - Rejects empty `metrics`, non-`count` metrics (`min`/`max`/`avg`/`sum` on IDs/dates), grouping by `id`/`*_ref`/exact timestamps, and excessive narrow filters.
  - Suppresses groups smaller than `analytics_min_group_size` via `HAVING COUNT(*) >= :min_group_size`.
- Relative period resolution using **simulated store clock** (proving host OS clock is ignored).
- Multi-condition filters, aggregations, `previous_period` and `custom_range` comparisons, `ilike_prefix` wildcard escaping.
- Aggregation-only enforcement on `customer_complaints`, `service_tickets`, and `operational_tasks`.
- Invalid dataset/column/operator, ambiguous clarification (`needs_clarification=True`, zero DB queries).
- SQLi & prompt injection payloads, cross-store filter injection, restricted column/table access (`public.users`, `employees`, `customer_complaints.customer_name`, `transfer_requests.requested_by_user_id`), write attempts as `analytics_readonly`.
- `statement_timeout`, empty result set, failed query ticket burn (no replay), missing `ANALYTICS_DATABASE_URL`, and LLM provider failure.

### 13.3 New Path C Security Remediation Tests (Milestone 4)

- `PolicyEngine` outcome **`DENY`** blocks execution, persists `PolicyEvaluationLog`, and audits `policy.denied`.
- **`REQUIRE_APPROVAL`** creates `HApprovalRequest` populated with `capability_definition_id`, `capability_version_id`, `canonical_arguments_hash`, and `policy_evaluation_id`.
- **`ALLOW`** executes A-type action with DB read-back verification and logs evaluation.
- **`ALLOW_WITH_CONSTRAINTS`** propagates constraints and enforces read-back verification / degraded health rules.
- **Modified argument hash**: tampering with `payload_json` after approval request creation causes `HApprovalService._verify_binding_and_reevaluate()` to invalidate the approval and block execution.

---

## 14. Rollback Strategy

- **Milestone 3**: Set `COPILOT_DYNAMIC_ANALYTICS_ENABLED=false` (restart app processes where `get_settings()` is cached).
- **Milestone 4**: Revert `copilot_service.py` commit (no schema migration required).
- **Milestone 2**: Remove new planner/validator/compiler modules and revert `analytics_service.py`.
- **Milestone 1**: `alembic downgrade 0018_workflow_scheduler_ctx` and revert `session.py`/`main.py`.

---

## 15. Risks and Mitigations

| Risk | Severity | Mitigation |
|---|---|---|
| Path A or local MCP tools accidentally routed to Path B | Medium | Server-side deterministic routing gate enforces strict precedence; automated tests for all 5 local MCP tools. |
| PII or freeform prompt-injection exposure via analytics views | High | Per-view classification matrix (Section 8.2); prohibited columns excluded from views and grants; aggregation-only enforcement on complaints/tickets/tasks; no `employees` view. |
| Host clock drift vs. simulated store clock | Medium | Validator resolves all relative periods exclusively via `simulated_clock_service.get_current_time()`. |
| Heavy queries impacting DB availability | Medium | Dedicated `analytics_readonly` pool, 5s `statement_timeout` & `idle_in_transaction_session_timeout`, max 366-day window, `LIMIT <= 200`. |
| Unmeasured latency regressions | Low | Track DB execution latency and end-to-end Copilot latency separately; establish baseline in Milestone 5 before defining SLA targets. |
| Feature flag change not immediately picked up | Low | Document restart requirement due to `@lru_cache` on `get_settings()`. |
| Milestone 4 blocks an unmapped legacy proposal | Medium | Map all existing `sim.aut_*` tools in Milestone 0 and verify default policy records in staging before rollout. |

---

## 16. Definition of Done

- Milestones 0–5 completed and approved; **Milestone 4 completed before expanding reliance on Copilot-originated action execution**.
- Deterministic server-side routing gate keeps all Path A internal tools and all 5 active local read-only MCP tools on Path A.
- All new `analytics.v_*` views satisfy Section 8.2 column/privacy rules, `WITH (security_invoker = true)`, `FORCE RLS`, and column-level `analytics_readonly` grants.
- Dynamic analytics enforces `extra="forbid", strict=True` `AnalyticsQueryPlan`, simulated store clock resolution, semantic-catalog identifiers only, and bound parameters only.
- `PolicyEngine` evaluation and `HApproval` cryptographic binding verified for `DENY`, `REQUIRE_APPROVAL`, `ALLOW`, `ALLOW_WITH_CONSTRAINTS`, and tampered argument hashes.
- DB latency and end-to-end Copilot response latency baselines recorded separately during Milestone 5.
- Feature flag tested in both `false` and `true` states (including restart verification).
- All strict boundaries preserved: no Activity Builder, no new workflow builder, no MON/AUT replacement, no arbitrary LLM writes, no raw SQL execution, and no breaking API contract changes.

---

## 17. Milestone 0 Audit Report (Read-Only Execution)

| Audit Area | Status | Key Verified Evidence |
|---|---|---|
| 1. DB role isolation (live PostgreSQL) | **VERIFIED** | `analytics_readonly`: `rolsuper=False`, `rolbypassrls=False`, `rolinherit=False`, `rolcreatedb=False`, `rolcreaterole=False`, `rolcanlogin=True`, `rolreplication=False`. `app_runtime`: `rolsuper=False`, `rolbypassrls=False`, `rolinherit=True`, `rolcanlogin=True`. Mutual membership: `False` / `False`. |
| 1b. `ANALYTICS_DATABASE_URL` config | **BLOCKED** | Local `backend/.env` has `analytics_database_url_set: False` (fail-closed behavior verified; zero fallback to `DATABASE_URL`). Must be configured with `analytics_readonly` credentials before live analytics integration tests. |
| 2. Existing views & permissions | **VERIFIED** | All 7 `analytics.v_*` views exist with `options=['security_invoker=true']`. All 20 tenant/store base tables have `relrowsecurity=True, relforcerowsecurity=True` (`public.organizations` has `False/False`, not queried directly by `analytics_readonly`). Column-level `SELECT` grants match `0012_analytics_isolation.py` exactly. `SELECT=False, WRITE=False` verified on `public.users`, `user_sessions`, `mcp_servers`, `mcp_tools`, `audit_logs`, `capability_definitions`, `policy_records`, and `security_ctx.analytics_tickets`. |
| 3. Privacy matrix vs. ORM models | **VERIFIED** | Verified all proposed views against ORM models (`pos.py`, `wms.py`, `erp.py`, `hr.py`, `task_desk.py`). Excludes `customer_name`, freeform `description`/`notes`/`reason`/`title`, `contact_email`, `requested_by_user_id`, `assigned_employee_id`, `*_ref`, and exact timestamps on confidential views. No `v_employees` view proposed. |
| 4. `v_sales_inventory` simulated-clock design | **VERIFIED (Revised)** | Live `simulated_clocks` is `2026-12-16 18:00:00+05:30` (`tz=UTC`) vs. host OS `2026-12-28`. Static `CURRENT_DATE` view rejected; replaced with `SECURITY INVOKER` parameterized window design (`analytics.fn_sales_inventory_window(p_start_date, p_end_date)` or compiler CTEs) in Section 8.2. |
| 5. Min group-size vs. demo data | **VERIFIED (Caveat Noted)** | Live counts: `stores=1`, `skus=20`, `sales_records=14`, `inventory_balances=40`, `customer_complaints=4` (4 groups, **0 ≥ 5**; sizes `[1,1,1,1]`), `service_tickets=6` (3 groups, **0 ≥ 5**; sizes `[3,2,1]`), `operational_tasks=22` (3 groups, **1 ≥ 5**; sizes `[20,1,1]`). Production default must remain `5`; non-production override must be explicitly blocked when `app_env == "production"`. |
| 6. Capability-to-policy mapping | **VERIFIED (Discrepancy Noted)** | All 5 `sim.aut_*` write tools map 1:1 to enabled/published capabilities (table below). `policy_definitions` count is `0`. All 10 `mcp_tools` have `capability_definitions` with `lifecycle_status='registered'`, `is_enabled=False`. Discrepancy: `analytics.query.execute` `input_schema` in `0015_capability_registry_schema.py` requires `{"sql": string}` while `CapabilityExecutionService._execute_analytics()` expects `view_name`. |
| 7. Baseline tests | **VERIFIED (Unit) / BLOCKED (Live DB)** | Ran `test_db_role_config.py`, `test_qa_fix_batch4_config.py`, `test_analytics_isolation.py`, `test_rls_isolation.py`, `test_security_context_foundation.py`: **15 passed, 13 skipped, 0 failed** (0.07s). Integration tests skipped because `TEST_DATABASE_URL` / `TEST_RUNTIME_DATABASE_URL` / `TEST_ANALYTICS_DATABASE_URL` are not set in the shell environment. |

### Copilot Write-Tool → Capability Registry Mapping (Verified Live)

| Copilot Tool Identifier | Capability Key | Definition ID | Active Version ID | Type / Risk | Autonomy / Approval Policy | Expected Execution Path |
|---|---|---|---|---|---|---|
| `sim.aut_11.replenish_shelf` | `internal.wms.replenish_shelf` | `e74e7d5b-2a0c-535c-9c05-21bbd5ee9353` | `929cbb79-0de8-5532-8f7d-ae21cd5574c6` | `internal` / `write` / `low` | `auto_eligible` (chat confirm) | `execute_non_h_action` + DB read-back |
| `sim.aut_12.create_requisition` | `internal.erp.create_purchase_order` | `d7935058-ff20-5f94-90e5-162bfe2614af` | `85c26992-af78-5431-a367-ce6fa1a9ebd8` | `internal` / `write` / `high` | `h_approval_required` | `prepare_h_action` → `HApprovalService` |
| `sim.aut_13.create_transfer_request` | `internal.wms.transfer_stock` | `b5a74b2c-6a03-5c19-a4bf-216ed72819d8` | `43983edd-4906-596a-a868-8654772efdbe` | `internal` / `write` / `high` | `h_approval_required` | `prepare_h_action` → `HApprovalService` |
| `sim.aut_22.create_ticket` | `internal.task_desk.create_ticket` | `10dad314-e5e3-5809-997e-5cf708a1c361` | `b98b5343-3b8b-5d71-907b-a691896b4ca5` | `internal` / `write` / `low` | `auto_eligible` (chat confirm) | `execute_non_h_action` + DB read-back |
| `sim.aut_30.escalate_task` | `internal.task_desk.escalate_task` | `1d42d651-4f46-5691-9271-171775f84e3e` | `122e17a8-b3c3-5fce-88c2-fdf5e2605509` | `internal` / `write` / `low` | `auto_eligible` (chat confirm) | `execute_non_h_action` + DB read-back |
| Active local MCP tools (5 read-only) | `mcp.retail_store_mcp-cc7177eb.*` | *(registered, `is_enabled=False`)* | `None` | `mcp` / `read_only` in `mcp_tools` | Approved & active in `mcp_tools` | Path A `CopilotToolCatalog._execute_read_mcp_tool()` |
| Inactive MCP tools (5) | `mcp.deepwiki_docs-*`, `mcp.retail_operations_mcp-*` | *(registered, `is_enabled=False`)* | `None` | `mcp` / `write` (default) | Inactive (`is_active=False`) | Blocked from Copilot |

### Milestone 0 Acceptance Decision

**Decision: CONDITIONAL GO (Approved to begin Milestone 1 & Milestone 4 once `ANALYTICS_DATABASE_URL` is configured).**

- **Outstanding Blockers**:
  1. Set `ANALYTICS_DATABASE_URL` (using `analytics_readonly` credentials) in local/CI environments so live `analytics_readonly` queries and integration tests execute instead of skipping/failing closed.
  2. Export `TEST_DATABASE_URL`, `TEST_RUNTIME_DATABASE_URL`, and `TEST_ANALYTICS_DATABASE_URL` in CI/test runs to execute the 13 skipped integration tests.
  3. Non-blocking note: align `analytics.query.execute` `input_schema` (`sql` vs `view_name` / structured plan) during Milestone 2 if invoked via `CapabilityExecutionService`.

---

## 18. Environment & Policy Readiness Report (Pre-Milestone 1)

### Part A — Analytics & Test Environment Readiness

| Variable | Configured (`backend/.env` / Shell) | Purpose | Expected DB Role | Status |
|---|---|---|---|---|
| `ANALYTICS_DATABASE_URL` | `False` / `False` | Runtime isolated read-only analytics pool (fails closed; no `DATABASE_URL` fallback) | `analytics_readonly` | **BLOCKED** |
| `TEST_DATABASE_URL` | `False` / `False` | Migration/admin test DB URL for pytest fixtures | `postgres` (isolated test DB) | **BLOCKED** |
| `TEST_RUNTIME_DATABASE_URL` | `False` / `False` | Non-superuser runtime role test DB URL for RLS tests | `app_runtime` (isolated test DB) | **BLOCKED** |
| `TEST_ANALYTICS_DATABASE_URL` | `False` / `False` | Non-superuser analytics role test DB URL for analytics/ticket tests | `analytics_readonly` (isolated test DB) | **BLOCKED** |

- **Git tracking check**: `git ls-files` confirmed **no `.env` files are tracked in Git** (**VERIFIED**).
- **CI configuration**: No `.github/` workflows directory exists in the repository (**REQUIRES DECISION** — configure isolated test DB env vars in CI when CI workflows are added).
- **Safe configuration instructions** (no credentials invented or printed):
  1. Provision a dedicated isolated test database (separate from `store_manager` dev/prod) with `app_runtime` and `analytics_readonly` roles using `backend/scripts/provision_local_db_roles.sql`.
  2. Add `ANALYTICS_DATABASE_URL` (pointing to the dev DB as `analytics_readonly`) in `backend/.env` (untracked).
  3. Export `TEST_DATABASE_URL`, `TEST_RUNTIME_DATABASE_URL`, and `TEST_ANALYTICS_DATABASE_URL` (pointing strictly to the isolated test DB) in your shell/CI before running integration tests.

### Part B — Test Database Safety & Baseline Suite

- **Status**: **BLOCKED** — Test database variables are unset, so target isolation could not be confirmed for live DB tests. Per safety rules, no destructive DB tests were executed.
- **Latest confirmed baseline** (from Milestone 0): **15 passed, 13 skipped, 0 failed** across `test_db_role_config.py`, `test_qa_fix_batch4_config.py`, `test_analytics_isolation.py`, `test_rls_isolation.py`, and `test_security_context_foundation.py`. Re-run after configuring the 3 isolated `TEST_*` variables.

### Part C — PolicyEngine Empty-Table Behavior & Milestone 4 Readiness

- **Status**: **VERIFIED** (read-only code inspection of `policy_context_builder.py`, `policy_engine.py`, `capability_execution_service.py`, `h_approval_service.py`, and `0015_capability_registry_schema.py`).
- **Behavior when `policy_definitions` has 0 rows** (`resolved_policies == ()`):
  - Does **not** raise an exception and does **not** fall back to unconditional `ALLOW`.
  - Still enforces: capability enabled/published/health (`DENY`), tenant/store scope & MCP context (`DENY`), actor RBAC from `required_permissions.roles` (`DENY`), worker pause fences (`DENY`), `manual_only` in worker (`DENY`).
  - Effective outcomes for the 5 existing Copilot write capabilities on `channel="copilot"`:
    - `sim.aut_12.create_requisition` (`internal.erp.create_purchase_order`): **`REQUIRE_APPROVAL`** (`H_APPROVAL_REQUIRED` — `h_approval_required`, `_PROTECTED_H_CAPABILITIES`, `high` risk, `financial_commitment`).
    - `sim.aut_13.create_transfer_request` (`internal.wms.transfer_stock`): **`REQUIRE_APPROVAL`** (`H_APPROVAL_REQUIRED` — `h_approval_required`, `_PROTECTED_H_CAPABILITIES`, `high` risk).
    - `sim.aut_11.replenish_shelf` (`internal.wms.replenish_shelf`): **`ALLOW_WITH_CONSTRAINTS`** (`require_chat_confirmation=True`, `require_db_read_back=True`).
    - `sim.aut_22.create_ticket` (`internal.task_desk.create_ticket`): **`ALLOW_WITH_CONSTRAINTS`** (`require_chat_confirmation=True`, `require_db_read_back=True`).
    - `sim.aut_30.escalate_task` (`internal.task_desk.escalate_task`): **`ALLOW_WITH_CONSTRAINTS`** (`require_chat_confirmation=True`, `require_db_read_back=True`).
- **Existing test note**: `test_policy_engine_pure.py` and `test_policy_engine_integration.py` cover the 4 outcomes, RBAC/scope denial, pause fences, thresholds, invalid config fail-closed, and append-only logs; they do not yet explicitly test Copilot-originated `ActionProposal` confirmation with empty `policy_definitions`.
- **Changes required to close Milestone 4 safely**: Wire `CopilotService.confirm_proposal()` to `PolicyContextBuilder` + `PolicyEngine.evaluate_and_log()` and pass `capability_definition_id`, `capability_version_id`, `canonical_arguments_hash`, and `policy_evaluation_id` into `HApprovalService.create_approval_request()`. No `policy_definitions` rows are strictly required to enforce baseline RBAC/scope/H-approval guarantees; org/store financial or quantity limits can be added later as optional policy rows.

### Part D — `analytics.query.execute` Contract Discrepancy

- **Status**: **REQUIRES DECISION** (non-blocking for Path B).
- **Finding**: `0015_capability_registry_schema.py` seeds `analytics.query.execute` with `input_schema: {"required": ["sql"]}`, whereas `CapabilityExecutionService._execute_analytics()` expects `view_name` and explicitly forbids arbitrary SQL.
- **Recommendation**: **Path B should call `AnalyticsService.execute_compiled_query()` directly** (bypassing `analytics.query.execute`), keeping the strict `AnalyticsQueryPlan` → `AnalyticsSQLCompiler` → `analytics_readonly` boundary intact. Mark the legacy `analytics.query.execute` schema for separate cleanup (update `input_schema` to `view_name` + bounded `limit`, removing `sql`, or formally deprecate it) outside this Copilot evolution.

### Readiness Decision

- **Milestone 1 (live analytics DB testing)**: **2. Blocked pending environment configuration** (`ANALYTICS_DATABASE_URL` and isolated `TEST_*` DB URLs must be configured).
- **Milestone 4 (Copilot `PolicyEngine` + `HApproval` binding)**: **3. Ready to investigate/implement independently** (does not depend on `ANALYTICS_DATABASE_URL`; empty `policy_definitions` still enforces baseline contract rules safely).
