---

description: "Implementation task list for Feature 001 — Platform Foundation and Multi-Manager Access"
---

# Tasks: Project Foundation and Multi-Manager Access

**Input**: Design documents from `/specs/001-platform-foundation/`  
**Prerequisites**: `plan.md`, `spec.md`, `research.md`, `data-model.md`, `contracts/api-contracts.md`, `quickstart.md`  
**Tests**: Required by Constitution Principle X, `spec.md` (`SC-001`–`SC-006`), and `plan.md` Testing Strategy.

## Format: `[ID] [P?] [Story] Description`

- **[P]**: Can run in parallel (different files, no dependencies on incomplete tasks)
- **[Story]**: User story label (`[US1]`, `[US2]`, `[US3]`, `[US4]`) for story phases only
- Exact file paths and requirement/data-model citations included in every task

---

## Phase 1: Setup (Shared Infrastructure)

**Purpose**: Initialize backend project structure, dependencies, environment template, and quality tooling.

- [X] T001 Create `backend/` directory layout (`alembic/`, `src/app/`, `tests/`) per `specs/001-platform-foundation/plan.md` (`PLAT-01`)
- [X] T002 Initialize `backend/pyproject.toml` with FastAPI, SQLAlchemy 2.0.x, Alembic, Pydantic v2.x, `pydantic-settings`, `psycopg` (v3), `PyJWT`, `pytest`, `httpx`, and validate Argon2id (`pwdlib[argon2]` / `argon2-cffi`) wheel compatibility (`ADR-029`, `ADR-030`, `ADR-035`)
- [X] T003 [P] Create `backend/.env.example` documenting configurable `APP_ENV`, `MIGRATION_DATABASE_URL`, `DATABASE_URL`, `JWT_SECRET_KEY`, `ACCESS_TOKEN_TTL_MINUTES`, `REFRESH_TOKEN_TTL_DAYS`, `BOOTSTRAP_ORG_CODE`, `BOOTSTRAP_ORG_NAME`, `BOOTSTRAP_ADMIN_EMAIL`, `BOOTSTRAP_ADMIN_PASSWORD`, and `DEMO_MANAGER_PASSWORD` with zero real secrets (`FR-012`, `ADR-035`)
- [X] T004 [P] Configure linting and static type-checking (`ruff`, `mypy`) in `backend/pyproject.toml` (`Principle X`)

---

## Phase 2: Foundational (Blocking Prerequisites)

**Purpose**: Core database schema, migrations, security primitives, session/RBAC dependencies, audit service, and test harness that block all user stories.

**⚠️ CRITICAL**: No user story implementation can begin until this phase is complete.

