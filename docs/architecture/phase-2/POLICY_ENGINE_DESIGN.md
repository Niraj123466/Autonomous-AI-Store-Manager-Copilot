# Phase 2: Deterministic Policy Engine Design

> **Phase**: Phase 2 — Design-Only Specification (Zero Code, SQL, Migration, or Git Changes)
> **Status**: Proposed Design for Review
> **Scope**: Deterministic Authorization, Autonomy & Approval Rules, Financial/Inventory Thresholds, and Worker Integration

---

## 1. Core Principles & Reproducibility

1. **Pure, Deterministic & Reproducible**: `PolicyEngine.evaluate(request: PolicyEvaluationRequest) -> PolicyDecision` is a pure function over a fully pre-resolved `PolicyEvaluationRequest`. It makes **zero LLM calls, zero database queries, zero clock calls (`datetime.now()`), and zero external service calls**. Identical `PolicyEvaluationRequest` inputs always produce identical `PolicyDecision` outputs.
2. **Pre-Resolution Boundary**: Before calling `PolicyEngine.evaluate(request)`, the caller (`CopilotService`, `HApprovalService`, or `WorkflowEngine`) invokes `PolicyContextBuilder` + `FinancialResolver` to snapshot simulated time, store timezone, pause fences, capability health, MCP `tenant_context_mode`, active `policy_definitions`, and authoritative financial values.
3. **LLM Never Decides Authorization**: The LLM Planner may propose a capability and extract arguments, but it **never** sets `PolicyDecision`, `autonomy_tier`, `requires_h_approval`, `scope_mode`, or `store_id`.
4. **Fail-Closed**: Missing policy context, invalid `PolicyRecord` / `policy_definitions` JSONB, `tenant_context_mode = 'unconfigured'`, unresolved mandatory financial values, or capability `unavailable` always evaluates to `DENY` (or `REQUIRE_APPROVAL` for unresolved non-capped financial reads/writes as specified).
5. **Preserve Legacy Semantics**: All existing `A`-type (`AUT-11`, `AUT-22`, `AUT-30`) and `H`-type (`AUT-12`, `AUT-13`) approval rules are preserved without weakening.

### 1.1 `PolicyEvaluationRequest` Contract
Every call to `PolicyEngine.evaluate(request)` receives an immutable `PolicyEvaluationRequest` containing:
- `actor`: `user_id`, `role`, `permissions`
- `scope`: `organization_id`, `store_id`, `scope_mode`
- `channel`: `'copilot' | 'autonomous_worker' | 'api'`
- `capability`: `capability_definition_id`, `capability_version_id`, `capability_key`, `spec_hash`, `rw_classification`, `side_effect_class`, `risk_level`, `autonomy_eligibility`, `scope_support`, `idempotency_mode`, `verification_mode`, `required_permissions`
- `health_snapshot`: `health_status`, `consecutive_failures`, `circuit_open_until`
- `mcp_context_snapshot`: `tenant_context_mode` (nullable if non-MCP)
- `environment_snapshot`: `evaluated_at_utc`, `simulated_store_time`, `store_timezone`, `is_monitoring_paused`, `is_autonomous_paused`
- `financial_resolution`: `valuation_basis`, `resolved_amount`, `currency`, `authoritative_source`, `resolved_at`, `calculation_inputs`
- `validated_arguments` + `canonical_arguments_hash` (`SHA-256`)
- `resolved_policies`: ordered snapshots of active `policy_definitions` (`id`, `version_number`, `spec_hash`, `rules_json`)

---

## 2. Policy Evaluation Outcomes

Every `PolicyEngine.evaluate(...)` call returns one of four explicit outcomes:

