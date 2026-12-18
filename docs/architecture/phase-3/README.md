# Phase 3 — C.1: Workflow Engine & Activity Builder Architecture

> **Phase**: Phase 3 — C.1 Architecture Only (Zero Code, Migration, Test, or Config Changes)  
> **Baseline**: Phase 1 + Phase 2 (Milestones B.1–B.6, migrations `0001`–`0016`, 243 passing backend tests)  
> **Status**: Ready for Review (Stop after C.1; do not begin C.2 implementation)

---

## 1. Executive Summary

Phase 3 turns the Autonomous AI Store Manager from a fixed set of hardcoded `MON`/`AUT` scripts into a **configurable, multi-department workflow platform**. Supermarket managers can design, validate, publish, schedule, and monitor multi-step operational workflows across all 12 departments—visually or via natural language—using the **existing Phase 2 capabilities, `CapabilityExecutionService`, `PolicyEngine`, and `HApprovalService`**, with zero new infrastructure dependencies.

### Phase 3 Documentation Index
1. [README.md](file:///Users/nirajvaijinathmore/Desktop/autonomous-store-manager/docs/architecture/phase-3/README.md) — Executive summary, architecture decisions & trade-offs, milestone plan, and risks/open decisions.
2. [WORKFLOW_ENGINE_AND_DAG_DESIGN.md](file:///Users/nirajvaijinathmore/Desktop/autonomous-store-manager/docs/architecture/phase-3/WORKFLOW_ENGINE_AND_DAG_DESIGN.md) — Versioning model, DAG & step execution, lifecycle diagrams, and 4 concrete end-to-end examples.
3. [DATABASE_DESIGN.md](file:///Users/nirajvaijinathmore/Desktop/autonomous-store-manager/docs/architecture/phase-3/DATABASE_DESIGN.md) — 5 new tables (`workflow_definitions`, `workflow_triggers`, `workflow_executions`, `workflow_execution_steps`, `generated_artifacts`), ER diagram, RLS, and backward-compatibility strategy.
4. [EXECUTION_AND_APPROVAL_FLOW.md](file:///Users/nirajvaijinathmore/Desktop/autonomous-store-manager/docs/architecture/phase-3/EXECUTION_AND_APPROVAL_FLOW.md) — Worker leasing/recovery, step-level `CapabilityExecutionService` & `PolicyEngine` enforcement, H-approval resumption, triggers/scheduling, and execution sequence diagram.
5. [ACTIVITY_BUILDER_AND_SECURITY.md](file:///Users/nirajvaijinathmore/Desktop/autonomous-store-manager/docs/architecture/phase-3/ACTIVITY_BUILDER_AND_SECURITY.md) — Tenant/store isolation, NL & visual Activity Builder integration, API boundaries, and security governance.

---

## 2. Key Architecture Decisions (Beginner-Friendly Summary & Trade-Offs)

### ADR-P3-01: PostgreSQL-Backed Step Queue (`FOR UPDATE SKIP LOCKED`) Instead of Redis/Celery
- **Decision**: Run workflow scheduling and step execution directly on PostgreSQL using `workflow_execution_steps` + `security_ctx.worker_claim_next_workflow_step()`, extending the existing `AutonomousWorkerService` pattern.
- **Why (Beginner-Friendly)**: A separate queue like Redis or RabbitMQ adds operational complexity (another server to deploy, monitor, and keep in sync with database transactions). With PostgreSQL `SKIP LOCKED`, claiming a step and updating its status happen in **one atomic database transaction**, and our existing Row-Level Security (`FORCE ROW LEVEL SECURITY`) works out of the box.
- **Trade-off**: Polling PostgreSQL every 1–2 seconds has slightly higher latency than an in-memory push broker, which is completely acceptable for store operations (replenishment, expiry checks, purchase orders). If sub-second throughput for thousands of stores is ever needed later, `LISTEN/NOTIFY` can wake workers without changing the schema.

### ADR-P3-02: Declarative JSON DAG + Safe Expression AST Instead of Python/LLM-Generated Code
- **Decision**: Workflows are stored as structured JSON (`steps_spec_json`) with a fixed allowlist of path lookups (`$.steps.foo.output.bar`) and comparison operators (`eq`, `gt`, `in`, `all`, `any`).
- **Why**: If an LLM or user could save arbitrary Python scripts, a bug or prompt injection could bypass security, crash the worker, or access another store's data. A declarative DAG guarantees every workflow terminates (no infinite loops) and can be **validated before publishing** and rendered identically in both the Visual Builder and Natural-Language Builder.
- **Trade-off**: Complex custom math or new integrations cannot be written ad-hoc by managers—developers must expose them as versioned capabilities in `CapabilityRegistryService`. This is intentional for safety and auditability.

### ADR-P3-03: Step-Level Claiming Instead of Whole-Workflow Locking
- **Decision**: Workers claim individual `workflow_execution_steps` rows rather than holding a lock on `workflow_executions` for the entire run.
- **Why**: Workflows can pause for hours waiting on a human `HApprovalRequest`, or fan out into parallel branches (e.g., creating a task *and* sending a notification simultaneously). Step-level claiming frees workers immediately while waiting for human approval and enables safe parallel step execution.
- **Trade-off**: Requires a lightweight `WorkflowDAGAdvancer` to evaluate downstream `depends_on` and `when` conditions whenever a step finishes.

### ADR-P3-04: Strictly Additive Coexistence with Legacy `MON`/`AUT`
- **Decision**: Keep `autonomous_execution_jobs` and `monitoring_findings` untouched for existing `MON-01`..`MON-10` and `AUT-11`..`AUT-30`.
- **Why**: All 243 existing tests and legacy features continue working with zero regression risk while Phase 3 is built and rolled out incrementally.

---

## 3. Milestone Implementation Plan (Smallest Practical Increments)

| Milestone | Scope | Key Deliverables |
|---|---|---|
| **C.2: Schema, Models & Immutability** | Additive Alembic migration (`0017+`), SQLAlchemy models, RLS policies, and `security_ctx` worker claim/recovery functions. | `workflow_definitions`, `workflow_triggers`, `workflow_executions`, `workflow_execution_steps`, `generated_artifacts`, `h_approval_requests.workflow_execution_step_id`, unit & PostgreSQL RLS integration tests. |
| **C.3: DAG Validator & Execution Engine** | Core workflow engine without UI/NL yet. | Safe expression evaluator, `WorkflowValidator`, `WorkflowDAGAdvancer`, `WorkflowExecutionService`, `WorkflowStepRunner` (calling `CapabilityExecutionService`), `HApprovalService` resumption hook, and worker integration. |
| **C.4: Triggers, Scheduling & APIs** | Manager-facing REST APIs, manual/cron/event triggers, and cancellation. | `workflow_triggers` scheduler tick, `MonitoringService` / `EventReplayService` business event hooks, `/api/v1/activities` & `/api/v1/workflow-executions` endpoints, RBAC & idempotency tests. |
| **C.5: Natural-Language & Visual Builder** | Backend NL-to-DAG draft generator + Frontend Visual Activity Builder & Execution Monitor. | `POST /api/v1/activities/nl-draft` (using `list_for_planner()` + `WorkflowValidator`), React DAG canvas, capability palette, step inspector, and execution history view. |
| **C.6: Hardening & Legacy Parity Verification** | End-to-end verification of all 4 reference workflows, crash recovery, and regression suite. | E2E tests for low-stock, expiry escalation, H-approval pause/resume, conditional branching, and full Phase 1/2 regression check. |

---

## 4. Risks and Unresolved Decisions

### Key Risks
1. **Parallel Write Contention**: Two parallel branches in a DAG updating the same SKU or inventory balance could contend on DB locks. *Mitigation*: `WorkflowValidator` warns when two parallel steps have `rw_classification = 'write'` without a `depends_on` edge; DB constraints + idempotency keys prevent corruption.
2. **Trigger Storms**: A noisy `business_event` (e.g., repeated stock updates) could enqueue duplicate workflows. *Mitigation*: `workflow_triggers.cooldown_seconds`, `concurrency_key` partial unique index, and tenant `idempotency_key`.
3. **Long-Running Workflows Across Capability Upgrades**: If a capability version is deprecated while a workflow is paused `awaiting_approval`, `HApprovalService` will invalidate the approval (`0016` `'invalidated'` status) and fail the step cleanly rather than running stale logic.

### Resolved Design Decisions (C.1 Clarifications)
1. **Trigger-to-Version Resolution**: `workflow_triggers` references `activity_definition_id` (and optionally pins `workflow_definition_id`), resolving to one specific published workflow version at fire time and pinning both `activity_version_id` and `workflow_definition_id` on `workflow_executions`.
2. **Published Workflow Content Immutability**: Disabling or archiving a published `workflow_definitions` row never modifies its DAG spec, retry policy, or `spec_hash`.
3. **Step Snapshot**: `workflow_execution_steps.step_spec_snapshot_json` retains the exact declarative step configuration used for execution.
4. **Worker-Queued Approval Resumption**: `HApprovalService` verifies binding and re-evaluates `PolicyEngine`, then re-enqueues the workflow step to the worker queue rather than executing it inline from the approval API.
5. **Worker Execution Identity**: Scheduled and event-triggered workflows execute under `system_worker`. Manual initiation records and authorizes the initiating manager separately without impersonation.
6. **Scheduler Ownership**: Scheduler ticks run inside the existing `AutonomousWorkerService` run loop using PostgreSQL `FOR UPDATE SKIP LOCKED` concurrency control.

