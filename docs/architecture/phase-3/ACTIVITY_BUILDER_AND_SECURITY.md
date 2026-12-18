# Phase 3: Activity Builder, API Boundaries & Security Governance

> **Phase**: Phase 3 — C.1 Architecture Only (Zero Code, Migration, or Config Changes)  
> **Scope**: Tenant/Store Isolation, Natural-Language & Visual Activity Builder Integration, API Boundaries, and Security & Governance Controls

---

## 1. Tenant/Store Isolation and Security Boundaries

Phase 3 preserves every Phase 1 and Phase 2 security invariant:

1. **PostgreSQL `FORCE ROW LEVEL SECURITY`**:
   - All 5 new tables (`workflow_definitions`, `workflow_triggers`, `workflow_executions`, `workflow_execution_steps`, `generated_artifacts`) have `ENABLE` + `FORCE ROW LEVEL SECURITY`.
   - `workflow_definitions` (and `activity_definitions`/`activity_versions`) may have `organization_id IS NULL` for platform-seeded templates. RLS allows `SELECT` on global templates for all tenants, while `INSERT`/`UPDATE` is strictly restricted to the tenant's `security_ctx.current_org_id()` (and `store_id` when store-scoped). Tenants can **never** mutate global templates.
   - `workflow_executions` and `workflow_execution_steps` are always store-scoped (`store_id NOT NULL`) and protected by composite tenant FKs `(workflow_execution_id, organization_id, store_id)`.
2. **Fail-Closed Context Propagation**:
   - Every HTTP request establishes `security_ctx.set_context(...)` from the verified JWT session (`AuthenticatedContext`).
   - Every background worker step establishes `security_ctx.set_context(organization_id, store_id, actor_role="system_worker", scope_mode="store", job_id=step_id)` immediately after claiming the step.
3. **No Arbitrary LLM-Generated Executable Code**:
   - Neither the Natural-Language Builder nor `workflow_definitions` can store or execute Python, SQL, or JavaScript strings.
   - Workflows are strictly declarative JSON DAGs (`steps_spec_json`) validated by Pydantic + JSON Schema, using a fixed allowlist of path lookups and boolean operators (`eq`, `gt`, `lt`, `in`, `all`, `any`, `not`).
4. **No Policy or Approval Bypass**:
   - Every `capability` step routes through `CapabilityExecutionService.invoke()` → `PolicyEngine.evaluate_and_log()` → `HApprovalService`.
   - Managers can configure *when* a workflow runs and *which* enabled capabilities it sequences, but they **cannot** weaken `PolicyDefinition` limits, bypass `HApprovalRequest`, or escalate their own RBAC role.
5. **Untrusted MCP Data Isolation**:
   - Any external MCP capability descriptions shown to the NL Builder remain wrapped in `<untrusted_data source="mcp_desc">` (from `CapabilityRegistryService.wrap_untrusted_mcp_description`), preventing prompt injection from tricking the builder into wiring unauthorized steps.

---

## 2. Natural-Language and Visual Activity Builder Integration

### 2.1 Clear Boundary: Manager-Configurable vs. Developer-Built

| Manager-Configurable (Activity Builder — No Code) | Developer-Built (Backend / MCP — Code Required) |
|---|---|
| Composing multi-step DAGs from existing enabled capabilities | Implementing new internal Python/SQL capabilities (e.g., a new `internal.wms.*` adapter method) |
| Setting `when` branch conditions & `input_mapping` bindings | Defining `UniversalCapabilityContract` schemas (`input_schema_json`, `output_schema_json`) |
| Configuring triggers (manual, cron schedule, business event) & cooldowns | Adding new domain event emitters or simulated system tables |
| Setting per-step `retry_policy`, `timeout_seconds`, and `on_failure` (`fail_fast` / `fallback`) | Implementing `PolicyEngine` rule evaluators or `FinancialResolver` valuation sources |
| Saving drafts, running dry-run validation, publishing immutable versions, rolling back | Registering & authorizing new external MCP servers |

### 2.2 Natural-Language (NL) Builder Flow
When a manager types *"Every morning at 6 AM, check dairy items expiring within 3 days; if any are found, create an urgent markdown task and notify the store manager"*:
1. **Capability Discovery**: The NL Builder service calls `CapabilityRegistryService.list_for_planner(organization_id, store_id, actor_role)` to fetch **only** `enabled` + `published` capabilities the manager is allowed to use.
2. **Structured Draft Generation**: The LLM outputs a structured JSON draft (`ActivityDraftSpec` + `WorkflowDAGSpec`) using structured output / tool-calling—never raw code.
3. **Deterministic Validation (`WorkflowValidator`)**: The backend validates the draft against:
   - Acyclic DAG topology (`depends_on` check)
   - Capability existence, enablement, and `input_schema_json` compatibility
   - Safe condition AST syntax
   - Department & autonomy tier consistency
