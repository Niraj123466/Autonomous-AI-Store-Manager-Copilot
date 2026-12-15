# Data Model: Conversational Copilot

**Feature**: `004-conversational-copilot`  
**Date**: 2026-12-17  
**Migration**: `backend/alembic/versions/0004_conversational_copilot.py` (extends `0003_mcp_tool_registry`)

---

## 1. Entity Overview

Feature 004 adds **5 PostgreSQL tables** via additive migration `0004_conversational_copilot.py` (`conversations`, `conversation_messages`, `action_proposals`, `h_approval_requests`, and WMS `transfer_requests`) without modifying historical Feature 001–003 migrations. It reuses existing Feature 001–003 tables (`organizations`, `stores`, `users`, `audit_logs`, `policy_records`, `purchase_requisitions`, `inventory_balances`, `stock_movements`, `mcp_servers`, `mcp_tools`). Single-turn LangGraph execution state (`CopilotRun`) is kept ephemeral in memory (no LangGraph checkpoint tables); conversation context is rebuilt from `conversation_messages`, and interrupted in-progress LLM turns are restarted rather than resumed from an intermediate node.

```text
organizations (001) ──< stores (001) ──< conversations (004) ──< conversation_messages (004)
                              │                 │
                              │                 └──< action_proposals (004) ──> h_approval_requests (004)
                              │                                                       │
                              └──< transfer_requests (004, WMS) <─────────────────────┤
                              └──< purchase_requisitions (002, ERP) <─────────────────┘
```

---

## 2. Tables & Schemas

### 2.1 `conversations`

| Column | Type | Constraints / Default | Notes |
|---|---|---|---|
| `id` | `UUID` | `PK, default uuid4` | |
| `organization_id` | `UUID` | `FK -> organizations.id ON DELETE RESTRICT, NOT NULL` | Tenant isolation |
| `store_id` | `UUID` | `Nullable` | `NULL` allowed only for org-wide Administrator |
| `user_id` | `UUID` | `FK -> users.id ON DELETE RESTRICT, NOT NULL` | Conversation owner |
| `title` | `VARCHAR(200)` | `NOT NULL, default 'New Conversation'` | Derived/updated from first user prompt |
| `language` | `VARCHAR(16)` | `NOT NULL, default 'en'` | `COP-03` future multilingual readiness |
| `status` | `VARCHAR(32)` | `NOT NULL, default 'active'` | `CHECK (status IN ('active', 'archived', 'deleted'))` |
| `retention_expires_at` | `TIMESTAMPTZ` | `NOT NULL` | Set via `now() + retention_days` (`30d` default) |
| `deleted_at` | `TIMESTAMPTZ` | `Nullable` | Soft-delete timestamp |
| `created_at` | `TIMESTAMPTZ` | `NOT NULL, server_default now()` | |
| `updated_at` | `TIMESTAMPTZ` | `NOT NULL, server_default now()` | |

**Constraints & Indexes**:
- Composite FK: `fk_conversations_org_store` on `(organization_id, store_id) -> stores(organization_id, id)` (`ON DELETE RESTRICT`).
- Index: `ix_conversations_user_scope` on `(organization_id, store_id, user_id, status, updated_at)`.
- Index: `ix_conversations_retention` on `(retention_expires_at)` for retention purge jobs.

---

### 2.2 `conversation_messages`

| Column | Type | Constraints / Default | Notes |
|---|---|---|---|
| `id` | `UUID` | `PK, default uuid4` | |
| `conversation_id` | `UUID` | `FK -> conversations.id ON DELETE CASCADE, NOT NULL` | |
| `organization_id` | `UUID` | `FK -> organizations.id ON DELETE RESTRICT, NOT NULL` | Denormalized for strict tenant queries |
| `role` | `VARCHAR(32)` | `NOT NULL` | `CHECK (role IN ('user', 'assistant', 'system_notice'))` |
| `content` | `TEXT` | `NOT NULL` | Message body |
| `intent` | `VARCHAR(32)` | `Nullable` | `information_retrieval`, `analysis`, `planning`, `action`, `clarification`, `out_of_domain` |
| `evidence_json` | `JSONB` | `Nullable` | Structured citations, KPIs, tool-call summaries (no secrets) |
| `action_proposal_id` | `UUID` | `Nullable` | Optional link to proposed `ActionProposal` |
| `idempotency_key` | `VARCHAR(128)` | `Nullable` | Turn-level request deduplication key (`MessageCreate.idempotency_key`) |
| `created_at` | `TIMESTAMPTZ` | `NOT NULL, server_default now()` | |

**Indexes**:
- Index: `ix_conversation_messages_conv_created` on `(conversation_id, created_at)`.
- Partial Unique Index: `uq_conv_messages_conv_idem` on `(conversation_id, idempotency_key)` `WHERE idempotency_key IS NOT NULL`.

