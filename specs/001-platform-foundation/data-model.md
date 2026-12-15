# Data Model: `001-platform-foundation`

**Feature**: Project Foundation and Multi-Manager Access  
**Database**: PostgreSQL (`ADR-014`)  
**ORM / Migrations**: SQLAlchemy 2.0.x + Alembic (`ADR-029`)

---

## 1. Entity-Relationship Overview

```text
organizations (1) ──< (N) stores (1) ──< (N) warehouses
      │                     │
      │                     ├──< (N) users (Manager scope; composite FK (org_id, store_id))
      │                     ├──< (N) skus
      │                     ├──< (N) employees
      │                     ├──< (N) sales_records (composite FK (store_id, sku_id) -> skus)
      │                     └──< (N) policy_records (composite FK (org_id, store_id) -> stores)
      │
      └──< (N) users (1) ──< (N) user_sessions (1) ──< (N) refresh_tokens
                     │
                     └──< (N) audit_logs (append-only; nullable actor for unauth logins)
```

---

## 2. Tables, Columns, Constraints, and Indexes

### 2.1 `organizations`
- `id`: `UUID` (PK, default `uuid4`)
- `code`: `VARCHAR(64)` (NOT NULL, UNIQUE)
- `name`: `VARCHAR(255)` (NOT NULL)
- `created_at`: `TIMESTAMPTZ` (NOT NULL, default `now()`)

### 2.2 `stores`
- `id`: `UUID` (PK)
- `organization_id`: `UUID` (FK -> `organizations.id`, NOT NULL, `ON DELETE RESTRICT`)
- `code`: `VARCHAR(64)` (NOT NULL)
- `name`: `VARCHAR(255)` (NOT NULL)
- `timezone`: `VARCHAR(64)` (NOT NULL, default `'UTC'`)
- `is_active`: `BOOLEAN` (NOT NULL, default `TRUE`)
- `created_at`: `TIMESTAMPTZ` (NOT NULL, default `now()`)
- **Constraints**:
  - `UNIQUE (organization_id, code)`
  - `UNIQUE (organization_id, id)` — target for composite tenant-consistency FKs in `users` and `policy_records`.
- **Indexes**: `ix_stores_organization_id`

### 2.3 `users`
- `id`: `UUID` (PK)
- `organization_id`: `UUID` (FK -> `organizations.id`, NOT NULL, `ON DELETE RESTRICT`)
- `store_id`: `UUID` (FK -> `stores.id`, NULLABLE, `ON DELETE RESTRICT`)
- `email`: `VARCHAR(255)` (NOT NULL, UNIQUE, lowercase normalized)
- `full_name`: `VARCHAR(255)` (NOT NULL)
- `password_hash`: `VARCHAR(255)` (NOT NULL — Argon2id hash)
- `role`: `VARCHAR(32)` (NOT NULL, `CHECK (role IN ('Administrator', 'Manager'))`)
- `is_active`: `BOOLEAN` (NOT NULL, default `TRUE`)
- `preferences_json`: `JSONB` (NOT NULL, default `'{}'`) — *manager-private preferences*
- `created_at`: `TIMESTAMPTZ` (NOT NULL, default `now()`)
- `updated_at`: `TIMESTAMPTZ` (NOT NULL, default `now()`)
- **Constraints**:
  - `CHECK ((role = 'Manager' AND store_id IS NOT NULL) OR (role = 'Administrator'))` — prevents unscoped Managers.
  - `FOREIGN KEY (organization_id, store_id) REFERENCES stores(organization_id, id) ON DELETE RESTRICT` (`MATCH SIMPLE`) — guarantees that whenever `store_id` is set, the assigned store belongs to the user's `organization_id`.
- **Indexes**: `ix_users_organization_id`, `ix_users_store_id`, `ix_users_email` (unique).

### 2.4 `user_sessions`
- `id`: `UUID` (PK — embedded as `sid` claim in JWT access tokens; represents one token family)
- `user_id`: `UUID` (FK -> `users.id`, NOT NULL, `ON DELETE CASCADE`)
- `issued_at`: `TIMESTAMPTZ` (NOT NULL, default `now()`)
- `expires_at`: `TIMESTAMPTZ` (NOT NULL)
- `revoked_at`: `TIMESTAMPTZ` (NULLABLE — set on logout, replay detection, or account deactivation)
- `revocation_reason`: `VARCHAR(64)` (NULLABLE — e.g., `'logout'`, `'logout_all'`, `'user_deactivated'`, `'refresh_replay_detected'`)
- `last_used_at`: `TIMESTAMPTZ` (NULLABLE)
- **Indexes**: `ix_user_sessions_user_id_active` (`user_id`, `revoked_at`), `ix_user_sessions_expires_at`.

