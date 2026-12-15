# Phase 0 Research & Technical Decisions: `001-platform-foundation`

**Feature**: Project Foundation and Multi-Manager Access  
**Date**: 2026-12-16  
**Status**: Complete

This document evaluates and records every significant technical decision for `001-platform-foundation`, including selected approach, rationale, alternatives considered, trade-offs, and security/reliability implications.

---

## Decision 1: PostgreSQL-Backed Session Validation vs. Redis (`ADR-035`, `ADR-017`)

- **Selected Approach**: Validate active sessions and account status directly against **PostgreSQL** (`user_sessions` + `users` tables) for `001-platform-foundation`. **Do not introduce Redis** into this feature's runtime dependency graph.
- **Why It Is Appropriate**:
  - `001-platform-foundation` serves a single demo store, 1–2 warehouses, and a small number of Administrator/Manager users (`PLAT-04`, `ADR-010`).
  - PostgreSQL is already a confirmed core dependency (`ADR-014`) and is required for durable persistence of users, refresh/session records, and audit logs (`FR-002`, `FR-003`).
  - An indexed primary-key/UUID lookup on `user_sessions(id)` joined with `users(id)` is fast at single-store scale and guarantees strong consistency (zero replication lag or cache-invalidation race conditions when an Administrator deactivates a Manager).
- **Alternatives Considered**:
  - *Redis session/revocation cache alongside PostgreSQL*: Rejected for `001-platform-foundation` because adding Redis for auth alone introduces an extra failure mode, dual-write synchronization complexity, and container orchestration overhead without a demonstrated throughput bottleneck. (Redis remains approved in `ADR-017` for future background worker/queue features.)
  - *Pure stateless JWT without server-side lookup*: Rejected because it violates the `spec.md` clarification requiring immediate global revocation on logout and account deactivation.
- **Trade-Offs**: Every authenticated API request incurs one lightweight indexed `SELECT` on `user_sessions` + `users`. At demo/SMB store scale this is negligible, and a read-through cache can be added behind the session-repository interface later if high-RPS scaling demands it.
- **Security & Reliability Implications**:
  - Eliminates stale-cache windows where a deactivated Manager could still access endpoints.
  - Reduces operational surface area and startup dependencies for `001-platform-foundation`.

---

## Decision 2: JWT Validation, Refresh-Token Rotation & Replay Detection (`ADR-035`)

- **Selected Approach**: Issue **short-lived JWT access tokens** (`HS256` signed with an environment-configured secret, carrying `sub` [user_id], `sid` [session_id], `jti` [token_id], `iat`, `exp`, plus non-authoritative hint claims `role`, `org_id`, `store_id`) paired with **opaque, cryptographically random refresh tokens** stored in a dedicated **`refresh_tokens`** rotation-history table linked to **`user_sessions`** (each `user_sessions` row represents one token family).
- **How JWT Validation, Rotation, Replay Detection & Revocation Work Together**:
  1. **Login**: Verify Argon2id password hash -> create a `user_sessions` row (`id = sid`, `user_id`, `expires_at`, `revoked_at = NULL`) -> insert an initial `refresh_tokens` row (`session_id = sid`, `token_hash = sha256(refresh_token)`, `used_at = NULL`, `revoked_at = NULL`) -> issue short-lived JWT access token + opaque refresh token.
  2. **Protected Request**:
     - Step A: Verify JWT signature and `exp` locally (rejects tampered or expired tokens immediately without a DB hit).
     - Step B: Query `user_sessions` by `sid` joined with `users` by `sub`: require `session.revoked_at IS NULL`, `session.expires_at > now()`, and `user.is_active IS TRUE`.
     - Step C: Derive effective `user_id`, `role`, `organization_id`, and `store_id` **authoritatively from the database** `users` row. Role/org/store claims inside the JWT are never trusted as the sole authorization source.
  3. **Refresh-Token Rotation & Replay Detection**:
     - On `POST /api/v1/auth/refresh`, hash the presented refresh token and look up `refresh_tokens` by `token_hash` joined with `user_sessions` and `users`.
     - **Normal rotation**: If `used_at IS NULL`, `revoked_at IS NULL`, `session.revoked_at IS NULL`, `expires_at > now()`, and `user.is_active IS TRUE`: mark the presented token `used_at = now()`, insert a new `refresh_tokens` row (`replaced_by_token_id` linked from the old row), and issue a new access + refresh token pair. The previous refresh token is now permanently invalidated.
     - **Replay detection**: If a presented refresh token already has `used_at IS NOT NULL` (meaning it was already rotated!) or `revoked_at IS NOT NULL`: **treat as token replay/theft**. Immediately revoke the entire `user_sessions` row (`revoked_at = now()`, `revocation_reason = 'refresh_replay_detected'`) and all active `refresh_tokens` in that session, log an `auth.refresh_replay_detected` audit event, and return `401 Unauthorized`.
  4. **Logout**:
     - **Normal logout** (`all_sessions = false` / omitted): Set `revoked_at = now()`, `revocation_reason = 'logout'` on the current `user_sessions` row (`sid`) and its active `refresh_tokens`. Both refresh tokens and any still-unexpired access tokens carrying that `sid` are rejected on the next request.
     - **Logout-all** (`all_sessions = true`): Revoke all active `user_sessions` and `refresh_tokens` belonging to the authenticated `user_id` (`revocation_reason = 'logout_all'`).
  5. **Account Deactivation**: Set `users.is_active = FALSE` AND bulk-revoke all active `user_sessions` (`revocation_reason = 'user_deactivated'`) and their `refresh_tokens` for that `user_id` within a single database transaction. Existing access tokens, refresh tokens, and future logins fail immediately.
