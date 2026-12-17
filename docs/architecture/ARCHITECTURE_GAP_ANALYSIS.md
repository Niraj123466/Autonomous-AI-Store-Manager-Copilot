# Architecture Gap Analysis & Feasibility

> **Status**: Verified Phase 0 Audit
> **Scope**: Current vs. Target Architecture, Dynamic Query Engine Feasibility, Frontend Extensibility, Risks, and Implementation Sequence

---

## 1. Proposed Target Architecture (Logical Modules)

The target platform evolves the existing modular monolith into a **configuration-driven, MCP-first, policy-governed autonomous operations platform** across all supermarket departments:

```mermaid
flowchart TB
    subgraph UI["Supervisor Dashboard (Frontend)"]
        Dash["Overview, Approvals, Monitoring, Executions, Audit"]
        CopilotUI["Copilot Chat + NL Activity Creation"]
        BuilderUI["Visual Activity Builder & Workflow Monitor"]
        GovUI["Connector, Capability & Policy Manager"]
    end

    subgraph Core["Backend Logical Modules (Evolved FastAPI Monolith)"]
        Planner["Autonomous Planner\n(Evolved CopilotGraph)"]
        DynQuery["Dynamic Query Engine\n(NL-to-SQL + AST Validator + RLS)"]
        CapReg["Universal Capability Registry\n(Internal + MCP + SQL Capabilities)"]
        ToolExec["Tool Execution Engine\n(Normalized Dispatch + Verification)"]
        ActEngine["Dynamic Activity Engine\n(Versioned Definitions + Triggers)"]
        WFEngine["Generic Workflow Engine\n(DAG Executor + Lease/Retry)"]
        PolicyEng["Policy & Approval Engine\n(Rules, Thresholds, A/H Gates)"]
        MCPLayer["MCP Connector Layer\n(Streamable HTTP + Stdio)"]
        MemEngine["Memory & Context Engine\n(Prefs + StoreMemory + Artifacts)"]
        VerAudit["Verification & Audit Engine\n(Read-back + Append-only Audit)"]
    end

    subgraph Data["PostgreSQL 15+"]
        CoreDB[("Existing 41 Tables +\nActivity/Workflow/Artifact Tables\n+ analytics_readonly RLS Role")]
    end

    UI --> Planner & ActEngine & WFEngine & PolicyEng & CapReg & Dash
    Planner --> DynQuery & CapReg & MemEngine & ActEngine
    ActEngine --> WFEngine
    WFEngine --> ToolExec & PolicyEng
    ToolExec --> CapReg --> MCPLayer
    ToolExec --> VerAudit
    DynQuery --> CoreDB
    VerAudit --> CoreDB
```

---

## 2. Current vs. Target Module Mapping

