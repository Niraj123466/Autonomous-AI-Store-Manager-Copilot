# Phase 2: Capability Discovery & Execution Flow

> **Phase**: Phase 2 — Design-Only Specification (Zero Code, SQL, Migration, or Git Changes)
> **Status**: Proposed Design for Review
> **Scope**: End-to-End 10-Step Planner-to-Execution Lifecycle, MCP Registration Flow, Approval Lifecycle, and Failure Handling

---

## 1. End-to-End Capability Discovery & Execution Flow

```mermaid
sequenceDiagram
    autonumber
    actor Manager as Store Manager / Admin
    participant API as Copilot / Workflow API
    participant Guard as Guardrails & Context
    participant Planner as Autonomous Planner (LangGraph)
    participant Reg as Universal Capability Registry
    participant Policy as Deterministic Policy Engine
    participant AppGate as ActionProposal / HApprovalService
    participant Exec as Controlled Execution Engine
    participant Audit as AuditLog + PolicyEvalLog

    Manager->>API: 1. Submit NL Request (or Trigger Activity)
    API->>Guard: Validate input + Establish security_ctx
    API->>Planner: 2. Identify required operations & intent
    Planner->>Reg: 3. list_for_planner(ctx, department, intent)
    Reg-->>Planner: 4. Enabled capability schemas (descriptions wrapped)
    Planner-->>API: 5. Proposed Execution Plan / ActionProposalDraft
    API->>Policy: 6. evaluate(actor, scope, capability_version, args)
    alt Outcome == DENY
        Policy-->>Audit: Record policy.denied
        API-->>Manager: 7a. Return deterministic denial reason
    else Outcome == REQUIRE_APPROVAL
        Policy-->>AppGate: 7b. Create ActionProposal + HApprovalRequest
        AppGate-->>Manager: Await formal Manager/Admin H-Approval
        Manager->>AppGate: Approve with reason
        AppGate->>Policy: Re-evaluate before execution
    else Outcome == ALLOW / ALLOW_WITH_CONSTRAINTS
        Policy-->>API: 7c. Authorized (with constraints)
    end
    API->>Exec: 8. Dispatch via source adapter (Internal / MCP / Analytics)
    Exec->>Exec: 9. Run DB read-back or MCP verification hook
    Exec-->>Audit: 10. Persist verification_evidence + AuditLog
    API-->>Manager: Return verified result & artifacts
```

---

## 2. Step-by-Step Lifecycle Walkthrough

1. **Manager Submits Natural-Language Request**: `POST /api/v1/copilot/conversations/{id}/messages` validates JWT/session (`security_ctx.authenticate_session`), establishes transaction-bound `security_ctx.set_context(...)`, and runs `copilot_guardrails` (hard-blocking high-confidence prompt injection).
2. **Planner Identifies Required Operation**: `CopilotGraph` classifies intent (`information_retrieval`, `analysis`, `planning`, `action`, `activity_draft`) without executing any write tools.
3. **Registry Discovers Matching Capabilities**: `CapabilityRegistryService.list_for_planner(ctx)` returns **only** `Enabled` capabilities (`version_status = 'published'`, `is_enabled = True`, `health_status IN ('healthy', 'degraded')`) matching caller's role and store/org scope.
4. **Capability Schemas Retrieved**: Planner receives `capability_key`, sanitized `<untrusted_data>` description, and `input_schema_json` (plus `output_schema_json` for multi-step plan linking).
5. **Planner Creates Proposed Execution Plan**:
   - For `read_only` capabilities: Planner may invoke `execute_read_tool` up to 3 rounds inside `_run_read_only_tool_loop`.
   - For `analytics` capabilities: Planner drafts SQL -> `sqlglot` AST validator -> `app_runtime` issues 30s single-use CSPRNG hash-only ticket -> `analytics_readonly` dedicated pool claims ticket and executes `WITH (security_invoker = true)` query.
   - For `write` capabilities / multi-step plans: Planner emits structured `ActionProposalDraft` or `WorkflowPlanDraft` without executing any side effects.
6. **Policy Engine Evaluates Each Capability**: Before invoking `PolicyEngine.evaluate(request)`, the backend runs `PolicyContextBuilder` + `FinancialResolver` to snapshot simulated time, store timezone, pause fences, capability health, MCP `tenant_context_mode`, and authoritative financial values (never trusting LLM-supplied prices/costs). `PolicyEngine.evaluate(request)` then deterministically evaluates the pre-resolved `PolicyEvaluationRequest` with zero LLM or DB calls.
7. **Denied or Approval-Required Operations Handled**:
   - `DENY` -> Immediate rejection, `policy_evaluation_logs` + `audit_logs` recorded.
   - `REQUIRE_APPROVAL` -> `HApprovalRequest` created (`pending`) and cryptographically bound to `(capability_definition_id, capability_version_id, canonical_arguments_hash, organization_id, store_id, requested_by_user_id, policy_evaluation_id)`; `ActionProposal` (`awaiting_h_approval`) or `WorkflowExecutionStep` (`awaiting_approval`) pauses until formal approval. If any bound value changes before execution, the old approval is **invalidated** (`h_approval.invalidated`) and cannot be reused.
   - `ALLOW_WITH_CONSTRAINTS` -> Interactive chat confirmation (`pending_confirmation`) or constrained autonomous execution (`max_quantity_cap`, `require_db_read_back`).
