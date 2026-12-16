# Data Model: Supervisor Dashboard (`007-supervisor-dashboard`)

**Date**: 2026-12-17  
**Feature**: `007-supervisor-dashboard`

Feature 007 introduces **zero new database tables or migrations**. It consumes the persisted PostgreSQL entities from Features 001–006 and models typed frontend client state and view DTOs aligned 1:1 with backend Pydantic schemas.

---

## 1. Backend Schema Addition (Additive)

### `StoreListResponse` (`backend/src/app/schemas/store.py`)
- `items: list[StoreDetail]`
  - `StoreDetail`: `id (UUID)`, `organization_id (UUID)`, `code (str)`, `name (str)`, `timezone (str)`, `is_active (bool)`

**Server-Side Scope Rule**:
- `Administrator`: `SELECT * FROM stores WHERE organization_id = ctx.organization_id ORDER BY code ASC, id ASC`
- `Manager`: `SELECT * FROM stores WHERE organization_id = ctx.organization_id AND id = ctx.store_id ORDER BY code ASC, id ASC`

---

## 2. Frontend Client-Side State Entities

### 2.1 `AuthSessionState`
- `accessToken: string | null`
- `refreshToken: string | null`
- `user: UserSummary | null` (`id`, `email`, `full_name`, `role: "Administrator" | "Manager"`, `organization_id`, `store_id: string | null`, `is_active`)
- `status: "unauthenticated" | "authenticated" | "refreshing"`

### 2.2 `ActiveStoreContext`
- `stores: StoreDetail[]` (fetched from `GET /api/v1/stores`)
- `activeStoreId: string | null`
  - For `Manager`: locked to `user.store_id` (first/only item in `stores`).
  - For `Administrator`: defaults to `user.store_id` if present in `stores`, else `stores[0]?.id ?? null`; persisted in `sessionStorage` per user session and switchable via the header store selector.
- `activeStore: StoreDetail | null`

### 2.3 `DashboardNavigationState`
- Role-gated route definitions:
  - Shared (`Administrator` & `Manager`): Overview (`/`), Copilot (`/copilot`), Approvals (`/approvals`), Tasks & Execution (`/tasks`), Monitoring (`/monitoring`), Audit Logs (`/audit-logs`), Documents (`/documents`).
  - `Administrator` only: MCP Governance (`/mcp`), User Management (`/users`).

### 2.4 Backend DTO Mirrors (`frontend/src/types/api.ts`)
Strictly typed TypeScript interfaces matching Features 001–006 responses:
- **Auth & Users**: `LoginResponse`, `RefreshResponse`, `UserSummary`, `UserCreateRequest`, `UserUpdateRequest`
- **Stores & Sim Systems**: `StoreDetail`, `StoreListResponse`, `WarehouseOut`, `SkuOut`, `EmployeeOut`, `SalesRecordOut`, `DailySummaryOut`, `InventoryBalanceOut`, `OperationalTaskOut`, `CustomerComplaintOut`, `ServiceTicketOut`, `SimClockOut`
- **Copilot**: `ConversationOut`, `ConversationDetailOut`, `ConversationMessageOut`, `ChatTurnResponse`, `ActionProposalOut`, `ReconcileProposalResponse`, `HApprovalRequestOut`, `HApprovalDecisionOut`
- **Monitoring**: `MonitoringStateOut`, `MonitoringRunOut`, `MonitoringFindingOut`, `PrioritizedIssueOut`, `PrioritizedIssuesResponse`, `MonitoringPolicyOut`
- **Autonomous Execution**: `AutonomousExecutionStateOut`, `AutonomousExecutionJobOut`, `ExecutionScanResponse`, `SimulatedNotificationOut`, `AutonomousPolicyOut`, `JobReconcileRequest`
- **Audit Logs**: `AuditLogOut`, `AuditLogListResponse`
- **MCP Registry**: `MCPServerRead` (redacted `auth_summary`, never raw secrets), `MCPServerCreate`, `MCPServerUpdate`, `MCPServerValidationResponse`, `MCPDiscoveryResponse`, `MCPConfigSyncResponse`, `MCPToolRead`, `MCPToolApproveRequest`, `MCPToolRejectRequest`, `MCPToolClassificationUpdate`
- **Error Envelope**: `ApiErrorEnvelope` (`{ error: { code: string; message: string; details?: unknown } }`)