| Target Module | Existing Equivalent | Status | Reuse / Refactor / Build |
|---|---|---|---|
| **Autonomous Planner** | `CopilotGraph` + `CopilotService` (`copilot_graph.py`, `copilot_service.py`) | Partial | **Refactor**: Add intents for activity/workflow creation and dynamic analytical queries; retain 6-node safety separation. |
| **Dynamic Query Engine** | None (only 14 hardcoded read tools + `copilot_kpis.py`) | **Missing** | **Build**: Schema catalog, NL-to-SQL generator, SQL AST validator, read-only RLS DB role, timeout/row-limit enforcement. |
| **Universal Capability Registry** | `CopilotToolCatalog` + `MCPToolService` + `MCPServerService` | Partial | **Refactor**: Unify internal Python tools and dynamic `mcp_tools` behind one `CapabilityRegistry` contract. |
| **Tool Execution Engine** | `CopilotToolExecutor` (`copilot_tool_executor.py`) | Partial | **Refactor**: Replace `if tool_name == ...` branches with registry-driven dispatchers and pluggable verification hooks. |
| **Dynamic Activity Engine** | `MonitoringService` + `monitoring_evaluators.py` + `autonomous_rule_engine.py` | Hardcoded | **Build + Preserve**: Add `activity_definitions` / `activity_versions` + generic evaluator; keep `MON-*`/`AUT-*` evaluators as built-in adapters. |
| **Generic Workflow Engine** | `AutonomousExecutionService` + `AutonomousWorkerService` | Single-step | **Evolve**: Generalize `SELECT FOR UPDATE SKIP LOCKED`, lease recovery, and pause fences into multi-step `workflow_executions` + `workflow_execution_steps`. |
| **Policy & Approval Engine** | `HApprovalService` + `MonitoringPolicyService` + `AutonomousPolicyService` + `policy_records` | Partial | **Refactor**: Unify policy resolution (`Store > Org > Default`) and threshold-based A/H routing into one `PolicyEngine`. |
| **MCP Connector Layer** | `StreamableHttpMCPTransport` + `MCPUrlValidator` + `CredentialVault` + `MCPConfigSyncService` | **Strong** | **Preserve & Extend**: Reuse SSRF/Vault/HTTP transport as-is; add `stdio` if needed and tenant-context injection. |
| **Memory & Context Engine** | `MemoryService` + `StoreMemory` + `User.preferences_json` | Partial | **Preserve & Extend**: Add frontend UI for `store_memories`; optionally add `generated_artifacts` and semantic retrieval later. |
| **Verification & Audit Engine** | `AuditService` (`audit_logs`) + `_verify_existing_job` | **Strong** | **Preserve & Extend**: Reuse append-only `audit_logs` + `sanitize_details`; generalize verification hooks for workflows/MCP. |
| **Supervisor Dashboard** | React 19 app (9 pages in `frontend/src/pages/`) | Partial | **Extend**: Reuse `AppShell`, `ConfirmModal`, `StatusBadge`, `SafeMarkdown`, React Query; add Activity Builder, Workflow Visualizer, Policy & Memory UIs. |

---

## 3. Dynamic Query Engine (NL-to-SQL) Feasibility Audit

### Current State
- **Database**: Synchronous SQLAlchemy 2.0 on PostgreSQL 15+ (`db/session.py`), single `app_runtime` role with `SELECT/INSERT/UPDATE/DELETE` on operational tables, **no RLS**, **no read-only DB role**.
- **AI**: `GeminiLLMProvider.generate_structured(...)` (`adapters/llm/gemini.py`) supports strict Pydantic JSON schema output—ideal for generating structured `{sql, explanation, parameters}` payloads.

### Feasibility & Required Infrastructure
1. **Schema Discovery**: Expose a curated, store-safe semantic schema catalog (table/view names, columns, types, join keys, and business descriptions) — **never** grant LLM raw `pg_catalog` / `users` / `mcp_servers` access.
2. **SQL Validation**: Introduce a deterministic SQL parser (e.g., `sqlglot`) to enforce: single `SELECT` statement only; no `INSERT/UPDATE/DELETE/DDL/COPY/CALL`; allowlisted tables/views only; no `pg_*` system functions; mandatory `LIMIT` (e.g., max 200 rows).
3. **Read-Only Isolation & Store Restrictions**:
   - Create a dedicated PostgreSQL `analytics_readonly` role with `SELECT` only on curated store-scoped views/tables.
   - Enable PostgreSQL **Row-Level Security (RLS)** or wrap queries in a transaction with `SET LOCAL ROLE analytics_readonly; SET LOCAL app.current_store_id = '<uuid>'; SET LOCAL statement_timeout = '3000ms';` so cross-store leakage is impossible even if the LLM omits a `WHERE store_id = ...` clause.
4. **Result Explanation**: Reuse `CopilotGraph` + `wrap_untrusted_data` + `SafeMarkdown` to summarize bounded query results and optionally persist charts/tables in `generated_artifacts`.

---

## 4. Frontend Extensibility Audit

