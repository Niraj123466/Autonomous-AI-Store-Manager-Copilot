# Codebase Walkthrough — Feature 004: Conversational Copilot

## 1. LangGraph Workflow, Nodes & Conditional Transitions

Implemented in `backend/src/app/services/copilot_graph.py` (`CopilotGraph`) using `langgraph.graph.StateGraph` with an ephemeral single-turn `CopilotState` (no `langgraph-checkpoint-postgres` or checkpoint tables; interrupted in-progress LLM turns are restarted cleanly from persisted `ConversationMessage` history).

```text
START
  └─> load_context_and_catalog   (builds read_tools & write_tools; scans injection signals)
        └─> guardrail_and_intent (deterministic domain/excluded check + LLM IntentClassification)
              ├─[out_of_domain / clarification]──> clarify_or_decline_node ──> END
              ├─[information_retrieval / analysis]──> retrieve_or_analyze (read_tools only + KPIs) ──> END
              ├─[planning]──> plan_node (read_tools only + KPIs + missing-data surfacing) ──> END
              └─[action]──> propose_action_node (validates write_tools; returns proposal_draft) ──> END
```

## 2. LLM Reasoning vs. Backend Execution, Confirmation & Formal H-Approval

- **LLM Output is an Untrusted Proposal**: `CopilotGraph` never mutates operational tables or calls write adapters.
- **Chat Confirmation (`ActionProposal`)**: When `propose_action_node` produces a `proposal_draft`, `CopilotService.submit_message` persists an `ActionProposal` (`pending_confirmation`). Only the initiating user (`proposed_by_user_id == ctx.user_id`) can call `POST /api/v1/copilot/proposals/{id}/confirm` (`FR-017`). Organization-scoped Administrators can view (`GET`) and reject/cancel (`POST /reject`).
- **Formal H-Type Approval (`HApprovalService`)**: Located in `backend/src/app/services/h_approval_service.py` (outside LangGraph, reusable by Feature 006). For H-type capabilities (`AUT-12`, `AUT-13`, `MCP-H`), chat confirmation transitions `ActionProposal` to `awaiting_h_approval`, prepares the pending domain record, and creates an `HApprovalRequest` (`approval_status='pending'`, `execution_status='not_started'`). Formal approval via `POST /api/v1/copilot/approvals/{id}/approve` commits `approval_status='approved'` **before** starting execution and never holds a DB transaction open over remote MCP calls.

## 3. A-Type & H-Type Lifecycles for Selected 5+5 Activities

- **`AUT-11` [A]** (`sim.aut_11.replenish_shelf`): Chat confirm → `SimulatedWMSAdapter.replenish_shelf` → verified via `StockMovement` (`reference_id == idempotency_key`).
- **`AUT-22` [A]** (`sim.aut_22.create_ticket`): Chat confirm → `SimulatedTaskServiceDeskAdapter.create_ticket` → verified via `ServiceTicket` (`ticket_ref == idempotency_key`).
- **`AUT-30` [A]** (`sim.aut_30.escalate_task`): Chat confirm → `SimulatedTaskServiceDeskAdapter.update_task(..., escalate=True)` → verified via `OperationalTask.status == 'escalated'`.
- **`AUT-12` [H]** (`sim.aut_12.create_requisition`): Chat confirm → `PurchaseRequisition` (`status='pending'`) + `HApprovalRequest`. Formal approve → `update_requisition_status('approved')` + `create_purchase_order` → verified via `PurchaseOrder`.
- **`AUT-13` [H]** (`sim.aut_13.create_transfer_request`): Chat confirm → WMS `TransferRequest` (`status='pending'`, zero `InventoryBalance`/`StockMovement` mutation) + `HApprovalRequest`. Formal approve → `WMSAdapter.transfer_stock` → verified via `StockMovement` and `InventoryBalance`.

## 4. MCP Governance, Execution, Reconciliation & Security Boundaries

- **Catalog (`copilot_tool_catalog.py`)**: Consumes Feature 003 `MCPToolService.list_tools(..., approval_status='approved', is_active=True, healthy_only=True)` and verifies `server.deleted_at is None`, `server.is_active`, and `server.health_status == 'healthy'`.
- **Execution (`copilot_tool_executor.py`)**: Revalidates catalog, RBAC, scope, and `jsonschema` immediately before execution. Uses `StreamableHttpMCPTransport.call_tool(..., allow_retries=False)` for write tools (`0` blind retries on ambiguous timeouts; transitions to `reconciliation_required`).
- **Reconciliation (`POST /proposals/{id}/reconcile`)**: Queries target system by `idempotency_key` without blindly re-executing writes; preserves `reconciliation_required` (`manual_resolution_required=True`) when remote state is indeterminate.
- **Prompt-Injection Defense (`copilot_guardrails.py`)**: Wraps user messages, prior `user` history (`history_user`), retrieved operational records, MCP descriptions, and tool outputs in `<untrusted_data>` delimiters, neutralizes `</untrusted_data>` breakouts, and records `copilot.injection_suspected` / `copilot.guardrail_blocked` as `admin_only` audit events.

