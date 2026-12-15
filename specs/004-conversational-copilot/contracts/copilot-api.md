# API Contracts: Conversational Copilot

**Feature**: `004-conversational-copilot`  
**Base Prefix**: `/api/v1/copilot`  
**Authentication**: All endpoints require `Authorization: Bearer <access_token>` (`AuthenticatedContext` from Feature 001).

---

## 1. Conversation Endpoints

### 1.1 `POST /api/v1/copilot/conversations`
Create a new scoped conversation.
- **Auth**: `Manager` or `Administrator`.
- **Request**:
  ```json
  {
    "title": "Dairy Inventory Review",
    "store_id": "uuid-optional-for-admin",
    "language": "en"
  }
  ```
  *Scope rule*: `Manager` `store_id` MUST match `ctx.store_id` (cross-store returns `403 AUTHZ_FORBIDDEN`).
- **Response (`201 Created`)**: `ConversationOut` (`id`, `organization_id`, `store_id`, `user_id`, `title`, `language`, `status`, `retention_expires_at`, `created_at`, `updated_at`).

### 1.2 `GET /api/v1/copilot/conversations`
List caller's active conversations (Administrators may filter by `store_id` within their `organization_id`).
- **Query params**: `store_id` (optional UUID), `limit` (1–100, default 50), `offset` (default 0).
- **Response (`200 OK`)**: `list[ConversationOut]`.

### 1.3 `GET /api/v1/copilot/conversations/{conversation_id}`
Retrieve a conversation with its ordered `ConversationMessage` history and any associated `ActionProposal` summaries.
- **Auth**: Owner (`user_id == ctx.user_id`) or `Administrator` in same `organization_id`. Cross-store/cross-user returns `403 AUTHZ_FORBIDDEN` or `404 NOT_FOUND`.
- **Response (`200 OK`)**: `ConversationDetailOut` (`conversation`, `messages`, `proposals`).

### 1.4 `DELETE /api/v1/copilot/conversations/{conversation_id}`
Soft-delete a conversation owned by the caller (or org-scoped Administrator). Does **not** delete `AuditLog` entries.
- **Response (`200 OK`)**: `{ "id": "uuid", "status": "deleted" }`.

---

## 2. Chat Turn Endpoint

### 2.1 `POST /api/v1/copilot/conversations/{conversation_id}/messages`
Submit a natural-language message to the LangGraph copilot pipeline.
- **Auth**: Conversation owner (`user_id == ctx.user_id`).
- **Request**:
  ```json
  {
    "content": "What were yesterday's total sales?",
    "idempotency_key": "optional-client-uuid"
  }
  ```
  *Validation*: Non-empty `content`, max length `4000` chars, control/null bytes stripped/rejected (`422`).
- **Response (`200 OK`)**:
  ```json
  {
    "user_message": { "id": "uuid", "role": "user", "content": "...", "created_at": "..." },
    "assistant_message": {
      "id": "uuid",
      "role": "assistant",
      "content": "...",
      "intent": "information_retrieval",
      "evidence": {
        "tools_used": ["sim.pos.get_daily_summary"],
        "kpis": { "total_sales": "4250.00" }
      },
      "action_proposal_id": null,
      "created_at": "..."
    },
    "action_proposal": null
  }
  ```
  When `intent == "action"`, `action_proposal` is populated with `status: "pending_confirmation"`, `impact_summary`, `requires_h_approval`, and `expires_at`—with **zero** state mutations executed.

---

## 3. Action Proposal Lifecycle Endpoints

### 3.1 `GET /api/v1/copilot/proposals/{proposal_id}`
Inspect a persisted `ActionProposal`.
- **Auth**: Initiating user (`proposed_by_user_id == ctx.user_id`) or `Administrator` in same `organization_id`.

### 3.2 `POST /api/v1/copilot/proposals/{proposal_id}/confirm`
Explicitly confirm a `pending_confirmation` `ActionProposal`.
- **Auth**: **Strictly** `proposed_by_user_id == ctx.user_id` (`FR-017`). Even an Administrator cannot confirm another Manager's proposal (`403 AUTHZ_FORBIDDEN`).
- **Behavior**:
  - **Non-H actions** (`requires_h_approval = false`): Atomic claim (`pending_confirmation` → `executing` where `expires_at > now()`). Executes target Feature 002 adapter or Feature 003 `MCPTransport.call_tool`, verifies source-system state, and returns `ActionProposalOut` (`status: "completed"`, `verification_evidence_json`).
  - **H-type actions** (`requires_h_approval = true`, e.g., `AUT-12`, `AUT-13`, or H-policy MCP tool): Atomically transitions `pending_confirmation` → `awaiting_h_approval`, creates the pending domain record (`PurchaseRequisition` with `status="pending"` for `AUT-12`; `TransferRequest` with `status="pending"` for `AUT-13`) and a linked `HApprovalRequest` (`approval_status="pending"`, `execution_status="not_started"`), and returns `ActionProposalOut` with `h_approval_request_id`. No `PurchaseOrder` or `StockMovement` is committed until formal H approval.
  - **Idempotency / Expiry**: If already `awaiting_h_approval`, `completed`, `executing`, or `reconciliation_required`, returns current state idempotently (`200 OK`). If expired, transitions to `expired` and returns `409 COPILOT_PROPOSAL_EXPIRED`.