- [X] T005 Implement typed environment configuration in `backend/src/app/core/config.py` using `pydantic-settings` with configurable `APP_ENV`, `MIGRATION_DATABASE_URL`, `DATABASE_URL`, `ACCESS_TOKEN_TTL_MINUTES`, `REFRESH_TOKEN_TTL_DAYS`, `BOOTSTRAP_ORG_CODE`, `BOOTSTRAP_ORG_NAME`, and bootstrap/demo settings (`FR-012`, `ADR-035`, `ADR-036`)
- [X] T006 [P] Implement SQLAlchemy 2.0 `DeclarativeBase` and engine/session management in `backend/src/app/db/base.py` and `backend/src/app/db/session.py` (`PLAT-02`, `FR-002`)
- [X] T007 [P] Create `Organization` and `Store` ORM models in `backend/src/app/models/organization.py` and `backend/src/app/models/store.py`, enforcing `data-model.md` constraints for `organizations.code`, `stores.organization_id`, `stores.code`, `stores.timezone`, `stores.is_active`, and `UNIQUE (organization_id, id)` (`FR-002`, `FR-007`)
- [X] T008 [P] Create `User` ORM model in `backend/src/app/models/user.py`, enforcing `data-model.md` constraints for `users.organization_id`, `users.store_id`, `users.email`, `users.password_hash`, `users.role`, `users.is_active`, `users.preferences_json`, role/store `CHECK`, and composite FK `(organization_id, store_id)` (`FR-002`, `FR-004`, `FR-007`)
- [X] T009 [P] Create `UserSession` and `RefreshToken` ORM models in `backend/src/app/models/session.py`, enforcing `data-model.md` constraints for `user_sessions.user_id`, `user_sessions.expires_at`, `user_sessions.revoked_at`, `user_sessions.revocation_reason`, `refresh_tokens.session_id`, `refresh_tokens.token_hash`, `refresh_tokens.expires_at`, `refresh_tokens.used_at`, `refresh_tokens.revoked_at`, and `refresh_tokens.replaced_by_token_id` (`FR-003`, `ADR-035`)
- [X] T010 [P] Create `AuditLog` ORM model in `backend/src/app/models/audit_log.py`, enforcing `data-model.md` constraints for `audit_logs.occurred_at`, `audit_logs.event_type`, `audit_logs.outcome`, `audit_logs.visibility_scope`, and `audit_logs.details_json` (`FR-011`, `SEC-05`)
- [X] T011 [P] Create `PolicyRecord` ORM model in `backend/src/app/models/policy_record.py`, enforcing `data-model.md` constraints for `policy_records.organization_id`, `policy_records.store_id`, `policy_records.policy_key`, `policy_records.policy_value_json`, composite FK `(organization_id, store_id)`, and `UNIQUE NULLS NOT DISTINCT` for PostgreSQL 15+ (`FR-009`, `ADR-036`)
- [X] T012 [P] Create `Warehouse`, `SKU`, `Employee`, and `SalesRecord` ORM models in `backend/src/app/models/warehouse.py`, `backend/src/app/models/sku.py`, `backend/src/app/models/employee.py`, and `backend/src/app/models/sales_record.py`, enforcing `data-model.md` constraints for `warehouses.store_id`, `warehouses.code`, `warehouses.warehouse_type`, `warehouses` `UNIQUE (store_id, id)`, `skus.store_id`, `skus.sku_code`, `skus.unit_price`, `skus.reorder_level`, `skus` `UNIQUE (store_id, id)`, `employees.store_id`, `employees.employee_code`, `employees.is_active`, `sales_records.store_id`, `sales_records.sku_id`, `sales_records.sale_date`, `sales_records.external_ref`, `sales_records.quantity`, `sales_records.total_amount`, and composite FK `(store_id, sku_id)` (`PLAT-04`, `FR-009`)
- [X] T013 Configure Alembic in `backend/alembic.ini` and `backend/alembic/env.py` (using `MIGRATION_DATABASE_URL`), and author initial migration `backend/alembic/versions/0001_platform_foundation.py` creating all 11 tables, composite FKs, indexes, `BEFORE UPDATE OR DELETE` append-only trigger on `audit_logs`, `REVOKE UPDATE, DELETE, TRUNCATE ON audit_logs FROM PUBLIC`, and granting `SELECT, INSERT` on `audit_logs` to the pre-provisioned `app_runtime` role without requiring `CREATEROLE` (failing loudly if `app_runtime` does not exist) (depends on T006–T012) (`PLAT-02`, `FR-002`, `FR-011`)
- [X] T014 Implement `backend/src/app/core/security.py` with Argon2id password hashing/verification, JWT access token encode/decode (`sub`, `sid`, `jti`, `iat`, `exp`), and SHA-256 refresh token hashing (depends on T005) (`FR-003`, `ADR-035`)
- [X] T015 Implement `backend/src/app/services/audit_service.py` (`record_event`, `list_events`) with automatic redaction of sensitive keys (`password`, `password_hash`, `access_token`, `refresh_token`, `secret`) and `visibility_scope` filtering (depends on T010) (`FR-011`, `FR-012`, `SEC-05`)
- [X] T016 Implement `backend/src/app/core/deps.py` (`get_db`, `get_current_user`, `require_admin`, `require_store_access`) validating JWT signature/`exp`, verifying PostgreSQL `user_sessions.revoked_at IS NULL` and `users.is_active IS TRUE`, and deriving `role`/`organization_id`/`store_id` authoritatively from DB (depends on T008, T009, T014, T015) (`FR-003`, `FR-004`, `FR-007`, `FR-008`, `SEC-03`)
- [X] T017 Implement standard error envelope in `backend/src/app/schemas/common.py` and FastAPI app factory with global exception handlers (masking secrets/DB strings) in `backend/src/app/main.py` and `backend/src/app/api/router.py` (depends on T005, T016) (`PLAT-01`, `FR-012`, `FR-013`)
- [X] T018 Configure PostgreSQL test fixtures and Alembic migration setup in `backend/tests/conftest.py` (depends on T013, T017) (`PLAT-02`, `Principle X`)
- [X] T019 [P] Write unit tests for Argon2id hashing, JWT tamper/expiry rejection, and Pydantic `extra="forbid"` validation in `backend/tests/unit/test_security.py` (depends on T014) (`FR-003`, `FR-013`, `SC-001`)

