# API & UI Contracts: Supervisor Dashboard (`007-supervisor-dashboard`)

**Date**: 2026-12-17  
**Feature**: `007-supervisor-dashboard`

---

## 1. Additive Backend Endpoint (`007-supervisor-dashboard` Dependency)

### `GET /api/v1/stores`
List stores visible to the authenticated user.

- **Auth**: Bearer JWT (`get_current_context`, `Administrator` or `Manager`).
- **Query Parameters**: None (any client-supplied `organization_id` or `store_id` filter is ignored/not accepted).
- **Authorization & Isolation**:
  - `Administrator`: returns all `Store` records where `Store.organization_id == ctx.organization_id`.
  - `Manager`: returns only the `Store` record where `Store.organization_id == ctx.organization_id` AND `Store.id == ctx.store_id`.
- **Response (`200 OK`)**: `StoreListResponse`
  ```json
  {
    "items": [
      {
        "id": "uuid",
        "organization_id": "uuid",
        "code": "STORE-001",
        "name": "Demo Supermarket #1",
        "timezone": "America/New_York",
        "is_active": true
      }
    ]
  }
  ```
- **Error Responses**: `401 AUTH_UNAUTHORIZED` / `AUTH_SESSION_REVOKED` via standard `ErrorResponse` envelope.
- **Preservation**: `GET /api/v1/stores/{store_id}` and all sub-resources (`/warehouses`, `/skus`, `/employees`, `/sales`) remain unchanged.

---

## 2. Consumed Backend Contracts (Features 001–006)

| Dashboard Area | Endpoints Consumed | Role / Scope Notes |
|---|---|---|
| **Auth & Session** | `POST /api/v1/auth/login`, `POST /api/v1/auth/refresh`, `POST /api/v1/auth/logout`, `GET /api/v1/auth/me` | Single-flight refresh on `401`; logout clears local tokens |
| **Store Context & Overview** | `GET /api/v1/stores`, `GET /api/v1/stores/{store_id}`, `/skus`, `/warehouses`, `/employees`, `GET /api/v1/sim/stores/{store_id}/pos/daily-summary`, `/wms/inventory`, `/hr/coverage`, `/simulation/clock` | Admin selects store from org list; Manager locked to assigned store |
| **Copilot** | `GET/POST /api/v1/copilot/conversations`, `GET/DELETE /api/v1/copilot/conversations/{id}`, `POST /api/v1/copilot/conversations/{id}/messages`, `POST /api/v1/copilot/proposals/{id}/confirm|reject|reconcile` | Only `proposed_by_user_id` may confirm; Admin may reject/cancel |
| **Approvals (H-Type)** | `GET /api/v1/copilot/approvals`, `GET /api/v1/copilot/approvals/{id}`, `POST /api/v1/copilot/approvals/{id}/approve|reject` | Requires `reason` on approve/reject; displays verification status |
| **Tasks & Autonomous Execution** | `GET /api/v1/sim/stores/{store_id}/desk/tasks`, `/tickets`, `/complaints`, `GET /api/v1/stores/{store_id}/executions/state|jobs|jobs/{id}|notifications`, `POST /api/v1/stores/{store_id}/executions/scan|pause|resume|jobs/{id}/reconcile` | Pause/resume `reason` is optional (`max_length=500`); lists only `AUT-11`, `AUT-12`, `AUT-13`, `AUT-22`, `AUT-30` |
| **Proactive Monitoring** | `GET /api/v1/stores/{store_id}/monitoring/state|runs|findings|findings/{id}|priorities`, `POST /api/v1/stores/{store_id}/monitoring/runs|pause|resume`, `POST /api/v1/stores/{store_id}/monitoring/findings/{id}/acknowledge|dismiss|resolve` | Separate `acknowledge`, `dismiss`, `resolve` actions with optional `note` |
| **Audit Logs** | `GET /api/v1/audit-logs` | Manager: store-scoped `store_policy_permitted`; Admin: org-wide with optional `store_id` filter |
| **MCP Governance** | `GET/POST /api/v1/mcp/servers`, `PATCH/DELETE /api/v1/mcp/servers/{id}`, `POST /api/v1/mcp/servers/{id}/validate|discover`, `POST /api/v1/mcp/config/sync`, `GET /api/v1/mcp/tools`, `POST /api/v1/mcp/tools/{id}/approve|reject|activate|deactivate`, `PATCH /api/v1/mcp/tools/{id}/classification` | Write operations strictly `Administrator`-only; `auth_summary` redacted |
| **User Management** | `GET/POST /api/v1/admin/users`, `PATCH /api/v1/admin/users/{id}`, `POST /api/v1/admin/users/{id}/deactivate` | Strictly `Administrator`-only; provisions `Manager` accounts |
| **Documents** | None (Feature 007 Coming Soon placeholder) | No calls to unimplemented Feature 008 endpoints |

---

## 3. UI Route & Guard Contract

| Route | Component / Page | Allowed Roles | Store-Scoped |
|---|---|---|---|
| `/login` | `LoginPage` | Public (unauthenticated) | No |
| `/` | `OverviewPage` | `Administrator`, `Manager` | Yes |
| `/copilot` | `CopilotPage` | `Administrator`, `Manager` | Yes (new conversations) |
| `/approvals` | `ApprovalsPage` | `Administrator`, `Manager` | Yes (Manager) / Org+Store filter (Admin) |
| `/tasks` | `TasksExecutionPage` | `Administrator`, `Manager` | Yes |
| `/monitoring` | `MonitoringPage` | `Administrator`, `Manager` | Yes |
| `/audit-logs` | `AuditLogsPage` | `Administrator`, `Manager` | Yes (Manager) / Optional filter (Admin) |
| `/documents` | `DocumentsPage` (Coming Soon) | `Administrator`, `Manager` | No |
| `/mcp` | `McpGovernancePage` | `Administrator` only | Org / Optional store |
| `/users` | `UserManagementPage` | `Administrator` only | Org / Store assignment |