### 3.3 `POST /api/v1/copilot/proposals/{proposal_id}/reject`
Reject or cancel a `pending_confirmation` `ActionProposal`.
- **Auth**: Initiating user OR `Administrator` in same `organization_id` (`FR-017`).
- **Request**: `{ "reason": "optional reason" }`
- **Response (`200 OK`)**: Updated `ActionProposalOut` (`status: "rejected"`).

### 3.4 `POST /api/v1/copilot/proposals/{proposal_id}/reconcile`
Reconcile an `ActionProposal` in `executing` or `reconciliation_required` after a crash or ambiguous remote timeout.
- **Auth**: Initiating user OR `Administrator` in same `organization_id`.
- **Request**: `{ "force_check": true }` (optional body `{}`).
- **Behavior**: Queries target system by `idempotency_key` / `reference_id`. **Never** blindly re-executes a potentially committed non-idempotent write. If the external result cannot be determined, preserves `status: "reconciliation_required"` and sets `manual_resolution_required: true`.
- **Response (`200 OK`)**:
  ```json
  {
    "proposal_id": "uuid",
    "execution_status": "completed | failed | reconciliation_required",
    "target_reference": "idempotency_key-or-target-id",
    "verification_outcome": "verified_committed | verified_not_committed | indeterminate",
    "evidence": { "source_record_id": "uuid", "checked_at": "..." },
    "manual_resolution_required": false
  }
  ```

---

## 4. Reusable H-Type Approval Endpoints (`/api/v1/copilot/approvals`)

### 4.1 `GET /api/v1/copilot/approvals` & `GET /api/v1/copilot/approvals/{approval_id}`
List or retrieve `HApprovalRequest` records within caller scope (Managers see their `store_id`; Administrators see their `organization_id`).
- **Query params** (list): `approval_status`, `execution_status`, `activity_code`, `store_id` (Admin only), `limit`, `offset`.
- **Response (`200 OK`)**: `HApprovalRequestOut` (`id`, `organization_id`, `store_id`, `activity_code`, `source_channel`, `target_type`, `target_id`, `approval_status`, `execution_status`, `payload_json`, `decided_by_user_id`, `decision_reason`, `decision_evidence_json`, `expires_at`, `decided_at`, `executed_at`, `created_at`).

### 4.2 `POST /api/v1/copilot/approvals/{approval_id}/approve`
Formally approve a `pending` `HApprovalRequest` and trigger governed execution + verification.
- **Auth**: Authorized `Manager` (matching `store_id` and `organization_id`) or `Administrator` (matching `organization_id`).
- **Request**: `{ "reason": "Approved for weekend restock" }`
- **Behavior**:
  1. Atomically claims `approval_status: 'pending' -> 'approved'` (rejects expired/decided with `409`).
  2. Transitions `execution_status: 'not_started' -> 'executing'` (and linked `ActionProposal` `awaiting_h_approval -> executing` if present).
  3. Revalidates preconditions and executes via `ERPAdapter` (`AUT-12`: updates requisition & creates `PurchaseOrder`), `WMSAdapter` (`AUT-13`: updates `TransferRequest` & calls `transfer_stock`), or `MCPTransport.call_tool`.
  4. Verifies target state (`PurchaseOrder` / `StockMovement` + `InventoryBalance`) and transitions `execution_status` & `ActionProposal.status` to `completed` (or `blocked`/`failed`/`reconciliation_required`).
- **Response (`200 OK`)**: `HApprovalDecisionOut` (`approval`: `HApprovalRequestOut`, `execution_verified`: `bool`).

### 4.3 `POST /api/v1/copilot/approvals/{approval_id}/reject`
Formally reject (or cancel) a `pending` `HApprovalRequest`.
- **Auth**: Authorized `Manager` (store scope) or `Administrator` (org scope).
- **Request**: `{ "reason": "Sufficient stock found in backroom" }`
- **Behavior**: Sets `approval_status = 'rejected'` (`execution_status` stays `'not_started'`), marks linked `PurchaseRequisition`/`TransferRequest` as `'rejected'` and linked `ActionProposal` as `'rejected'`.
- **Response (`200 OK`)**: `HApprovalRequestOut`.

---

## 5. Standard Error Envelope & Codes

All error responses use Feature 001/003's standard envelope:
```json
{
  "detail": {
    "code": "ERROR_CODE",
    "message": "Human-readable sanitized description."
  }
}
```

| HTTP Status | Error Code | Condition |
|---|---|---|
| `401` | `AUTH_UNAUTHORIZED` / `AUTH_SESSION_REVOKED` | Missing/invalid/revoked token |
| `403` | `AUTHZ_FORBIDDEN` | Cross-store, cross-org, or non-owner proposal confirmation attempt |
| `404` | `COPILOT_NOT_FOUND` | Conversation, proposal, or approval request not found in scope |
| `409` | `COPILOT_PROPOSAL_EXPIRED` / `COPILOT_PROPOSAL_STATE_CONFLICT` / `H_APPROVAL_STATE_CONFLICT` | Expired or already-decided proposal or H-approval |
| `422` | `VALIDATION_ERROR` | Empty/oversized/malformed input or schema mismatch |
| `502` / `504` | `COPILOT_LLM_UNAVAILABLE` / `MCP_TOOL_TIMEOUT` | Bounded LLM or MCP failure (0 partial writes) |

