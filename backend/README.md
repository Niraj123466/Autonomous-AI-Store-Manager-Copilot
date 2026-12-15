# Autonomous AI Store Manager — Backend (`001-platform-foundation`)

Foundational FastAPI + PostgreSQL service providing authentication, JWT + refresh-token rotation with replay detection, server-side RBAC (`Administrator` / `Manager`), organization/store/manager-level data isolation, append-only audit logging, initial Administrator bootstrap, and deterministic demo seeding.

## Prerequisites

- Python `3.11+` (`uv` recommended)
- PostgreSQL `15+`

## Setup

1. Create and activate the virtual environment, then install dependencies:
   ```bash
   cd backend
   uv venv .venv
   uv pip install --python .venv/bin/python -e ".[dev]"
   ```
2. Copy `.env.example` to `.env` and set strong local secrets:
   ```bash
   cp .env.example .env
   ```
3. **Provision PostgreSQL roles** (run once as a PostgreSQL superuser/DBA):
   - Create the restricted runtime role `app_runtime` (without `CREATEROLE` or DDL ownership) before running Alembic migrations.
   - Set `MIGRATION_DATABASE_URL` to the schema-owner connection and `DATABASE_URL` to the `app_runtime` connection.
4. **Apply migrations** (using `MIGRATION_DATABASE_URL`):
   ```bash
   .venv/bin/alembic upgrade head
   ```
5. **Bootstrap initial Administrator** (idempotent, works in all environments):
   ```bash
   .venv/bin/python -m app.cli bootstrap-admin
   ```
6. **Seed demo store data** (`development` / `demo` / `test` only; blocked in `production`):
   ```bash
   .venv/bin/python -m app.cli seed-demo
   ```

## Running the Service

```bash
.venv/bin/uvicorn app.main:app --reload
```

- Liveness: `GET /health`
- Readiness: `GET /ready`
- OpenAPI docs: `GET /docs`

## Quality & Tests

```bash
.venv/bin/ruff check src tests
.venv/bin/mypy src/app
TEST_DATABASE_URL=postgresql+psycopg://postgres:postgres@localhost:5432/store_manager_test .venv/bin/pytest -v
```