**Checkpoint**: Foundation ready — user story phases can now proceed in priority order or parallel where independent.

---

## Phase 3: User Story 1 — Administrator Provisions and Governs Store & Manager Access (Priority: P1) 🎯 MVP

**Goal**: Deliver authentication, refresh-token rotation with replay detection, single/all-session logout, env-driven initial Admin bootstrap, Manager-only provisioning, and immediate global revocation on account deactivation.

**Independent Test**: Authenticate as bootstrapped Administrator, provision a Manager assigned to a store, test login/refresh/replay/logout, deactivate the Manager and confirm immediate rejection of active tokens, and verify Manager `403` on Admin endpoints.

### Implementation for User Story 1

- [X] T020 [P] [US1] Define Pydantic v2 auth and user governance schemas (`LoginRequest`, `RefreshRequest`, `LogoutRequest`, `TokenResponse`, `UserSummary`, `CreateManagerRequest` with `role` fixed to `Manager` and `extra="forbid"`, `UpdateManagerRequest`) in `backend/src/app/schemas/auth.py` and `backend/src/app/schemas/user.py` per `contracts/api-contracts.md` (`FR-003`, `FR-005`, `FR-013`)
- [X] T021 [US1] Implement `backend/src/app/repositories/user_repository.py` and `backend/src/app/repositories/session_repository.py` for user queries/updates, `user_sessions` creation/revocation, and `refresh_tokens` rotation-chain tracking (`used_at`, `replaced_by_token_id`) (depends on T008, T009) (`FR-003`, `FR-005`)
- [X] T022 [US1] Implement `backend/src/app/services/auth_service.py` handling login, refresh-token rotation, replay detection (revoking entire `user_sessions` family + `auth.refresh_replay_detected`), normal logout, logout-all (`all_sessions=True`), and audit logging (depends on T014, T015, T021) (`FR-003`, `FR-011`, `ADR-035`)
- [X] T023 [US1] Implement `backend/src/app/services/user_service.py` handling transactional, idempotent `bootstrap_initial_admin` (checking/creating `BOOTSTRAP_ORG_CODE` if missing, creating initial `Administrator` only if zero Admins exist, rolling back cleanly on missing config/failure without hardcoding `demo-org`), Manager-only provisioning (validating `store_id` in Admin's org, rolling back and raising `USER_ALREADY_EXISTS` for `409 Conflict` on duplicate email without exposing DB exception details), store reassignment, and transactional deactivation with immediate global session/token revocation (depends on T014, T015, T021) (`FR-005`, `FR-006`, `FR-012`, `FR-013`)
- [X] T024 [US1] Implement `backend/src/app/api/v1/auth.py` (`/auth/login`, `/auth/refresh`, `/auth/logout`, `/auth/me`) and `backend/src/app/api/v1/admin_users.py` (`/admin/users` returning `409 Conflict` `USER_ALREADY_EXISTS` on duplicate email, `/admin/users/{user_id}`, `/admin/users/{user_id}/deactivate`) and register routes in `backend/src/app/api/router.py` (depends on T016, T020, T022, T023) (`FR-003`, `FR-005`, `FR-006`, `FR-013`)
- [X] T025 [US1] Implement `bootstrap-admin` CLI command in `backend/src/app/cli.py` (depends on T023) (`FR-005`, `US1`)

### Tests for User Story 1

- [X] T026 [P] [US1] Write integration tests for login, refresh rotation, refresh-token replay detection, normal logout, and logout-all in `backend/tests/integration/test_auth_lifecycle.py` (depends on T018, T024) (`FR-003`, `SC-001`)
- [X] T027 [P] [US1] Write integration tests for `bootstrap-admin` (creating `BOOTSTRAP_ORG_CODE` + initial Admin independently of `seed-demo`, idempotency with zero duplicate orgs/Admins, clean rollback on failure), Admin-only Manager provisioning (using `conftest.py` Store fixture for MVP), duplicate-email `409 Conflict` (`USER_ALREADY_EXISTS`) without DB exception leakage, and Manager `403` rejection on Admin endpoints in `backend/tests/integration/test_admin_provisioning.py` (depends on T018, T024, T025) (`FR-004`, `FR-005`, `FR-006`, `FR-012`, `SC-001`)
- [X] T028 [P] [US1] Write integration tests for immediate global revocation of active JWTs, refresh tokens, and new logins upon account deactivation in `backend/tests/integration/test_account_deactivation.py` (depends on T018, T024) (`FR-005`, `SC-001`)

**Checkpoint**: User Story 1 (MVP) is complete and independently testable.

---

## Phase 4: User Story 2 — Manager Authenticates and Accesses Assigned Store Demo Data (Priority: P1)

**Goal**: Deliver environment-restricted deterministic demo seeding (`1` store, `2` warehouses, `20` SKUs, `7` employees, `14` days sales, baseline policies, demo Manager) and read-only store operational endpoints.

**Independent Test**: Run `seed-demo` in `development`/`demo` env, authenticate as the seeded Manager, query store/warehouse/SKU/employee/sales endpoints, verify exact counts and read-only behavior, and confirm `seed-demo` is idempotent and blocked in `production`.

### Implementation for User Story 2

- [X] T029 [P] [US2] Define Pydantic v2 response schemas (`StoreDetail`, `WarehouseOut`, `SkuOut`, `EmployeeOut`, `SalesRecordOut`) in `backend/src/app/schemas/store.py` per `contracts/api-contracts.md` (`FR-010`, `FR-013`)
- [X] T030 [US2] Implement `backend/src/app/repositories/store_repository.py` and `backend/src/app/services/store_service.py` with mandatory `store_id` scope enforcement and read-only queries (depends on T007, T012) (`FR-007`, `FR-008`, `FR-010`)
- [X] T031 [US2] Implement `backend/src/app/api/v1/stores.py` (`/stores/{store_id}`, `/warehouses`, `/skus`, `/employees`, `/sales`) and register in `backend/src/app/api/router.py` (depends on T016, T029, T030) (`FR-010`, `PLAT-04`)
- [X] T032 [US2] Implement `backend/src/app/services/seed_service.py` and `seed-demo` CLI command in `backend/src/app/cli.py` guarded by `APP_ENV in ('development', 'demo', 'test')`, performing transaction-safe idempotent upserts for 1 org, 1 store, 2 warehouses, 20 SKUs, 7 employees, 14 days sales, baseline configurable `policy_records`, and env-configured demo Manager (depends on T007, T008, T011, T012, T014, T015, T025) (`FR-009`, `PLAT-04`, `SC-003`)

### Tests for User Story 2

- [X] T033 [P] [US2] Write integration tests verifying exact demo counts (`1/2/20/7/14`), repeated-seed idempotency, `APP_ENV=production` block, unauthenticated `401` rejection, and Manager read-only access in `backend/tests/integration/test_demo_seed.py` (depends on T018, T031, T032) (`FR-009`, `FR-010`, `SC-001`, `SC-003`)

**Checkpoint**: User Story 2 is complete and independently testable.

---

## Phase 5: User Story 3 — Multi-Manager and Cross-Store Data Isolation (Priority: P1)

**Goal**: Enforce manager-private preference isolation and verify cross-store, cross-manager, spoofed-scope, and DB composite-FK isolation across multi-store and multi-manager scenarios.

**Independent Test**: Provision Store A/Store B and Manager A/Manager B; verify Manager A cannot access Store B data or Manager B's personal preferences (even within the same store), and verify DB rejects cross-store `sales_records`/`skus` references.

### Implementation for User Story 3

- [X] T034 [P] [US3] Define manager-private preference schemas (`PreferencesResponse`, `UpdatePreferencesRequest` with `extra="forbid"`) in `backend/src/app/schemas/preferences.py` per `contracts/api-contracts.md` (`FR-007`, `FR-013`)
- [X] T035 [US3] Implement `backend/src/app/api/v1/users.py` (`/users/me/preferences`, `/users/{user_id}/preferences`) enforcing `user_id == current_user.id` or `Administrator` oversight and register in `backend/src/app/api/router.py` (depends on T016, T021, T034) (`FR-007`, `FR-008`)

### Tests for User Story 3

- [X] T036 [P] [US3] Write unit tests for shared-store vs. manager-private isolation rules in `backend/tests/unit/test_isolation_rules.py` (depends on T016) (`FR-007`, `SC-002`)
- [X] T037 [P] [US3] Write integration tests for cross-store denial (Manager A -> Store B), cross-manager private preference denial (Manager A -> Manager B), spoofed `store_id`/`role` rejection, and PostgreSQL composite-FK cross-store rejection in `backend/tests/integration/test_data_isolation.py` (depends on T018, T031, T035) (`FR-007`, `FR-008`, `SEC-04`, `SC-002`)

**Checkpoint**: User Story 3 is complete and independently testable.

---

## Phase 6: User Story 4 — Persistent State, Audit Trail, and Platform Readiness (Priority: P2)

**Goal**: Deliver `/health` and `/ready` orchestration probes, role/scope-filtered `GET /api/v1/audit-logs`, and end-to-end verification of append-only enforcement, restart persistence, and secret-free logs.

**Independent Test**: Query `/health` and `/ready` (healthy + DB-unavailable `503`), verify `GET /api/v1/audit-logs` filtering for Admin vs. Manager, verify `UPDATE`/`DELETE` on `audit_logs` fails under `app_runtime`, and confirm restart persistence.

### Implementation for User Story 4

- [X] T038 [P] [US4] Implement `backend/src/app/api/v1/health.py` (`/health` liveness and `/ready` executing `SELECT 1` and returning `503` without DB credentials on failure) and register in `backend/src/app/main.py` (`FR-001`, `FR-012`, `SC-005`)
- [X] T039 [P] [US4] Define audit log response schemas in `backend/src/app/schemas/audit.py` and implement `backend/src/app/api/v1/audit_logs.py` (`GET /api/v1/audit-logs`) enforcing Admin full visibility vs. Manager `store_id == current_user.store_id AND visibility_scope == 'store_policy_permitted'` (depends on T015, T016) (`FR-006`, `FR-011`, `SEC-05`)

### Tests for User Story 4

- [X] T040 [P] [US4] Write integration tests for `/health` and `/ready` (healthy `200` within `< 1s` acceptance target per `SC-005`, plus DB-unavailable `503` with zero secret/DSN leakage) in `backend/tests/integration/test_health_ready.py` (depends on T018, T038) (`FR-001`, `FR-012`, `SC-005`)
- [X] T041 [P] [US4] Write integration tests for append-only `audit_logs` DB role/trigger rejection (`UPDATE`/`DELETE`), Admin vs. Manager visibility filtering, restart persistence, and zero secrets in logs/errors in `backend/tests/integration/test_audit_logs.py` (depends on T018, T039) (`FR-011`, `FR-012`, `SC-004`, `SC-006`)

**Checkpoint**: User Story 4 is complete and independently testable.

---

## Phase 7: Polish, Documentation & Verification

**Purpose**: Documentation alignment, quickstart validation, and AI-usage governance.

- [X] T042 [P] Create `backend/README.md` with local setup, Alembic migration, `bootstrap-admin`, `seed-demo`, and `pytest` instructions matching `specs/001-platform-foundation/quickstart.md` (`Principle XII`)
- [X] T043 [P] Verify `docs/requirements/REQUIREMENTS_TRACEABILITY.md` maps `PLAT-01`–`PLAT-04` and `SEC-03`–`SEC-05` to `001-platform-foundation` verification evidence (`Principle I`)
- [X] T044 Execute full `specs/001-platform-foundation/quickstart.md` validation (`alembic upgrade head`, `bootstrap-admin`, `seed-demo`, `/health`, `/ready`, `pytest`), run a dedicated PostgreSQL session-validation benchmark under documented local conditions to measure p95 latency against the `< 20ms` p95 objective (recording measured results separately from acceptance targets), and record implementation review notes in `docs/ai-usage-log.md` (depends on T026–T028, T033, T036, T037, T040–T043) (`Principle X`, `Principle XII`)

---

## Dependencies & Execution Order

### Phase Dependencies

- **Phase 1 (Setup)**: No dependencies — start immediately.
- **Phase 2 (Foundational)**: Depends on Phase 1 — **BLOCKS** all user stories (`T005`–`T019`).
- **Phase 3 (US1, P1)**, **Phase 4 (US2, P1)**, **Phase 5 (US3, P1)**, **Phase 6 (US4, P2)**: All depend on Phase 2 completion. Once Phase 2 is done, US1–US4 can execute sequentially in priority order (`US1 → US2 → US3 → US4`) or in parallel across separate developers/branches (noting `T032` `seed-demo` uses `cli.py` from `T025`, and `T037` integration tests exercise `stores.py` from `T031` alongside `users.py` from `T035`).
- **Phase 7 (Polish)**: Depends on Phases 3–6 completion.

### Parallel Opportunities

- **Phase 1**: `T003`, `T004` in parallel after `T001`–`T002`.
- **Phase 2**: `T006`–`T012` (DB setup + all 11 ORM models) in parallel after `T005`; `T019` unit tests in parallel with `T015`–`T018`.
- **Phase 3 (US1)**: `T020` in parallel with `T021`; `T026`, `T027`, `T028` integration test suites in parallel once `T024`–`T025` complete.
- **Phase 4 (US2)**: `T029` in parallel with `T030`.
- **Phase 5 (US3)**: `T034` in parallel with `T036`.
- **Phase 6 (US4)**: `T038` and `T039` in parallel; `T040` and `T041` in parallel.
- **Phase 7**: `T042` and `T043` in parallel before `T044`.

---

## Implementation Strategy

### MVP First (User Story 1 Only)

1. Complete **Phase 1 (Setup)** + **Phase 2 (Foundational)**.
2. Complete **Phase 3 (User Story 1)** (`T020`–`T028`).
3. **STOP and VALIDATE**: Run `pytest backend/tests/unit/test_security.py backend/tests/integration/test_auth_lifecycle.py backend/tests/integration/test_admin_provisioning.py backend/tests/integration/test_account_deactivation.py`.

### Incremental Delivery

1. Setup + Foundational → Core DB, migrations, security, and audit base ready.
2. Add **US1** → Auth, refresh-token rotation/replay detection, Admin bootstrap, Manager provisioning, and deactivation revocation verified.
3. Add **US2** → Deterministic demo seed (`1/2/20/7/14`) and store read APIs verified.
4. Add **US3** → Multi-manager and cross-store isolation verified.
5. Add **US4** → `/health`, `/ready`, and role-filtered append-only `audit_logs` verified.
6. Complete **Phase 7** → Full quickstart validation and documentation sign-off.

---

## Unresolved / Configurable Items Preserved

- `ACCESS_TOKEN_TTL_MINUTES` and `REFRESH_TOKEN_TTL_DAYS` remain environment-configurable (`T003`, `T005`; `ADR-035`).
- `policy_records` baseline numeric defaults remain configurable (`T011`, `T032`; `ADR-036`).
- Argon2id wheel compatibility (`pwdlib[argon2]` / `argon2-cffi`) is validated in `T002`.
- Multi-Administrator API provisioning remains out of scope (`T020`, `T023`).