## 5. Retention, Expiry, Audit Independence & Configuration

- **`PolicyRecord` Authoritative TTLs**: `copilot.conversation_retention_days` (default `30d`), `copilot.action_proposal_ttl_minutes` (default `15m`), and `copilot.h_approval_ttl_minutes` (default `1440m`) resolve from `PolicyRecord` first, falling back to `Settings` (`backend/src/app/core/config.py`).
- **Retention Cleanup (`ADR-031`)**: Executed via explicit CLI `python -m app.cli purge-expired-conversations` (no unapproved background scheduler). Skips conversations with active proposals (`pending_confirmation`, `awaiting_h_approval`, `executing`, `reconciliation_required`) and leaves append-only `audit_logs` untouched.

## 6. Gemini Provider, `MockLLMProvider` & Test Strategy

- `LLMProvider` Protocol (`backend/src/app/adapters/llm/base.py`) decouples orchestration from `GeminiLLMProvider` (`google-genai`, `GEMINI_API_KEY`, `GEMINI_MODEL=gemini-2.5-flash`, `30s` timeout, max 2 transient retries).
- Offline `pytest` suites use `MockLLMProvider` and mocked `google.genai` clients (`_FakeClient`); **live Gemini API calls have not been verified in CI/offline tests** and require setting `GEMINI_API_KEY` at runtime.


---

# Feature 006 — Autonomous Execution Walkthrough

## 1. Architecture & `ADR-031` Worker Design

- **PostgreSQL-Backed Persistent Queue**: `autonomous_execution_jobs` (`0006_autonomous_execution.py`) stores jobs with `(organization_id, store_id, idempotency_key)` uniqueness, composite tenant-aware foreign keys, and `AutonomousWorkerService` (`python -m app.cli run-execution-worker`) claiming eligible `queued` jobs via `SELECT ... FOR UPDATE SKIP LOCKED` fenced by `autonomous_execution_states.status = 'active'`.
- **Stage-Specific Lease Recovery**: Expired `evaluating` leases requeue with exponential backoff up to `max_retries`; expired `executing` leases transition to `reconciliation_required` (never blindly retried); expired `verifying` leases requeue for idempotent read-back verification.
- **Pause/Resume (`DASH-02`)**: `AutonomousExecutionState` (`active` | `paused`) is independent of Feature 005's `MonitoringState`. Paused stores return `skipped_paused` on scans without enqueueing jobs and keep existing `queued` / `awaiting_*` jobs intact until resumed.

## 2. Five Selected Activities (`AUT-11`, `AUT-12`, `AUT-13`, `AUT-22`, `AUT-30`)

- **`AUT-11` [A]**: Creates/assigns `OperationalTask` and enters `awaiting_task_completion` with zero inventory mutation; `desk.task_completed` in `event_replay_service` wakes the job to `queued` (`lifecycle_stage='execution'`) for idempotent `SimulatedWMSAdapter.replenish_shelf` and `StockMovement`/`InventoryBalance` verification.
- **`AUT-13` [H] & `AUT-12` [H]**: `AUT-13`-before-`AUT-12` precedence is enforced in `AutonomousRuleEngine`/`AutonomousExecutionService` and via `uq_auto_exec_jobs_active_shortage_scope` (including `reconciliation_required`). Both reuse Feature 004 `HApprovalService` (`source_channel="autonomous_execution"`, `requested_by_user_id=None`, zero `ActionProposal` fabrication); formal approval transitions the linked job `awaiting_h_approval` → `queued` (unleased) for worker lease claiming and execution.
- **`AUT-22` [A]**: `desk.customer_complaint` replay and scheduled scans deterministically assign priority/queue/SLA and persist a linked `ServiceTicket` with `complaint_id` verification.
- **`AUT-30` [A]**: Evaluates overdue `OperationalTask` records against `SimulatedClock`, persists `SimulatedNotification` (`employee` reminders / `manager` escalations) via `TaskServiceDeskAdapter.send_notification`, increments `OperationalTask.escalation_level`/`escalated_at`, and enforces cooldowns and `max_escalation_level`.