---

### 2.3 `action_proposals`

| Column | Type | Constraints / Default | Notes |
|---|---|---|---|
| `id` | `UUID` | `PK, default uuid4` | |
| `conversation_id` | `UUID` | `FK -> conversations.id ON DELETE CASCADE, NOT NULL` | |
| `message_id` | `UUID` | `FK -> conversation_messages.id ON DELETE SET NULL, Nullable` | |
| `organization_id` | `UUID` | `FK -> organizations.id ON DELETE RESTRICT, NOT NULL` | |
| `store_id` | `UUID` | `Nullable` | Must match target store scope |
| `proposed_by_user_id` | `UUID` | `FK -> users.id ON DELETE RESTRICT, NOT NULL` | Only this user may confirm (`FR-017`) |
| `tool_source` | `VARCHAR(32)` | `NOT NULL` | `CHECK (tool_source IN ('simulated_adapter', 'mcp_tool'))` |
| `tool_identifier` | `VARCHAR(200)` | `NOT NULL` | e.g., `sim.aut_22.create_ticket` or `mcp:<tool_uuid>` |
| `mcp_tool_id` | `UUID` | `FK -> mcp_tools.id ON DELETE SET NULL, Nullable` | Populated when `tool_source = 'mcp_tool'` |
| `validated_arguments_json` | `JSONB` | `NOT NULL, default '{}'` | Server-validated arguments |
| `impact_summary` | `TEXT` | `NOT NULL` | Human-readable preview shown to Manager |
| `requires_h_approval` | `BOOLEAN` | `NOT NULL, default false` | `true` for `AUT-12`, `AUT-13`, or H-policy MCP tools |
| `h_approval_request_id` | `UUID` | `FK -> h_approval_requests.id ON DELETE SET NULL, Nullable` | Linked formal H-approval record |
| `idempotency_key` | `VARCHAR(128)` | `NOT NULL, UNIQUE` | Stable key passed to target system |
| `status` | `VARCHAR(32)` | `NOT NULL, default 'pending_confirmation'` | See state machine below (no `'confirmed'` state) |
| `decided_by_user_id` | `UUID` | `FK -> users.id ON DELETE SET NULL, Nullable` | User who confirmed or rejected/cancelled |
| `decision_reason` | `TEXT` | `Nullable` | Optional rejection/failure reason |
| `verification_evidence_json` | `JSONB` | `Nullable` | Source-system verification payload (`Principle IX`) |
| `expires_at` | `TIMESTAMPTZ` | `NOT NULL` | Default `now() + 15 minutes` |
| `confirmed_at` | `TIMESTAMPTZ` | `Nullable` | Timestamp when chat confirmation occurred |
| `executing_started_at` | `TIMESTAMPTZ` | `Nullable` | |
| `completed_at` | `TIMESTAMPTZ` | `Nullable` | |
| `created_at` | `TIMESTAMPTZ` | `NOT NULL, server_default now()` | |

**Constraints & Indexes**:
- `CHECK (status IN ('pending_confirmation', 'awaiting_h_approval', 'executing', 'completed', 'rejected', 'expired', 'failed', 'blocked', 'reconciliation_required'))`
- Composite FK: `fk_action_proposals_org_store` on `(organization_id, store_id) -> stores(organization_id, id)`.
- Index: `ix_action_proposals_conv_status` on `(conversation_id, status)`.
- Index: `ix_action_proposals_user_status` on `(proposed_by_user_id, status, expires_at)`.

---

### 2.4 `h_approval_requests` (Reusable Formal H-Type Approval)

