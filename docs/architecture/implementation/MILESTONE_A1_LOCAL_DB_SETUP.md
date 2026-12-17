# Milestone A.1 — Local Database Roles & Non-Superuser Test Setup

> **Scope**: Milestone A.1 only (Roles, Configuration, and Non-Superuser Test Infrastructure)
> **Pending for A.2–A.5**: `security_ctx` functions, `core/deps.py` & worker context wiring, `FORCE ROW LEVEL SECURITY` (`0012`), `analytics_readonly` pool & 30s tickets (`A.5`), and `0013` seeds (`A.6`).

---

## 1. Required Database Roles

| Role | Purpose | Privileges |
|---|---|---|
| `postgres` (or DBA owner) | Runs Alembic migrations (`MIGRATION_DATABASE_URL`) | Schema owner; never used at runtime. |
| `app_runtime` | FastAPI & `AutonomousWorkerService` (`DATABASE_URL`) | `LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS` |
| `analytics_readonly` | Dedicated NL-to-SQL pool (`ANALYTICS_DATABASE_URL`) | `LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS`; **zero** membership in `app_runtime`. |

---

## 2. Provisioning Local Roles Safely

Run the idempotent provisioning script as a PostgreSQL superuser/DBA **before** running Alembic migrations (never commit real passwords):

```bash
psql "$MIGRATION_DATABASE_URL" \
  -v app_runtime_password="'<STRONG_LOCAL_RUNTIME_PASSWORD>'" \
  -v analytics_readonly_password="'<STRONG_LOCAL_ANALYTICS_PASSWORD>'" \
  -f backend/scripts/provision_local_db_roles.sql
```

*Note*: Schema/view creation and table grants for `analytics_readonly` are **not** in this script; they belong to Alembic migrations `0011` and `0012`.

---

## 3. Environment Variables

- `MIGRATION_DATABASE_URL`: Schema-owner connection for Alembic.
- `DATABASE_URL`: `app_runtime` connection.
- `ANALYTICS_DATABASE_URL`: `analytics_readonly` connection (must use a role distinct from `DATABASE_URL` and `MIGRATION_DATABASE_URL`; never falls back to runtime credentials).
- `TEST_DATABASE_URL`: Existing integration test DB URL (backward compatible for `db_session` and `client`).
- `TEST_RUNTIME_DATABASE_URL`: Non-superuser `app_runtime` test DB URL for `runtime_db_session`.
- `TEST_ANALYTICS_DATABASE_URL`: Non-superuser `analytics_readonly` test DB URL for `analytics_db_session`.

---

## 4. Verification Status (A.1 vs. A.2–A.5)

- **Implemented in A.1**: Role provisioning script, `Settings.analytics_database_url` + role-separation validation + fail-closed `require_analytics_database_url()`, non-superuser `runtime_db_session` and `analytics_db_session` fixtures with `rolsuper`/`rolbypassrls`/`pg_has_role` guards.
- **Pending for A.2–A.5**: `security_ctx` schema/functions, `FORCE ROW LEVEL SECURITY` (`0012`), `analytics_readonly` SQLAlchemy pool, and 30s hash-only CSPRNG tickets. RLS isolation is **not** claimed verified in A.1.