| Outcome | Meaning | Execution Engine Behavior |
|---|---|---|
| **`ALLOW`** | Fully authorized to execute immediately (e.g., `read_only` queries or `auto_eligible` low-risk autonomous steps within thresholds). | Proceeds directly to Controlled Execution Engine. |
| **`ALLOW_WITH_CONSTRAINTS`** | Authorized only if platform-enforced constraints are satisfied. | Attaches binding constraints (e.g., `require_chat_confirmation=true`, `max_quantity_cap=50`, `require_db_read_back=true`, `force_audit_visibility="admin_only"`). |
| **`REQUIRE_APPROVAL`** | Requires formal `HApprovalRequest` before execution. | Creates/links `HApprovalRequest`, pauses `ActionProposal` (`awaiting_h_approval`) or `WorkflowExecutionStep` (`awaiting_approval`). |
| **`DENY`** | Forbidden by RBAC, tenant scope, operational hours, threshold ceiling, health, or disabled capability. | Blocks execution immediately; emits `authz.denied` or `policy.denied` in `audit_logs`. |

---

## 3. Policy Evaluation Flow

```mermaid
flowchart TD
    Start["PolicyEvaluationRequest\n(Actor, Scope, CapabilityVersion, Args, Channel)"] --> S1{"1. Capability Enabled\n& Healthy?"}
    S1 -- "No" --> Deny["DENY\n(CAPABILITY_UNAVAILABLE)"]
    S1 -- "Yes" --> S2{"2. Tenant/Store Scope\n& MCP Context Valid?"}
    S2 -- "No" --> Deny2["DENY\n(SCOPE_OR_CONTEXT_VIOLATION)"]
    S2 -- "Yes" --> S3{"3. Actor Role &\nPermissions Match?"}
    S3 -- "No" --> Deny3["DENY\n(RBAC_FORBIDDEN)"]
    S3 -- "Yes" --> S4{"4. Store Pause Fence\nor Working Hours?"}
    S4 -- "Blocked" --> Deny4["DENY\n(OPERATIONAL_RESTRICTION)"]
    S4 -- "OK" --> S5{"5. Read-Only\nCapability?"}
    S5 -- "Yes" --> Allow["ALLOW"]
    S5 -- "No (Write)" --> S6["6. Resolve Policy Precedence\n(Store > Org > Capability > Default)"]
    S6 --> S7{"7. Hard Ceiling\nExceeded?"}
    S7 -- "Yes" --> Deny5["DENY\n(THRESHOLD_EXCEEDED)"]
    S7 -- "No" --> S8{"8. H-Approval\nRequired?"}
    S8 -- "Yes (Contract, Financial/Qty\nThreshold, or Unverified MCP)" --> ReqApp["REQUIRE_APPROVAL\n(HApprovalRequest)"]
    S8 -- "No" --> S9{"9. Interactive Chat\nor Verification Constraints?"}
    S9 -- "Yes" --> AllowC["ALLOW_WITH_CONSTRAINTS\n(e.g., confirm + read_back)"]
    S9 -- "No" --> Allow2["ALLOW\n(Autonomous A-Type)"]
```

---

## 4. Evaluation Dimensions & Precedence

### 4.1 Policy Precedence & `allow_store_relaxation` Rules
1. **Non-Overridable Platform Invariants** (cannot be relaxed by any org or store policy):
   - Cross-org / cross-store tenant isolation (`security_ctx`, composite FKs, RLS).
   - `mcp_servers.tenant_context_mode == 'unconfigured'` -> `DENY`.
   - `capability.rw_classification == 'write'` in Copilot read-only loop -> `DENY`.
   - `autonomy_eligibility == 'manual_only'` in autonomous worker -> `DENY`.
   - `non_idempotent` writes force `max_retries = 0`.
   - Unverified external MCP writes cannot auto-execute without `H`-approval.
   - `AUT-12` and `AUT-13` `H`-approval requirements cannot be weakened.
   - `Manager` role cannot approve/enable org-wide capabilities or authorize `allow_store_relaxation`.
2. **Organization-Level Policy** (`store_id IS NULL`)
3. **Store-Level Policy** (`store_id = current_store_id`)
4. **Capability Contract Defaults** (`capability_versions`)
5. **Global Safe Default** (Fail-closed / `REQUIRE_APPROVAL` for writes)