### 2.5 `refresh_tokens` *(Token Rotation History)*
- `id`: `UUID` (PK)
- `session_id`: `UUID` (FK -> `user_sessions.id`, NOT NULL, `ON DELETE CASCADE`)
- `token_hash`: `VARCHAR(128)` (NOT NULL, UNIQUE — SHA-256 hex of opaque refresh token)
- `issued_at`: `TIMESTAMPTZ` (NOT NULL, default `now()`)
- `expires_at`: `TIMESTAMPTZ` (NOT NULL)
- `used_at`: `TIMESTAMPTZ` (NULLABLE — set when rotated; non-null reuse triggers replay detection)
- `revoked_at`: `TIMESTAMPTZ` (NULLABLE — set on logout, deactivation, or replay detection)
- `replaced_by_token_id`: `UUID` (FK -> `refresh_tokens.id`, NULLABLE)
- **Indexes**: `ix_refresh_tokens_session_id`, `ix_refresh_tokens_token_hash` (unique).

### 2.6 `warehouses` *(Shared Store Operational Data)*
- `id`: `UUID` (PK)
- `store_id`: `UUID` (FK -> `stores.id`, NOT NULL, `ON DELETE RESTRICT`)
- `code`: `VARCHAR(64)` (NOT NULL)
- `name`: `VARCHAR(255)` (NOT NULL)
- `warehouse_type`: `VARCHAR(64)` (NOT NULL — e.g., `'backroom'`, `'secondary'`)
- `created_at`: `TIMESTAMPTZ` (NOT NULL, default `now()`)
- **Constraints**: `UNIQUE (store_id, code)`, `UNIQUE (store_id, id)`
- **Indexes**: `ix_warehouses_store_id`.

### 2.7 `skus` *(Shared Store Operational Data)*
- `id`: `UUID` (PK)
- `store_id`: `UUID` (FK -> `stores.id`, NOT NULL, `ON DELETE RESTRICT`)
- `sku_code`: `VARCHAR(64)` (NOT NULL)
- `name`: `VARCHAR(255)` (NOT NULL)
- `category`: `VARCHAR(128)` (NOT NULL)
- `unit_price`: `NUMERIC(10, 2)` (NOT NULL, `CHECK (unit_price >= 0)`)
- `reorder_level`: `INTEGER` (NOT NULL, `CHECK (reorder_level >= 0)`)
- `created_at`: `TIMESTAMPTZ` (NOT NULL, default `now()`)
- **Constraints**:
  - `UNIQUE (store_id, sku_code)`
  - `UNIQUE (store_id, id)` — target for composite FK from `sales_records` ensuring same-store SKU integrity.
- **Indexes**: `ix_skus_store_id`, `ix_skus_category`.

### 2.8 `employees` *(Shared Store Operational Data)*
- `id`: `UUID` (PK)
- `store_id`: `UUID` (FK -> `stores.id`, NOT NULL, `ON DELETE RESTRICT`)
- `employee_code`: `VARCHAR(64)` (NOT NULL)
- `full_name`: `VARCHAR(255)` (NOT NULL)
- `job_role`: `VARCHAR(128)` (NOT NULL)
- `is_active`: `BOOLEAN` (NOT NULL, default `TRUE`)
- `created_at`: `TIMESTAMPTZ` (NOT NULL, default `now()`)
- **Constraints**: `UNIQUE (store_id, employee_code)`
- **Indexes**: `ix_employees_store_id`.

### 2.9 `sales_records` *(Shared Store Operational Data)*
- `id`: `UUID` (PK)
- `store_id`: `UUID` (FK -> `stores.id`, NOT NULL, `ON DELETE RESTRICT`)
- `sku_id`: `UUID` (NOT NULL)
- `sale_date`: `DATE` (NOT NULL)
- `external_ref`: `VARCHAR(64)` (NOT NULL — deterministic seed/transaction key for idempotency)
- `quantity`: `INTEGER` (NOT NULL, `CHECK (quantity > 0)`)
- `total_amount`: `NUMERIC(12, 2)` (NOT NULL, `CHECK (total_amount >= 0)`)
- `created_at`: `TIMESTAMPTZ` (NOT NULL, default `now()`)
- **Constraints**:
  - `UNIQUE (store_id, external_ref)`
  - `FOREIGN KEY (store_id, sku_id) REFERENCES skus(store_id, id) ON DELETE RESTRICT` — prevents a sales record in Store B from referencing an SKU in Store A.
- **Indexes**: `ix_sales_records_store_date` (`store_id`, `sale_date`), `ix_sales_records_sku_id`.

