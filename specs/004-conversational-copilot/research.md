# Research & Architecture Decisions: Conversational Copilot

**Feature**: `004-conversational-copilot`  
**Date**: 2026-12-17  
**Spec**: [spec.md](file:///Users/nirajvaijinathmore/Desktop/autonomous-store-manager/specs/004-conversational-copilot/spec.md)

---

## 1. LangGraph Orchestration & Node/Edge Decomposition (`ADR-013`, `ADR-037`)

- **Decision**: Implement a single, inspectable `CopilotGraph` using `langgraph.graph.StateGraph` with an explicit `CopilotState` schema and conditional routing across 6 specialized nodes:
  1. `load_context_and_catalog`: Resolves caller scope (`AuthenticatedContext`), loads recent `ConversationMessage` history (bounded window, e.g., last 20 messages), and builds two separated tool catalogs: `read_tools` (Feature 002 read methods + Feature 003 `read_only` active healthy MCP tools) and `write_tools` (Feature 002 `AUT-11`/`12`/`13`/`22`/`30` capabilities + Feature 003 `write` active healthy MCP tools).
  2. `guardrail_and_intent`: Evaluates domain boundaries (`SEC-01`) and classifies intent into `information_retrieval`, `analysis`, `planning`, `action`, `clarification`, or `out_of_domain` via `LLMProvider.generate_structured`.
  3. `retrieve_or_analyze`: Handles `information_retrieval` and `analysis`. Bound **only** to `read_tools` (bounded loop, max 5 tool-call rounds). Calls deterministic Python KPI calculators (`kpi_calculator.py`) for sales-vs-target, basket value, stock/reorder checks, staffing coverage, and task ranking before synthesizing the final response.
  4. `plan_node`: Handles `planning`. Bound **only** to `read_tools`. Produces a structured plan with steps, dependencies, and explicit A/H approval notes—zero write execution.
  5. `propose_action_node`: Handles `action`. Validates the requested write capability against `write_tools`, validates parameters against JSON Schema/Pydantic, checks preconditions and H-type policy (`AUT-12`, `AUT-13`, or MCP `action_policy_json`), and constructs an `ActionProposal` payload (persisted as `pending_confirmation` by `CopilotService`). Never executes writes during the chat turn.
  6. `clarify_or_decline_node`: Handles `clarification` (targeted question for missing SKU/warehouse/quantity/dates) and `out_of_domain` / excluded-activity requests (polite refusal, zero tools invoked).
- **Rationale**: Separating `read_tools` from `write_tools` at the graph-node level structurally guarantees that `information_retrieval`, `analysis`, and `planning` paths cannot invoke write tools—even if the LLM is tricked by prompt injection. Keeping one central graph with specialized nodes avoids unnecessary multi-agent proliferation (Constitution Principle III).
- **Persistence & Restart Boundary**: Single-turn LangGraph execution state is intentionally **ephemeral** (no `langgraph-checkpoint-postgres` or custom graph checkpoint tables; LangGraph checkpoint persistence is not a mandatory Master SRS requirement). Restart durability is achieved by persisting `Conversation`, `ConversationMessage`, `ActionProposal`, `HApprovalRequest`, and `TransferRequest` in PostgreSQL. On restart, conversation context is rebuilt from persisted `ConversationMessage` rows, pending proposals/approvals and `executing` actions remain queryable/reconcilable, and any interrupted in-progress LLM graph turn is restarted rather than resumed from an intermediate graph node.
- **Alternatives Considered**:
  - *Multi-agent supervisor with separate LLM-backed sub-agents per domain*: Rejected for Feature 004 due to higher latency, token cost, and unnecessary complexity (`ADR-037`).
  - *Single ReAct loop with all tools bound*: Rejected because it relies on prompt instructions to prevent accidental writes during read-only/planning turns.

---

## 2. LLM Provider Abstraction & Gemini Adapter (`ADR-020`)

- **Decision**: Define a provider-agnostic `LLMProvider` Protocol in `backend/src/app/adapters/llm/base.py` with two core methods:
  - `generate_structured(messages, response_schema, *, system_instruction, timeout_seconds) -> LLMStructuredResult`
  - `generate_with_tools(messages, tools, *, system_instruction, timeout_seconds) -> LLMToolResult`
  Implement `GeminiLLMProvider` using the official `google-genai` Python SDK (configured via `Settings.gemini_api_key`, `Settings.gemini_model` defaulting to `gemini-2.5-flash`, and `Settings.llm_timeout_seconds = 30.0`), with bounded retries (max 2 retries on transient 429/503 with exponential backoff). Provide `MockLLMProvider` for deterministic offline `pytest` suites.
- **Rationale**: Decouples LangGraph orchestration from Gemini SDK types, satisfies `ADR-020`, and ensures `pytest` runs deterministically without external network calls or API keys.
- **Alternatives Considered**:
  - *Direct `langchain-google-genai` coupling inside graph nodes*: Rejected because it leaks vendor-specific message/tool types into core orchestration and complicates future provider swaps.

---

## 3. Feature 003 `MCPTransport.call_tool` & Governed Execution Boundary

- **Decision**: Extend `MCPTransport` ABC (`backend/src/app/adapters/mcp/base.py`) with `call_tool(params: MCPConnectionParams, *, tool_name: str, arguments: dict[str, Any]) -> MCPToolCallResult` and implement it in `StreamableHttpMCPTransport` (`2026-07-28` JSON-RPC `tools/call`), reusing existing SSRF IP pinning, encrypted/env-ref credential resolution, and bounded timeouts.
  - Read-only MCP tools (`effective_classification == "read_only"`) allow bounded retries (using server `max_retries`).
  - Write MCP tools (`effective_classification == "write"`) allow **0 automatic retries** on ambiguous network errors/timeouts to prevent duplicate remote mutations; ambiguous outcomes transition to `reconciliation_required`.
  - Truncate/bound raw MCP tool response text (e.g., max 32 KB) before passing to the LLM.
- **Rationale**: Preserves Feature 003's single governed transport boundary (`INT-03`, `INT-04`, `INT-05`) and prevents the copilot from making ad-hoc HTTP calls.

---

## 4. Prompt-Injection Threat Model & Domain Guardrails (`SEC-01`, `SEC-02`)

- **Decision**: Implement defense-in-depth across three layers:
  1. **Domain Guardrail (`SEC-01`)**: `guardrail_and_intent` checks every user turn against supermarket operations and supporting general business reasoning/calculations before any tool is bound or called.
  2. **Structural Untrusted-Data Isolation (`SEC-02`)**: System instructions are passed strictly in `system_instruction`. User messages, Feature 002 text fields (complaint descriptions, SKU names/notes), and Feature 003 MCP tool descriptions/results are wrapped in explicit `<untrusted_data source="...">...</untrusted_data>` XML-style delimiters with sanitization (stripping control characters and bounding length).
  3. **Deterministic Backend Enforcement**: Every LLM-proposed tool call is treated as an untrusted proposal and revalidated by `CopilotToolExecutor`:
     - Tool exists in the caller's current authorized healthy catalog.
     - Caller RBAC (`Administrator`/`Manager`) and `organization_id`/`store_id` scope match.
     - Arguments validate against `input_schema_json` (`jsonschema`) / Pydantic.
     - Write tools are blocked in read-only/planning nodes and require persisted `ActionProposal` confirmation.
- **Rationale**: Prompt-level isolation reduces model susceptibility, while deterministic backend validation guarantees security boundaries even under successful model manipulation.

---

## 5. Two-Phase `ActionProposal` Execution & Crash Reconciliation

- **Decision**: Implement an outbox-inspired two-phase state machine on `action_proposals` (without a `'confirmed'` enum value):
  1. **Propose**: Persist `ActionProposal` in `pending_confirmation` with `idempotency_key` (UUID/hash) and `expires_at` (default 15 minutes).
  2. **Confirm (Atomic Claim)**:
     - **Non-H actions** (`requires_h_approval = false`): `UPDATE action_proposals SET status = 'executing', executing_started_at = now() WHERE id = :id AND status = 'pending_confirmation' AND expires_at > now() RETURNING *`.
     - **H actions** (`requires_h_approval = true`): Atomically transition `pending_confirmation` → `awaiting_h_approval`, prepare the domain request (`PurchaseRequisition` in `'pending'` or `TransferRequest` in `'pending'`), and create the linked `HApprovalRequest` (`approval_status = 'pending'`, `execution_status = 'not_started'`). Only after formal H approval does `HApprovalService` transition `ActionProposal` from `awaiting_h_approval` → `executing`.
  3. **Execute & Verify**: Re-validate authz, preconditions, and MCP tool health; execute target operation passing `idempotency_key` / `reference_id`; verify resulting state in the target system (Constitution Principle IX); transition to `completed` with `verification_evidence_json`.
  4. **Crash Reconciliation**: If the process crashes while `status == 'executing'`, `POST /api/v1/copilot/proposals/{id}/reconcile` queries the target system by `idempotency_key`/`reference_id` (for Feature 002 adapters) to recover `completed` + evidence, or preserves `reconciliation_required` when remote MCP/external state cannot be determined—never blindly re-executing a potentially committed non-idempotent write.
- **Rationale**: PostgreSQL transactions cannot span remote HTTP MCP calls; atomic claim + `idempotency_key` + reconciliation prevents duplicate mutations and silent data loss.

---

## 6. Reusable `HApprovalRequest` & H-Type Approval Preservation (`AUT-12`, `AUT-13`, `ADR-006`)

- **Decision**: Separate formal H-type approval (`HApprovalRequest` + `HApprovalService`, outside LangGraph nodes and reusable by Feature 006 background workflows) from chat `ActionProposal` confirmation:
  - `AUT-11` [A] (shelf replenishment), `AUT-22` [A] (customer complaint/service ticket), `AUT-30` [A] (overdue task reminder/escalation): Confirming the chat `ActionProposal` transitions `pending_confirmation` → `executing`, runs the simulated adapter action, and verifies the created/updated record.
  - `AUT-12` [H] (low total stock purchase requisition): Confirming the chat `ActionProposal` calls `ERPAdapter.create_requisition(..., requisition_ref=idempotency_key)` creating a Feature 002 `PurchaseRequisition` with its existing valid status `'pending'` (no schema change to `purchase_requisitions`) and creates a linked `HApprovalRequest` (`target_type='purchase_requisition'`). No `PurchaseOrder` is created before formal H approval. After formal approval, `HApprovalService` revalidates preconditions, updates the requisition and creates the `PurchaseOrder` via `ERPAdapter`, and verifies the persisted PO.
  - `AUT-13` [H] (local shortage inter-warehouse transfer): Introduce an additive `transfer_requests` table (`TransferRequest`) and `WMSAdapter` operations (`create_transfer_request`, `get_transfer_request`, `list_transfer_requests`, `update_transfer_request_status`) owned by `WMSAdapter`. Confirming the chat `ActionProposal` creates a `TransferRequest` in `'pending'` status (zero `InventoryBalance` or `StockMovement` mutations) and a linked `HApprovalRequest` (`target_type='transfer_request'`). Only after formal H approval does `HApprovalService` invoke `WMSAdapter.transfer_stock` and verify the resulting `StockMovement` and `InventoryBalance`.
  - **Approver Authority**: Follow existing Manager (within `store_id` + `organization_id`) and Administrator (within `organization_id`) authorization policy without silently introducing self-approval restrictions (`ADR-045`).
- **Rationale**: Preserves exact `ADR-005` / `ADR-006` / Constitution Principle VII boundaries, reuses Feature 002's existing `PurchaseRequisition` contract, keeps WMS as owner of `TransferRequest`, and provides a single reusable approval service for Features 004 and 006.