- **Alternatives Considered**:
  - *Single `refresh_token_hash` column on `user_sessions` (in-place overwrite)*: Rejected because overwriting the hash erases history of previously rotated tokens (`n-2`, `n-3`, etc.), making replay of older tokens indistinguishable from an unknown/malformed token.
  - *Single `refresh_token_hash` + `previous_refresh_token_hash`*: Rejected because it only detects replay of the immediately preceding (`n-1`) token.
  - *Stateless JWT without server-side session lookup*: Rejected because it cannot support immediate global revocation on logout or deactivation.
- **Trade-Offs**: Adding `refresh_tokens` introduces one additional small table and one `UPDATE` + `INSERT` per refresh call, in exchange for full rotation-chain replay detection. Periodic cleanup of expired `refresh_tokens` can be run as maintenance later.
- **Security & Reliability Implications**: Detects stolen/replayed refresh tokens across the entire rotation chain, revokes the compromised session family immediately, prevents post-deactivation API access, and ensures DB role/store scope is always authoritative.

---

## Decision 3: Password Hashing Algorithm — Argon2id (`ADR-035`)

- **Selected Approach**: Use **Argon2id** (via `pwdlib[argon2]` or `argon2-cffi`) as the primary password hashing algorithm, subject to dependency/wheel compatibility validation in the target Python/Docker environment (with `bcrypt` documented as fallback only if platform wheel constraints arise).
- **Why It Is Appropriate**: Argon2id is the current OWASP-recommended memory-hard password hashing algorithm, resistant to GPU/ASIC brute-force and side-channel attacks.
- **Alternatives Considered**: `bcrypt` (72-byte password truncation limit, lower memory hardness), `PBKDF2-SHA256` (weaker against GPU cracking).
- **Trade-Offs**: Higher CPU/memory cost per login/password-change (~10–50ms tuned for interactive API use); negligible at store-manager login frequency.
- **Security & Reliability Implications**: Protects stored credential hashes in `users.password_hash` even if database backups are exposed; memory/time cost parameters must be configurable for fast test execution vs. production strength.

---

## Decision 4: SQLAlchemy & Pydantic Versions and Patterns (`ADR-029`, `ADR-030`)