4. **Draft Persistence (`status = 'draft'`)**: Saved as a `draft` in `activity_definitions` + `activity_versions` + `workflow_definitions` (and optionally `generated_artifacts` for preview). **Never auto-published or auto-executed** without explicit manager review and `POST .../publish`.

### 2.3 Visual Activity Builder Flow
- The frontend Visual Builder renders the exact same `steps_spec_json` DAG as an interactive node-edge graph:
  - **Left Palette**: Searchable catalog of `enabled` capabilities grouped by the 12 departments (fetched from `GET /api/v1/capabilities?enabled=true`).
  - **Canvas**: Nodes (`capability` steps) + Edges (`depends_on` + `when` branch labels).
  - **Inspector Panel**: Auto-generated form from each capability's `input_schema_json`, with dropdowns to bind upstream outputs (`$.steps.<key>.output.<field>`), plus trigger & failure-handling settings.
- Because both NL Builder and Visual Builder read/write the **exact same `workflow_definitions.steps_spec_json` contract**, a manager can generate a workflow with natural language, refine it visually on the canvas, validate it, and publish it.

---

## 3. API Boundaries

| Layer | Responsibility | Key Endpoints / Interfaces |
|---|---|---|
| **Frontend (React)** | Visual DAG canvas, NL prompt box, trigger config, execution monitor, approval queue. | Consumes `/api/v1/activities`, `/api/v1/workflows`, `/api/v1/capabilities`, `/api/v1/executions`. |
| **FastAPI (`/api/v1/*`)** | JWT auth, `AuthenticatedContext`, `security_ctx.set_context`, Pydantic request/response validation, RBAC (`Manager` for store-scoped, `Administrator` for org-wide). | `POST /api/v1/activities` (create draft)<br>`POST /api/v1/activities/nl-draft` (NL → validated draft)<br>`POST /api/v1/activities/{id}/validate` (dry-run DAG + schema check)<br>`POST /api/v1/activities/{id}/publish` (freeze immutable version)<br>`POST /api/v1/activities/{id}/rollback` (point `active_version_id` to prior published version)<br>`PUT /api/v1/activities/{id}/triggers` (manage `workflow_triggers`)<br>`POST /api/v1/activities/{id}/run` (manual trigger)<br>`GET /api/v1/workflow-executions` & `GET /api/v1/workflow-executions/{id}` (run + steps)<br>`POST /api/v1/workflow-executions/{id}/cancel` |
| **Workflow Engine (`app/services/workflow_*`)** | `WorkflowValidator`, `WorkflowTriggerService`, `WorkflowExecutionService`, `WorkflowDAGAdvancer`. Owns DAG topology, `when` evaluation, `input_mapping`, step state transitions, and worker claiming. | Pure orchestration over PostgreSQL; delegates **all** capability calls to `CapabilityExecutionService`. |
| **Execution & Governance Services (Phase 2)** | `CapabilityRegistryService`, `CapabilityExecutionService`, `PolicyEngine`, `HApprovalService`. | Unchanged core contracts; `HApprovalService` adds a hook to call `WorkflowDAGAdvancer.advance_after_step()` when an approved step completes. |

---

## 4. Security & Governance Considerations Summary
- **Store-level isolation**: A `Manager` in Store A can only create/publish/run workflows for Store A (`store_id = ctx.store_id`). Only an `Administrator` can publish org-wide workflows (`store_id IS NULL`).
- **Immutability**: Published `activity_versions` and `workflow_definitions` are locked by PostgreSQL `BEFORE UPDATE OR DELETE` triggers and `REVOKE DELETE`.
- **Auditability**: Every draft publish, rollback, trigger change, execution start, step policy evaluation, H-approval decision, and cancellation writes to append-only `audit_logs` and `policy_evaluation_logs`.
- **Rate & blast-radius limits**: `workflow_definitions.max_parallel_steps` (capped at 16), `workflow_triggers.cooldown_seconds`, and `workflow_executions.concurrency_key` prevent runaway loops or trigger storms.