### 2.10 `policy_records`
- `id`: `UUID` (PK)
- `organization_id`: `UUID` (FK -> `organizations.id`, NOT NULL)
- `store_id`: `UUID` (NULLABLE — `NULL` means org-wide default, non-null means store override)
- `policy_key`: `VARCHAR(128)` (NOT NULL)
- `policy_value_json`: `JSONB` (NOT NULL)
- `updated_by_user_id`: `UUID` (FK -> `users.id`, NULLABLE)
- `updated_at`: `TIMESTAMPTZ` (NOT NULL, default `now()`)
- **Constraints**:
  - `FOREIGN KEY (organization_id, store_id) REFERENCES stores(organization_id, id) ON DELETE RESTRICT` (`MATCH SIMPLE`) — guarantees store-level policies belong to a store within `organization_id`.
  - `UNIQUE NULLS NOT DISTINCT (organization_id, store_id, policy_key)` — **Requires PostgreSQL 15+** (matches `plan.md` target PostgreSQL 15+). *Fallback if ever deployed on PostgreSQL 14*: replace with a functional unique index on `(organization_id, COALESCE(store_id, '00000000-0000-0000-0000-000000000000'::uuid), policy_key)`.

### 2.11 `audit_logs` *(Append-Only)*
- `id`: `UUID` (PK)
- `occurred_at`: `TIMESTAMPTZ` (NOT NULL, default `now()`)
- `organization_id`: `UUID` (FK -> `organizations.id`, NULLABLE)
- `store_id`: `UUID` (FK -> `stores.id`, NULLABLE)
- `actor_user_id`: `UUID` (FK -> `users.id`, NULLABLE — NULL for failed unauthenticated login attempts)
- `actor_role`: `VARCHAR(32)` (NULLABLE)
- `event_type`: `VARCHAR(64)` (NOT NULL — e.g., `auth.login_success`, `auth.login_failed`, `auth.logout`, `auth.logout_all`, `auth.refresh_failed`, `auth.refresh_replay_detected`, `authz.denied`, `admin.user_created`, `admin.user_updated`, `admin.user_deactivated`, `system.bootstrap`, `system.seed`)
- `target_type`: `VARCHAR(64)` (NULLABLE)
- `target_id`: `VARCHAR(128)` (NULLABLE)
- `outcome`: `VARCHAR(32)` (NOT NULL — `'success'`, `'denied'`, `'failure'`)
- `visibility_scope`: `VARCHAR(32)` (NOT NULL — `'admin_only'` vs `'store_policy_permitted'`)
- `details_json`: `JSONB` (NOT NULL, default `'{}'` — sanitized; zero secrets/passwords/tokens)
- **Append-Only Enforcement**:
  - Runtime DB role (`app_runtime`) is granted only `SELECT, INSERT` on `audit_logs` (`UPDATE`, `DELETE`, `TRUNCATE` revoked).
  - A PostgreSQL `BEFORE UPDATE OR DELETE` trigger raises an exception to block mutations at the database layer.
  - Application writes occur solely via `audit_service.py` (no update/delete methods).
  - *Scope note*: This prevents application-layer tampering; it does not claim protection against a PostgreSQL `SUPERUSER`.
- **Indexes**: `ix_audit_logs_occurred_at`, `ix_audit_logs_store_visibility` (`store_id`, `visibility_scope`, `occurred_at`), `ix_audit_logs_event_type`.

---

## 3. Data Isolation Rules

| Data Category | Tables / Fields | `Administrator` Access | `Manager` Access |
|---|---|---|---|
| **Shared Store Operational Data** | `stores`, `warehouses`, `skus`, `employees`, `sales_records`, store-scoped `policy_records` | Read/Manage across org | Read-only for **own `store_id`**; 403/denied for any other `store_id` |
| **Manager-Private Data** | `user_sessions`, `refresh_tokens`, `users.preferences_json`, own `users` profile | Security oversight (list/revoke sessions, manage accounts) | **Own `user_id` only**; 403/denied for another Manager's profile/sessions |
| **Audit Logs** | `audit_logs` | All records | Only records where `store_id = current_user.store_id` AND `visibility_scope = 'store_policy_permitted'` |

---

## 4. Migration Strategy

- Managed via **Alembic** (`alembic/` under `backend/`), using a single initial baseline migration (`0001_platform_foundation`) creating all 11 tables, composite FKs, constraints, indexes, and the `audit_logs` append-only trigger.
- Migrations run cleanly against an empty PostgreSQL database and are verified via upgrade/downgrade tests in `pytest`.
- Seed and bootstrap routines run *after* migrations and are strictly idempotent.