**Exact Scope of `allow_store_relaxation`**:
- **What it CAN relax**: Only when an **Administrator** explicitly sets `allow_store_relaxation = True` (with org-defined `[min, max]` bounds) on an Organization `policy_definitions` row, a Store-level policy may adjust configurable operational parameters within those bounds (e.g., raising a store's `max_auto_replenish_qty` from 20 to 30 within an org ceiling of 50, or shifting store `allowed_hours_window` by 1 hour).
- **What it CANNOT relax**: Any Platform Invariant, RBAC `required_permissions` / `allowed_roles`, `H`-approval requirements on `AUT-12`/`AUT-13` or `high`/`critical` risk writes, or org hard ceilings.
- **Authorization & Audit**: Only an `Administrator` can enable `allow_store_relaxation = True` on an Org policy. Every applied store relaxation records `policy.store_relaxation.applied` in `audit_logs` and `policy_evaluation_logs` with `org_policy_id`, `store_policy_id`, `actor_user_id`, and `justification`.

### 4.2 Authoritative Financial Resolution (Zero Trust in LLM Values)
`FinancialResolver` resolves all monetary values from PostgreSQL **before** `PolicyEngine.evaluate(request)` runs—LLM-supplied `unit_price`, `total_amount`, or `estimated_cost` arguments are **never** trusted:

| Operation / Domain | `valuation_basis` | Authoritative PostgreSQL Source | Fallback if Missing |
|---|---|---|---|
| **POS / Sales / Revenue** | `selling_price` | `skus.unit_price` (or `pos_transactions` / `sales_records` for historical reads) | Fail closed (`DENY`) |
| **Procurement (`AUT-12`, PO/Requisition)** | `purchase_cost` / `supplier_quotation` | Most recent non-cancelled `purchase_orders.unit_cost` for `(store_id, sku_id, supplier_id)` (or future supplier quotation table). **Never assumes `skus.unit_price` selling price equals purchase cost.** | `valuation_basis = 'unresolved'` -> forces `REQUIRE_APPROVAL` |
| **Inter-Warehouse Transfer (`AUT-13`)** | `purchase_cost` (or `selling_price` if policy-tagged) | Authoritative `purchase_orders.unit_cost` (or `skus.unit_price` only when policy explicitly specifies retail valuation) | Forces `REQUIRE_APPROVAL` |
| **Pricing / Markdowns** | `selling_price` | `(skus.unit_price - proposed_new_price) * affected_on_hand_qty` | Fail closed (`DENY`) |
| **External MCP Financial Writes** | `external_authoritative` / `unresolved` | Verified local SKU/PO lookup if SKU-bound; otherwise `unresolved` | Forces `REQUIRE_APPROVAL` |

Every evaluation records `resolved_amount`, `currency`, `valuation_basis`, `authoritative_source` (table + record ID), `resolved_at`, and `calculation_inputs` in `policy_evaluation_logs.financial_evidence_json`.

### 4.3 Dimensions Evaluated
- **User Role & Permissions**: `Administrator`, `Manager`, or `system_worker` checked against `capability_versions.required_permissions` (fixing the unenforced `allowed_roles` gap).
- **Organization & Store Scope**: `scope_support` (`store_required`, `org_or_store`, `org_only`) validated against `scope_mode` and `store_id`.
- **Financial Thresholds**: Evaluates `financial_resolution.resolved_amount` against `max_auto_approve_amount` and `hard_max_amount`.
- **Inventory & Procurement Limits**: Evaluates `quantity` against `max_transfer_qty`, `max_order_qty`, `max_adjustment_qty`.
- **Department-Specific Rules**: E.g., `finance_profitability` and `pricing_promotions` may require `Administrator` role or `H`-approval above defined margin-impact thresholds.
- **Working Hours & Operational Restrictions**: Evaluates pre-resolved `environment_snapshot.simulated_store_time` (in `store_timezone`) against `allowed_hours_window`, plus `is_monitoring_paused` / `is_autonomous_paused`.
- **Capability Health & Verification**: `unavailable` / `circuit_open` -> `DENY`. `degraded` -> `ALLOW_WITH_CONSTRAINTS` (`allow_retries=False`, `require_verification=True`).

---

## 5. Autonomy & Approval Classification Matrix

| Operation Category | Examples | Interactive Copilot Outcome | Autonomous Worker Outcome |
|---|---|---|---|
| **1. Read-Only Capabilities** | `sim.pos.get_daily_summary`, `analytics.query.execute`, `monitoring_list_findings` | `ALLOW` | `ALLOW` |
| **2. Low-Risk Reversible Writes** | `AUT-11` (`replenish_shelf`), `AUT-22` (`create_ticket`), `AUT-30` (`escalate_task` / reminder) | `ALLOW_WITH_CONSTRAINTS` (`require_chat_confirmation = True`, `A`-type) | `ALLOW` (within cooldown & qty limits, `A`-type) |
| **3. High-Risk or Irreversible Writes** | `wms.adjust_inventory` (large shrinkage), `hr.update_shift_status` (cancel shift) | `REQUIRE_APPROVAL` (`H`-type) | `REQUIRE_APPROVAL` (`H`-type) |
| **4. Financially Sensitive Operations** | `AUT-12` (`create_requisition` -> PO), `AUT-13` (`create_transfer_request`), pricing markdowns | `REQUIRE_APPROVAL` (`H`-type) | `REQUIRE_APPROVAL` (`H`-type) |
| **5. External Side-Effect Operations** | External MCP write tools (`mcp.<server>.<tool>`) | `REQUIRE_APPROVAL` if `requires_h_approval` or `high`/`critical` risk; else `ALLOW_WITH_CONSTRAINTS` (chat confirm) | `REQUIRE_APPROVAL` unless idempotent + verified + policy explicitly permits `auto_execute` |

### Preserving Existing `MON-*` & `AUT-*` Semantics
- **`AUT-11`, `AUT-22`, `AUT-30` (`A`-type)**: Remain autonomous in `AutonomousWorkerService` and chat-confirmed in `CopilotService` (`ALLOW_WITH_CONSTRAINTS(require_chat_confirmation=True)`).
- **`AUT-12`, `AUT-13` (`H`-type)**: Always evaluate to `REQUIRE_APPROVAL` regardless of quantity unless an Administrator explicitly configures a future org/store threshold policy *and* the capability's `autonomy_eligibility` permits it (which remains `h_approval_required` by default to avoid weakening existing controls).

---

## 6. Integration with Existing Governance & Execution

1. **`CopilotService` & `ActionProposal`**:
   - Before persisting `ActionProposal`, `CopilotService` invokes `PolicyEngine.evaluate(...)`.
   - If `DENY`: no `ActionProposal` is created; turn returns policy denial reason and emits `policy.denied`.
   - If `REQUIRE_APPROVAL`: `ActionProposal.requires_h_approval = True` (authoritatively set by `PolicyEngine`, not LLM).
   - If `ALLOW_WITH_CONSTRAINTS`: constraints (e.g., `require_chat_confirmation`, `require_db_read_back`) are attached to `ActionProposal` and re-evaluated on `confirm_proposal()`.
2. **`HApprovalService` & `HApprovalRequest`**:
   - `HApprovalService` remains the single formal approval gate for both `ActionProposal` and `WorkflowExecutionStep`.
   - On `approve_and_execute()`, `PolicyEngine.evaluate(...)` is **re-run** before execution to ensure policies, capability health, or user status haven't changed since the approval was requested.
3. **`AutonomousWorkerService` / `WorkflowEngine`**:
   - Before claiming/executing each `workflow_execution_steps` row, the worker calls `PolicyEngine.evaluate(...)`.
   - `REQUIRE_APPROVAL` transitions the step to `awaiting_approval` and creates `HApprovalRequest` (`workflow_execution_step_id`).
4. **Audit Logs (`audit_logs` + `policy_evaluation_logs`)**:
   - Every evaluation records a deterministic `policy_evaluation_logs` entry (and `audit_logs` event on `DENY` or `REQUIRE_APPROVAL`) with `policy_version_id`, `outcome`, `matched_rule_ids`, and `reason_code`.