8. **Authorized Operations Execute Through Controlled Execution Engine**:
   - Dispatches by `capability_source`:
     - `internal`: Invokes domain adapter (`WMS`, `ERP`, `HR`, `POS`, `TaskDesk`) with `idempotency_key`.
     - `mcp`: Validates pinned DNS/IP (`MCPUrlValidator`), injects tenant context per `mcp_servers.tenant_context_mode` (fail-closed if `'unconfigured'`), calls `StreamableHttpMCPTransport` (`allow_retries=False` for writes).
     - `analytics`: Dedicated `analytics_readonly` pool + ticket claim.
     - `platform`: `HApprovalService`, `ArtifactService`, `NotificationService`.
9. **Results Are Verified**:
   - `db_read_back`: Queries PostgreSQL (`StockMovement`, `PurchaseOrder`, `ServiceTicket`, etc.) to confirm state change persisted.
   - `mcp_verification_hook`: Calls optional read-back verification tool or marks `reconciliation_required` if outcome is indeterminate after crash/timeout.
10. **Execution & Decisions Are Audited**: Append-only `audit_logs` + `policy_evaluation_logs` record actor, `capability_version_id`, `spec_hash`, redacted arguments, policy outcome, and verification evidence.

---

## 3. MCP Capability Registration Flow

```mermaid
flowchart LR
    Admin["Administrator"] -->|"1. Register Server"| Srv["mcp_servers\n(tenant_context_mode = 'unconfigured')"]
    Admin -->|"2. Configure Context Mode\n& Validate Connection"| Val["MCPUrlValidator (SSRF)\n+ initialize (2026-07-28)"]
    Val -->|"3. Discover Tools"| Disc["tools/list -> MCPSchemaValidator\n(Draft 2020-12/07, <=64KiB, SHA-256)"]
    Disc -->|"4. Register + Validate"| Reg["capability_definitions + capability_versions\n(Default: write, high risk, is_enabled=False)"]
    Admin -->|"5. Approve Governance\n(allowed_roles, requires_h_approval, risk)"| Auth["Authorized\n(version_status='published')"]
    Auth -->|"6. Enable Capability"| En["Enabled\n(is_enabled=True, healthy)"]
    Disc -.->|"Schema Hash Drift Detected"| Drift["Auto-Disable + New Draft Version\n+ Revert to Pending Approval"]
```

---

## 4. Approval Lifecycle (Unified ActionProposal & WorkflowStep)

```mermaid
stateDiagram-v2
    [*] --> policy_evaluated: PolicyEngine.evaluate()
    policy_evaluated --> denied: Outcome == DENY
    policy_evaluated --> pending_confirmation: Outcome == ALLOW_WITH_CONSTRAINTS (Chat Confirm)
    policy_evaluated --> awaiting_h_approval: Outcome == REQUIRE_APPROVAL
    policy_evaluated --> executing: Outcome == ALLOW (Autonomous A-Type)

    pending_confirmation --> awaiting_h_approval: Confirmed (if Policy requires H)
    pending_confirmation --> executing: Confirmed (A-Type)
    pending_confirmation --> rejected: User Rejects
    pending_confirmation --> expired: TTL Elapsed

    awaiting_h_approval --> h_approved: HApprovalService.approve_and_execute()
    awaiting_h_approval --> invalidated: Bound Value Mutated (Version/Args/Policy)
    awaiting_h_approval --> rejected: HApprovalService.reject_approval()
    awaiting_h_approval --> expired: H-Approval TTL Elapsed

    h_approved --> executing: Verify Binding + Re-evaluate PolicyEngine + Atomic Claim
    executing --> verifying: Capability Executed
    verifying --> completed: Verification Passed
    executing --> reconciliation_required: Indeterminate Outcome / Lease Expired
    reconciliation_required --> completed: Operator Reconcile (Confirm)
    reconciliation_required --> failed: Operator Reconcile (Mark Failed)
```

---

## 5. Failure & Edge-Case Handling Matrix

| Failure Scenario | Detection Point | Platform Behavior | Audit & Recovery |
|---|---|---|---|
| **Missing capability** | Registry lookup (`list_for_planner` / `get_enabled_version`) | Planner informs user capability is unavailable; never hallucinates execution. | `capability.not_found` logged if referenced by workflow. |
| **Invalid input** | `jsonschema.validate` against `input_schema_json` | Rejected pre-policy & pre-execution (`422` / `CopilotValidationError`). | `capability.validation_failed` with sanitized field errors. |
| **Unavailable MCP server** | `capability_health` (`unreachable` / `circuit_open`) or transport timeout | Excluded from Planner; Policy Engine returns `DENY`; write calls **never** auto-retried. | Updates `capability_health.consecutive_failures`; indeterminate writes -> `reconciliation_required`. |
| **Conflicting tenant context** | `security_ctx.set_context` or MCP `validated_argument` check | Rejects conflicting `store_id`/`organization_id` immediately (never silently overwrites). | `authz.denied` / `mcp.context_conflict` in `audit_logs`. |
| **Policy denial** | `PolicyEngine.evaluate()` returns `DENY` | Execution blocked; no `ActionProposal` or step execution occurs. | `policy_evaluation_logs` + `policy.denied` in `audit_logs`. |
| **Approval rejection / expiry** | `HApprovalService.reject_approval` or `expires_at <= now` | Linked `ActionProposal` / `WorkflowExecutionStep` transitions to `rejected` / `expired` / `cancelled`. | `copilot.h_approval.rejected` / `expired` in `audit_logs`. |
| **Partial workflow failure** | Step `N` fails or enters `reconciliation_required` after Step `1..N-1` completed | `workflow_executions` halts downstream dependent steps, preserves completed step `verification_evidence_json`, and enters `failed` or `reconciliation_required`. | Operator inspects step-level evidence; no silent rollback of external side effects. |