- **Selected Approach**:
  - **SQLAlchemy `2.0.x` (2.0-style ORM)** with `DeclarativeBase`, `Mapped[...]` / `mapped_column(...)` type-annotated models, explicit `Session` / `AsyncSession` dependency injection, and **Alembic** for versioned schema migrations. (Sync `psycopg` v3 or async `asyncpg`/`psycopg` driver—preferring `psycopg` v3 for clean compatibility with both FastAPI and Alembic/Pytest.)
  - **Pydantic `v2.x`** (`pydantic >= 2.7`) for all API request/response schemas and `pydantic-settings` for typed environment configuration, using `model_config = ConfigDict(from_attributes=True, extra="forbid")` on strict input schemas.
- **Why It Is Appropriate**:
  - SQLAlchemy 2.0 + Alembic satisfies `PLAT-02` (relational persistence & versioned migrations) and Constitution Principle X (Python type annotations) and XI (DB integrity).
  - Pydantic v2 is native to FastAPI, provides strict payload validation (`FR-013`, `extra="forbid"` rejects unexpected privilege-escalation fields like `role` or `store_id` where disallowed), and runs C-accelerated validation.
- **Alternatives Considered**: Raw SQL / `psycopg` without ORM (higher boilerplate and migration drift risk), SQLModel (couples DB models directly to API schemas, weakening module boundaries), Pydantic v1 (deprecated).
- **Trade-Offs**: Slight learning curve for SQLAlchemy 2.0 `select()` syntax over legacy 1.x `Query` API, rewarded by full static type safety.
- **Security & Reliability Implications**: Parameterized queries prevent SQL injection; `extra="forbid"` on request schemas blocks mass-assignment/over-posting attacks.

---

## Decision 5: Initial Administrator Bootstrap, Demo Manager Seed & Provisioning Boundaries

- **Selected Approach**:
  - **Initial Administrator Bootstrap (`bootstrap-admin`)**: Runs idempotently in any environment (development, demo, or production) via CLI/startup, independently of `seed-demo`. Reads `BOOTSTRAP_ORG_CODE` (and optional `BOOTSTRAP_ORG_NAME`), `BOOTSTRAP_ADMIN_EMAIL`, and `BOOTSTRAP_ADMIN_PASSWORD` from environment variables/secrets (never hardcoding `demo-org` as a production assumption). Within a single database transaction:
    1. Check whether the configured organization (`BOOTSTRAP_ORG_CODE`) exists; if missing, create it idempotently (`ON CONFLICT DO NOTHING` / natural-key lookup).
    2. Check whether any `Administrator` account exists in `users`; if zero exist, create the initial `Administrator` associated with that organization.
    3. If an `Administrator` already exists, no-op and log a `system.bootstrap` audit event.
    4. If zero Administrators exist and required bootstrap env vars are missing, fail clearly and roll back the transaction so no partial organization or user state is left behind.
  - **Normal Admin User Provisioning**: `POST /api/v1/admin/users` creates and manages **`Manager` accounts only** (`role` fixed to `Manager`, `store_id` required). Creating additional `Administrator` accounts via API is **not** permitted in `001-platform-foundation` and is recorded as an unresolved/deferred decision if multi-Admin provisioning is needed later.
  - **Demo Manager & Operational Seed (`seed-demo`)**: Explicitly guarded by `APP_ENV` (runs **only** when `APP_ENV` is `development`, `demo`, or `test`; refuses to execute when `APP_ENV == 'production'`). Uses transaction-safe idempotent upserts (`ON CONFLICT DO NOTHING` / natural-key lookups) to seed:
    - 1 Demo Organization (`demo-org`) & 1 Store (`STORE-001`)
    - 2 Warehouses (`WH-001`, `WH-002`)
    - 20 SKUs, 7 Employees, 14 Days of sales history, and baseline policy records
    - 1 Demo Manager account assigned to `STORE-001`, reading its password from `DEMO_MANAGER_PASSWORD` environment configuration (never hardcoded in source code or committed to production).
- **Alternatives Considered**: SQL dump scripts (harder to keep idempotent and environment-aware), hardcoded admin/demo passwords in code (violates Constitution Principle VI).
- **Trade-Offs**: Requires setting `BOOTSTRAP_ADMIN_*` (and `DEMO_MANAGER_PASSWORD` in dev/demo) via environment/secrets.
- **Security & Reliability Implications**: Prevents accidental demo-account creation in production, eliminates hardcoded credentials in source control, and guarantees repeatable, idempotent seeding (`SC-003`).

