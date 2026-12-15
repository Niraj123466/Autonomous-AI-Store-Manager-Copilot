# API Contracts: `001-platform-foundation`

**Base Path**: `/api/v1`  
**Validation**: Pydantic v2 (`extra="forbid"` on request bodies)  
**Auth**: `Authorization: Bearer <access_token>` (except health/readiness, login, and refresh)

---

## Standard Error Envelope

All `4xx` / `5xx` responses return a consistent JSON structure without stack traces, passwords, or connection strings:

```json
{
  "error": {
    "code": "AUTH_UNAUTHORIZED",
    "message": "Authentication required or session revoked.",
    "details": null
  }
}
```

---

## 1. Health & Readiness (`PLAT-01`)

| Method & Path | Auth | Purpose | Success Response | Failure Response |
|---|---|---|---|---|
| `GET /health` | None | Liveness probe (process alive) | `200 OK` `{ "status": "ok" }` | — |
| `GET /ready` | None | Readiness probe (verifies PostgreSQL connectivity) | `200 OK` `{ "status": "ready", "database": "ok" }` | `503 Service Unavailable` `{ "status": "not_ready", "database": "unavailable" }` |

---

## 2. Authentication & Session Lifecycle (`ADR-035`, `FR-003`)

| Method & Path | Auth | Request Contract | Response Contract | Notes |
|---|---|---|---|---|
| `POST /api/v1/auth/login` | None | `{ "email": str, "password": str }` | `200 OK` `{ "access_token": str, "refresh_token": str, "token_type": "bearer", "expires_in": int, "user": UserSummary }` | Rejects inactive users (`401`/`403`) & bad credentials (`401`); logs `auth.login_success` or `auth.login_failed`. |
| `POST /api/v1/auth/refresh` | None | `{ "refresh_token": str }` | `200 OK` `{ "access_token": str, "refresh_token": str, "token_type": "bearer", "expires_in": int }` | Validates token in `refresh_tokens`, session not revoked/expired, and `user.is_active == True`; rotates refresh token (`used_at` set, new token issued). Reusing an already-rotated token triggers replay detection, revoking the entire session family and returning `401`. |
| `POST /api/v1/auth/logout` | Bearer | `{ "all_sessions"?: bool }` (defaults to `false`) | `204 No Content` | When `all_sessions` is `false`/omitted, revokes current `sid` and its active `refresh_tokens` (`auth.logout`). When `all_sessions` is `true`, revokes all active sessions and `refresh_tokens` for `current_user.id` (`auth.logout_all`). |
| `GET /api/v1/auth/me` | Bearer | — | `200 OK` `UserSummary` (`id`, `email`, `full_name`, `role`, `organization_id`, `store_id`, `is_active`) | Derived strictly from verified server-side session + user. |

---

## 3. Manager-Private Profile & Preferences (`FR-007`)

| Method & Path | Auth | Request Contract | Response Contract | Isolation Rule |
|---|---|---|---|---|
| `GET /api/v1/users/me/preferences` | Bearer | — | `200 OK` `{ "preferences": dict }` | Returns only `current_user.preferences_json`. |
| `PATCH /api/v1/users/me/preferences` | Bearer | `{ "preferences": dict }` | `200 OK` `{ "preferences": dict }` | Updates only `current_user.preferences_json`; `extra="forbid"` rejects `role`/`store_id`/`is_active`. |
| `GET /api/v1/users/{user_id}/preferences` | Bearer | — | `200 OK` or `403 Forbidden` | Allowed only if `user_id == current_user.id` or `current_user.role == 'Administrator'`. |

---

## 4. Administrator User & Manager Governance (`FR-004`, `FR-005`, `FR-006`)

All endpoints below require `role == 'Administrator'`; `Manager` callers receive `403 Forbidden` + `authz.denied` audit log.

| Method & Path | Request Contract | Response Contract | Notes |
|---|---|---|---|
| `GET /api/v1/admin/users` | Query: `store_id?`, `role?`, `is_active?` | `200 OK` `{ "items": [UserSummary] }` | Lists users within Admin's organization. |
| `POST /api/v1/admin/users` | `{ "email": EmailStr, "full_name": str, "password": str, "store_id": UUID }` (`role` fixed to `"Manager"`) | `201 Created` `UserSummary`; `409 Conflict` (`USER_ALREADY_EXISTS`) on duplicate email | Provisions `Manager` accounts only; requires valid `store_id` in Admin's organization; hashes password with Argon2id; logs `admin.user_created`. On duplicate email, rolls back transaction and returns standard error envelope (`code: "USER_ALREADY_EXISTS"`) without exposing DB exception details. (Initial `Administrator` is created via env-driven bootstrap; multi-Admin API provisioning is out of scope.) |
| `PATCH /api/v1/admin/users/{user_id}` | `{ "full_name"?: str, "store_id"?: UUID, "is_active"?: bool }` | `200 OK` `UserSummary` | Updates scope/status; if `is_active` becomes `False`, immediately revokes all `user_sessions` for `user_id` and logs `admin.user_deactivated`. |
| `POST /api/v1/admin/users/{user_id}/deactivate` | — | `200 OK` `UserSummary` | Convenience endpoint for immediate deactivation + global session revocation. |

---

## 5. Store-Scoped Demo Operational Reads (`FR-007`, `FR-008`, `FR-010`, `PLAT-04`)

All endpoints derive or enforce `store_id` against `current_user.store_id` (Managers requesting another `store_id` receive `403 Forbidden` + `authz.denied` audit log).

| Method & Path | Auth | Response Contract | Expected Demo Seed Count |
|---|---|---|---|
| `GET /api/v1/stores/{store_id}` | Admin or assigned Manager | `200 OK` `StoreDetail` | 1 store |
| `GET /api/v1/stores/{store_id}/warehouses` | Admin or assigned Manager | `200 OK` `{ "items": [WarehouseOut] }` | 2 warehouses |
| `GET /api/v1/stores/{store_id}/skus` | Admin or assigned Manager | `200 OK` `{ "items": [SkuOut] }` | 20 SKUs |
| `GET /api/v1/stores/{store_id}/employees` | Admin or assigned Manager | `200 OK` `{ "items": [EmployeeOut] }` | 7 employees |
| `GET /api/v1/stores/{store_id}/sales` | Admin or assigned Manager | `200 OK` `{ "items": [SalesRecordOut], "days_covered": int }` | 14 days of sales history |

---

## 6. Audit Logs (`FR-011`, `SEC-05`)

| Method & Path | Auth | Query Params | Isolation & Visibility Rule |
|---|---|---|---|
| `GET /api/v1/audit-logs` | Admin or Manager | `store_id?`, `event_type?`, `limit?`, `offset?` | `Administrator`: sees all records. `Manager`: sees **only** `store_id == current_user.store_id` AND `visibility_scope == 'store_policy_permitted'`; requesting another `store_id` returns `403 Forbidden`. |