| Column | Type | Constraints / Default | Notes |
|---|---|---|---|
| `id` | `UUID` | `PK, default uuid4` | |
| `organization_id` | `UUID` | `FK -> organizations.id ON DELETE RESTRICT, NOT NULL` | Tenant isolation |
| `store_id` | `UUID` | `NOT NULL` | Composite FK to `stores(organization_id, id)` |
| `activity_code` | `VARCHAR(32)` | `NOT NULL` | e.g., `'AUT-12'`, `'AUT-13'`, `'MCP-H'` |
| `source_channel` | `VARCHAR(32)` | `NOT NULL` | `'copilot_chat'` or `'background_workflow'` (Feature 006) |
| `target_type` | `VARCHAR(64)` | `NOT NULL` | `'purchase_requisition'`, `'transfer_request'`, `'mcp_tool'` |
| `target_id` | `UUID` | `NOT NULL` | FK-aligned ID of `PurchaseRequisition`, `TransferRequest`, or `MCPTool` |
| `requested_by_user_id` | `UUID` | `FK -> users.id ON DELETE SET NULL, Nullable` | Null for system/background triggers |
| `payload_json` | `JSONB` | `NOT NULL, default '{}'` | Evidence, quantity, reason, and execution parameters |
| `idempotency_key` | `VARCHAR(128)` | `NOT NULL, UNIQUE` | Stable execution key |
| `approval_status` | `VARCHAR(32)` | `NOT NULL, default 'pending'` | `CHECK (approval_status IN ('pending', 'approved', 'rejected', 'expired', 'cancelled'))` |
| `execution_status` | `VARCHAR(32)` | `NOT NULL, default 'not_started'` | `CHECK (execution_status IN ('not_started', 'executing', 'completed', 'failed', 'blocked', 'reconciliation_required'))` |
| `decided_by_user_id` | `UUID` | `FK -> users.id ON DELETE SET NULL, Nullable` | Authorized Manager/Administrator approver |
| `decision_reason` | `TEXT` | `Nullable` | |
| `decision_evidence_json` | `JSONB` | `Nullable` | Approval/execution verification evidence |
| `expires_at` | `TIMESTAMPTZ` | `NOT NULL` | Configurable approval TTL |
| `decided_at` | `TIMESTAMPTZ` | `Nullable` | |
| `executed_at` | `TIMESTAMPTZ` | `Nullable` | |
| `created_at` | `TIMESTAMPTZ` | `NOT NULL, server_default now()` | |
| `updated_at` | `TIMESTAMPTZ` | `NOT NULL, server_default now()` | |

**Constraints & Indexes**:
- `CHECK (execution_status = 'not_started' OR approval_status = 'approved')` (enforces no execution without formal approval).
- Index: `ix_h_approvals_scope_status` on `(organization_id, store_id, approval_status, execution_status)`.

---

### 2.5 `transfer_requests` (Additive WMS Domain Table for `AUT-13`)

| Column | Type | Constraints / Default | Notes |
|---|---|---|---|
| `id` | `UUID` | `PK, default uuid4` | |
| `store_id` | `UUID` | `FK -> stores.id ON DELETE RESTRICT, NOT NULL` | |
| `transfer_ref` | `VARCHAR(64)` | `NOT NULL` | Unique per store (`uq_transfer_req_store_ref`) |
| `from_warehouse_id` | `UUID` | `NOT NULL` | Composite FK to `warehouses(store_id, id)` |
| `to_warehouse_id` | `UUID` | `NOT NULL` | Composite FK to `warehouses(store_id, id)` |
| `sku_id` | `UUID` | `NOT NULL` | Composite FK to `skus(store_id, id)` |
| `requested_quantity` | `INTEGER` | `NOT NULL, CHECK (requested_quantity > 0)` | |
| `reason` | `TEXT` | `NOT NULL` | |
| `requested_by_user_id` | `UUID` | `FK -> users.id ON DELETE SET NULL, Nullable` | |
| `status` | `VARCHAR(32)` | `NOT NULL, default 'pending'` | `CHECK (status IN ('pending', 'approved', 'rejected', 'executed', 'cancelled'))` |
| `created_at` | `TIMESTAMPTZ` | `NOT NULL, server_default now()` | |
| `updated_at` | `TIMESTAMPTZ` | `NOT NULL, server_default now()` | |

**Constraints**:
- `CHECK (from_warehouse_id <> to_warehouse_id)`
- `UniqueConstraint("store_id", "transfer_ref", name="uq_transfer_req_store_ref")`

---

## 3. State Machines

### 3.1 `ActionProposal` State Machine

```text
pending_confirmation ──(confirm non-H, atomic claim)──> executing ──(verified)──> completed
        │                                                   │
        ├──(confirm H-type, atomic claim)──> awaiting_h_approval
        │       │                                   │
        │       ├──(H approved)─────────────────────┴──> executing
        │       ├──(H rejected / cancelled)──> rejected
        │       └──(H expired)───────────────> expired
        │
        ├──(reject / admin cancel)──> rejected
        ├──(now > expires_at)──────> expired
        └──(precondition fail)─────> blocked
                                                            │
                                                            ├──(precondition/authz fail)──> blocked
                                                            ├──(definite error, no commit)──> failed
                                                            └──(crash / ambiguous external)──> reconciliation_required
                                                                       │
                                                                       └──(reconcile)──> completed / failed / reconciliation_required
```

### 3.2 `HApprovalRequest` Independent Statuses

- **`approval_status`**: `pending` → `approved` | `rejected` | `cancelled` | `expired`
- **`execution_status`** (only transitions from `not_started` when `approval_status == 'approved'`): `not_started` → `executing` → `completed` | `failed` | `blocked` | `reconciliation_required`

