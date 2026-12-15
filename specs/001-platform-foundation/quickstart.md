# Quickstart & Validation Guide: `001-platform-foundation`

**Feature**: Project Foundation and Multi-Manager Access  
**Purpose**: End-to-end validation steps proving database migrations, idempotent Admin bootstrap, deterministic demo seeding, auth/revocation, RBAC, isolation, and audit logging work as specified.

---

## 1. Prerequisites

- Python `3.11+`
- PostgreSQL `15+` (running locally or via Docker Compose)
- Environment variables configured (in `.env` or shell, never committed with production secrets):
  - `APP_ENV` (`development` | `demo` | `test` | `production` — `seed-demo` is blocked when `production`)
  - `MIGRATION_DATABASE_URL` (PostgreSQL connection string for the schema-owner/migration role used by `alembic`)
  - `DATABASE_URL` (PostgreSQL connection string for the restricted `app_runtime` role used by FastAPI)
  - `JWT_SECRET_KEY` (signing key for access tokens)
  - `ACCESS_TOKEN_TTL_MINUTES` (configurable, e.g. `15`)
  - `REFRESH_TOKEN_TTL_DAYS` (configurable, e.g. `7`)
  - `BOOTSTRAP_ORG_CODE` (configurable organization code for initial Admin bootstrap, e.g. `org-primary` or `demo-org`) and optional `BOOTSTRAP_ORG_NAME`
  - `BOOTSTRAP_ADMIN_EMAIL` and `BOOTSTRAP_ADMIN_PASSWORD` (for initial Admin bootstrap)
  - `DEMO_MANAGER_PASSWORD` (development/demo only, used by `seed-demo`)

---

## 2. Database Provisioning, Migration, Bootstrap, and Demo Seed

1. **Provision database roles** *(privileged DB admin / init step — once per database)*:
   - Ensure the restricted `app_runtime` role exists before running migrations (Alembic does not require `CREATEROLE`).
   - Use `MIGRATION_DATABASE_URL` (schema owner) for Alembic migrations and `DATABASE_URL` (`app_runtime`) for normal application runtime.
2. **Apply schema migrations** *(as schema-owner/migration role)*:
   ```bash
   alembic upgrade head
   ```
   - Creates all 11 tables, composite FKs, constraints, indexes, `audit_logs` append-only trigger, and grants `SELECT, INSERT` on `audit_logs` to `app_runtime`.
3. **Run initial Administrator bootstrap** *(idempotent, works independently of `seed-demo` in any environment)*:
   ```bash
   python -m app.cli bootstrap-admin
   ```
   - *Verify*: Ensures `BOOTSTRAP_ORG_CODE` exists and creates the initial `Administrator` only if zero Administrators exist. Running `bootstrap-admin` a second time does not create duplicate organizations or Administrators.
4. **Run deterministic demo seed** *(development/demo/test environments only; blocked in production)*:
   ```bash
   python -m app.cli seed-demo
   ```
   - *Verify*: Database contains exactly **1 store**, **2 warehouses**, **20 SKUs**, **7 employees**, and **14 days** of sales records. Running `seed-demo` again leaves counts unchanged.

---

## 3. Running the Service & Health Verification

1. Start the FastAPI server:
   ```bash
   uvicorn app.main:app --reload
   ```
2. Verify liveness & readiness:
   - `GET /health` → `200 OK` (`{"status": "ok"}`)
   - `GET /ready` → `200 OK` (`{"status": "ready", "database": "ok"}`)

---

## 4. End-to-End Validation Scenarios (via `pytest`)

Run the full foundation test suite:
```bash
pytest
```

Required verification scenarios:
1. **Unauthenticated Denial**: Requests to `/api/v1/stores/...`, `/api/v1/admin/users`, `/api/v1/audit-logs` without a token return `401`.
2. **RBAC Enforcement**: `Manager` calling `POST /api/v1/admin/users` receives `403` and logs an `authz.denied` audit entry.
3. **Cross-Store Isolation**: `Manager A` (Store A) requesting `GET /api/v1/stores/{store_b_id}/skus` receives `403` and logs `authz.denied`.
4. **Cross-Manager Private Isolation**: `Manager A` requesting `GET /api/v1/users/{manager_b_id}/preferences` (even in the same store) receives `403`.
5. **Immediate Revocation on Logout, Logout-All, Deactivation & Refresh Replay**:
   - After `POST /api/v1/auth/logout`, reusing the same access or refresh token returns `401`.
   - After `POST /api/v1/auth/logout` with `{"all_sessions": true}`, all active sessions for that user return `401`.
   - After `POST /api/v1/admin/users/{manager_id}/deactivate`, both existing access tokens and new login/refresh attempts for that Manager fail immediately (`401`/`403`).
   - Replaying a previously rotated refresh token revokes the entire session family and returns `401` with an `auth.refresh_replay_detected` audit log.
6. **Restart, Seed Idempotency & Append-Only Audit**:
   - Re-running bootstrap and seed after creating new users/audit logs preserves existing records without duplicating demo entities.
   - Attempting `UPDATE` or `DELETE` on `audit_logs` via the runtime DB role is rejected by DB permissions and trigger.
7. **Secrets Hygiene**: Audit logs and error payloads contain zero plaintext passwords, password hashes, access/refresh tokens, or `JWT_SECRET_KEY` / `DATABASE_URL` values.
8. **Performance Targets (Benchmark Validation)**:
   - Verify `/health` and `/ready` respond within `< 1s` (`SC-005`).
   - Run the dedicated session-validation benchmark against local PostgreSQL to measure p95 latency against the `< 20ms` p95 objective (`plan.md`), recording measured results separately from acceptance targets.