---

## Decision 6: Append-Only Audit Log Enforcement (`FR-011`, `SEC-05`)

- **Selected Approach**: Enforce append-only `audit_logs` through **layered database and application safeguards**:
  1. **Database Privilege Separation**: A privileged database provisioning step (run by DBA/init scripts) creates the restricted `app_runtime` role separately from the migration/owner role (`CREATEROLE` is **not** required inside Alembic migrations). Alembic migrations apply the schema, `BEFORE UPDATE OR DELETE` trigger, `REVOKE UPDATE, DELETE, TRUNCATE ON audit_logs FROM PUBLIC`, and grant `SELECT, INSERT` on `audit_logs` to `app_runtime` (failing loudly if `app_runtime` has not been provisioned rather than silently skipping security configuration).
  2. **Database Trigger Defense-in-Depth**: Attach a PostgreSQL `BEFORE UPDATE OR DELETE` trigger on `audit_logs` that raises an exception, blocking mutations even if a non-superuser connection attempts them.
  3. **Application Service Boundary & Sanitization**: All audit inserts go through `audit_service.py` (exposing only `record_event(...)` and `list_events(...)`), which strips/redacts any sensitive keys (`password`, `password_hash`, `access_token`, `refresh_token`, `secret`) before persistence.
- **Trade-Offs & Honest Security Boundary**: This design prevents application-layer and runtime-role modification of audit records. However, a PostgreSQL `SUPERUSER` or migration-owner DBA retains OS/DB-level ability to alter triggers or tables; therefore, `001-platform-foundation` does **not** claim cryptographic/WORM tamper-proofness (external log shipping/immutable storage is a future enhancement if required).

---

## Decision 7: Configurable Token TTLs & Demo Policy Numeric Defaults (`ADR-035`, `ADR-036`)

- **Selected Approach**: Keep all numeric thresholds and token lifetimes configurable via `pydantic-settings` (env vars) and `policy_records` (DB), with explicit documented local/demo defaults:
  - `ACCESS_TOKEN_TTL_MINUTES`: configurable (recommended default `15` minutes for security vs. usability).
  - `REFRESH_TOKEN_TTL_DAYS`: configurable (recommended default `7` days).
  - Demo `policy_records`: stored in DB as configurable JSON/typed policy entries (e.g., `audit_retention_days`, `session_max_concurrent`), without hardcoding operational monitoring/execution thresholds into `001-platform-foundation`.
- **Why It Is Appropriate**: Honors `ADR-036` and user requirement #10 by keeping TTLs and numeric policy values configurable rather than hardcoded.

---

## Decision 8: Backend Module Boundaries & Repository Layout

- **Selected Approach**: Modular layered architecture under `backend/src/app/`:
  - `core/` — configuration (`pydantic-settings`), security (Argon2id, JWT encode/decode), dependency injection (`get_current_user`, `require_admin`, `require_store_scope`).
  - `db/` — SQLAlchemy engine/session management, `Base`, Alembic migrations.
  - `models/` — SQLAlchemy ORM entities (`organization`, `store`, `warehouse`, `user`, `session`, `sku`, `employee`, `sales`, `policy`, `audit_log`).
  - `schemas/` — Pydantic v2 request/response contracts (strictly separated from ORM models).
  - `repositories/` — Data access with mandatory `org_id`/`store_id`/`user_id` scope parameters.
  - `services/` — Business logic (auth/session lifecycle, user governance, store read queries, audit logging, bootstrap/seeding).
  - `api/` — Thin FastAPI routers (`health`, `auth`, `admin_users`, `stores`, `audit_logs`) delegating to services.
- **Why It Is Appropriate**: Directly satisfies Constitution Principle X (thin routes, business logic in services, clear module boundaries, zero circular dependencies) and Principle II (clean separation ready for future `002-simulated-systems` and `004-conversational-copilot`).