| Target Capability | Existing Foundation | Required Frontend Work |
|---|---|---|
| **NL Activity Creation** | `CopilotPage.tsx` (`ActionProposal` inline cards + `SafeMarkdown`) | Extend `CopilotPage` with an `ActivityDraft` preview card (trigger, conditions, steps, policy tier) and one-click "Open in Builder" / "Save Draft". |
| **Visual Activity Builder** | None (no canvas/flow library in `package.json`) | Add a flow/step-builder library (e.g., `@xyflow/react`) or structured step-list editor, new `/activities` route in `App.tsx` and `Sidebar.tsx`. |
| **Activity Editing & Version History** | `TasksExecutionPage.tsx` (tabbed layout), `MonitoringPage.tsx` (master-detail) | Build Activity Detail drawer/page with version diff/history list and rollback/activate actions. |
| **Workflow Visualization** | Flat lists + `<pre>` JSON dumps (`TasksExecutionPage`, `MonitoringPage`) | Build DAG/timeline step visualizer reading `workflow_execution_steps`. |
| **Workflow Execution Monitoring** | `TasksExecutionPage.tsx` (15s polling, pause/resume, reconcile modal) | Extend `TasksExecutionPage` with step-level drill-down, filters, and complaint tab. |
| **Connector Management** | `McpGovernancePage.tsx` + `api/mcp.ts` (`MCPServerCreate` already typed) | Expose existing typed fields (`store_id`, `api_key`, `custom_headers`, `env_ref`, timeouts) in the registration form. |
| **Capability Inspection** | `McpGovernancePage.tsx` (tool list + approve/reject/activate) | Add capability detail modal/drawer showing `input_schema_json`, `output_schema_json`, and wire `mcpApi.overrideClassification`. |
| **Approval Management** | `ApprovalsPage.tsx` + `ConfirmModal.tsx` (mandatory reason) | Add `activity_code` and `execution_status` filters; support generic workflow step approvals. |
| **Policy Configuration** | None (`McpGovernancePage` hardcodes `action_policy`) | Build `/policies` UI (or tab) for editing `policy_records` thresholds and per-capability `action_policy_json`. |

---

## 5. Biggest Technical Risks & Dependencies

### Top Technical Risks
1. **Multi-Tenant Data Leakage in NL-to-SQL**: Without a dedicated `analytics_readonly` role + PostgreSQL RLS, an LLM-generated query or prompt injection could bypass `WHERE store_id = ...`.
2. **Remote MCP Non-Idempotency**: Autonomous workflows calling external MCP write tools risk duplicate side effects on worker crash/timeout unless idempotency keys or verification hooks are standardized.
3. **Hardcoded `CHECK` Constraints & Coupling**: `ck_monitoring_findings_activity_id` and `ck_auto_exec_jobs_activity` block generic activity codes; `AUT-13-before-AUT-12` precedence is hardcoded in `autonomous_execution_service.py`.
4. **Synchronous SQLAlchemy Bottleneck**: Long-running LLM/MCP/workflow calls block worker threads under high concurrency.
5. **Telemetry-Only Injection Detection**: Relying on `<untrusted_data>` tags without blocking high-confidence injection or validating outputs.

### Recommended Implementation Sequence
1. **Phase 1 — Database & Security Foundation**: Add `analytics_readonly` role + RLS, relax hardcoded `activity_code` `CHECK` constraints, add `activity_definitions`, `activity_versions`, `workflow_definitions`, `workflow_executions`, `workflow_execution_steps`, `generated_artifacts`.
2. **Phase 2 — Universal Capability Registry & Policy Engine**: Unify internal + MCP capabilities under `CapabilityRegistry`, add registry-driven `ToolExecutionEngine`, and centralize `PolicyEngine`.
3. **Phase 3 — Dynamic Query Engine (NL-to-SQL)**: Implement curated schema catalog, `sqlglot` AST validator, RLS-isolated read executor, and Copilot integration.
4. **Phase 4 — Dynamic Activity & Generic Workflow Engine**: Implement declarative condition evaluation, multi-step DAG `WorkflowEngine` with `HApproval` pause/resume, and migrate `MON-*`/`AUT-*` as built-in definitions.
5. **Phase 5 — Frontend Builders & Governance UI**: Add Visual Activity Builder, Workflow Visualizer, Policy Editor, Memory UI, and enhanced Connector/Capability inspection.

