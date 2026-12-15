# Implementation Plan: Project Foundation and Multi-Manager Access

**Branch**: `001-platform-foundation` | **Date**: 2026-12-16 | **Spec**: [spec.md](file:///Users/nirajvaijinathmore/Desktop/autonomous-store-manager/specs/001-platform-foundation/spec.md)

**Input**: Feature specification from `/specs/001-platform-foundation/spec.md`

## Summary

Build the foundational backend service, PostgreSQL persistence layer, authentication/session revocation lifecycle, server-side RBAC (`Administrator` and `Manager`), organization/store/manager-level data isolation, append-only audit logging, environment-driven initial Administrator bootstrap, and deterministic demo environment seeding (`1` store, `2` warehouses, `20` SKUs, `7` employees, `14` days of sales history). Operational monitoring (`MON-*`), autonomous execution (`AUT-*`), RAG, MCP, voice, and conversational copilot features are explicitly excluded from this feature.

## Technical Context

**Language/Version**: Python 3.11+  
**Primary Dependencies**: FastAPI, SQLAlchemy 2.0.x, Alembic, Pydantic v2.x + `pydantic-settings`, `psycopg` (v3), Argon2id (`pwdlib[argon2]` / `argon2-cffi`, subject to wheel validation), PyJWT (or `python-jose` alternative — prefer `PyJWT`)  
**Storage**: PostgreSQL 15+ (Redis intentionally **not** added in `001-platform-foundation`; see [research.md](file:///Users/nirajvaijinathmore/Desktop/autonomous-store-manager/specs/001-platform-foundation/research.md))  
**Testing**: Pytest (`pytest`, `httpx` / FastAPI `TestClient`)  
**Target Platform**: Linux container (Docker / Kubernetes) and macOS/Linux local development  
**Project Type**: Backend web service (`backend/`)  
**Performance Goals**: Health/readiness checks `< 1s`; measurable objective of `< 20ms` p95 for indexed PostgreSQL session validation under demo load (to be benchmarked during implementation, without assuming unverified sub-millisecond DB round-trips)  
**Constraints**: Immediate global session revocation on logout/deactivation; zero secrets in code/logs; strict server-side RBAC and scope isolation  
**Scale/Scope**: 1 store, 2 warehouses, 20 SKUs, 7 employees, 14 days of sales history; schema/RBAC extensible to multiple stores and managers

## Constitution Check

*GATE: Must pass before Phase 0 research. Re-check after Phase 1 design.*

| Principle | Pre-Design & Post-Design Gate Status | Evidence / Alignment |
|---|---|---|
| **I. Requirements Traceability & SRS Compliance** | PASS | Maps directly to `PLAT-01`–`PLAT-04`, `SEC-03`–`SEC-05`. Excludes all `MON-*`, `AUT-*`, and excluded PDF activities. |
| **II. Modular, Extensible Architecture** | PASS | Clean separation: `api/` -> `services/` -> `repositories/` -> `models/`, with `core/` security & config. |
| **III. Controlled Agent Reasoning / LangGraph** | PASS (N/A) | No LLM/agent orchestration introduced in this foundational feature. |
| **IV. Deterministic Business Logic** | PASS | All auth, RBAC, scope checks, and seed quantities are 100% deterministic. |
| **V. Dynamic MCP Registration** | PASS (N/A) | Deferred to `003-mcp-tool-registry`. |
| **VI. Security, RBAC & Manager Isolation** | PASS | Server-side RBAC, Argon2id hashing, env-driven admin bootstrap, store vs. manager-private isolation, zero secrets in logs. |
| **VII. A/H Classification & Human Approval** | PASS (N/A) | No background autonomous execution or chat actions in this feature. |
| **VIII. Persistent Workflows, Audit & Idempotency** | PASS | PostgreSQL persistence, append-only `audit_logs`, idempotent bootstrap & seed, immediate session revocation. |
| **IX. Source-System Verification** | PASS | Readiness probe verifies live DB connectivity; seed/bootstrap verify persisted counts. |
| **X. Automated Testing & Code Quality** | PASS | Pytest suite covers unit + integration + security/isolation/revocation/idempotency tests. |
| **XI. API Contracts & DB Integrity** | PASS | Strict Pydantic v2 contracts (`extra="forbid"`), PostgreSQL FKs/checks/unique constraints, Alembic migrations. |
| **XII. Documentation & Interview-Readiness** | PASS | Design rationale, trade-offs, and security implications documented in `research.md`, `data-model.md`, `contracts/`. |

## Project Structure

### Documentation (this feature)

```text
specs/001-platform-foundation/
├── spec.md                      # Clarified feature specification
├── checklists/requirements.md   # Spec quality checklist
├── plan.md                      # This file
├── research.md                  # Phase 0 technical decisions & trade-offs
├── data-model.md                # Phase 1 PostgreSQL schema, constraints & isolation matrix
├── quickstart.md                # Phase 1 validation & run guide
└── contracts/
    └── api-contracts.md         # Phase 1 REST API & error contracts
```

### Source Code (repository root)

```text
backend/
├── alembic/
│   ├── env.py
│   └── versions/
│       └── 0001_platform_foundation.py
├── alembic.ini
├── pyproject.toml
├── src/
│   └── app/
│       ├── __init__.py
│       ├── main.py              # FastAPI app factory, lifespan, exception handlers
│       ├── cli.py               # CLI entrypoints: bootstrap-admin, seed-demo
│       ├── core/
│       │   ├── config.py        # pydantic-settings (DB URLs, JWT secret, TTLs, bootstrap env)
│       │   ├── security.py      # Argon2id hashing, JWT encode/decode, token hashing
│       │   └── deps.py          # get_db, get_current_user, require_admin, require_store_access
│       ├── db/
│       │   ├── base.py          # SQLAlchemy 2.0 DeclarativeBase
│       │   └── session.py       # Engine & SessionLocal factory
│       ├── models/              # SQLAlchemy ORM entities (11 tables, incl. refresh_tokens)
│       ├── schemas/             # Pydantic v2 request/response contracts (auth, user, preferences, store, audit, common)
│       ├── repositories/        # Scope-enforced DB queries
│       ├── services/
│       │   ├── auth_service.py
│       │   ├── user_service.py
│       │   ├── store_service.py
│       │   ├── audit_service.py
│       │   └── seed_service.py
│       └── api/
│           ├── router.py
│           └── v1/
│               ├── health.py
│               ├── auth.py
│               ├── users.py
│               ├── admin_users.py
│               ├── stores.py
│               └── audit_logs.py
└── tests/
    ├── conftest.py              # Ephemeral test DB / transaction rollback fixtures
    ├── unit/
    │   ├── test_security.py     # Argon2id hashing, JWT validation, schema extra="forbid"
    │   └── test_isolation_rules.py
    └── integration/
        ├── test_health_ready.py
        ├── test_auth_lifecycle.py       # Login, refresh rotation, replay detection, logout & logout-all
        ├── test_admin_provisioning.py   # Bootstrap idempotency, Admin-only RBAC
        ├── test_account_deactivation.py # Immediate global session/JWT revocation
        ├── test_data_isolation.py       # Cross-store & cross-manager isolation
        ├── test_demo_seed.py            # Exact counts (1,2,20,7,14) & seed idempotency
        └── test_audit_logs.py           # Append-only DB trigger/role enforcement, Admin vs Manager visibility, no secrets
```

**Structure Decision**: Backend-only modular layout under `backend/` aligned with `ADR-012` (Python + FastAPI), `ADR-014` (PostgreSQL), and `ADR-018` (Pytest). Frontend (`React + TypeScript`, `ADR-015`) will be added when `007-supervisor-dashboard` / UI features are planned.

## Implementation Phases

1. **Phase 1 — Project & Database Foundation**: Initialize `backend/pyproject.toml`, `core/config.py`, `db/base.py`, `db/session.py`, SQLAlchemy 2.0 models, and Alembic initial migration (`0001_platform_foundation`).
2. **Phase 2 — Security, Auth & Session Revocation**: Implement `core/security.py` (Argon2id + JWT + SHA-256 refresh hashing), `auth_service.py`, `core/deps.py` (server-side session + `is_active` check on every protected request), and `/auth/*` endpoints.
3. **Phase 3 — RBAC, Isolation, Admin Governance & Audit**: Implement `audit_service.py`, `user_service.py`, `admin_users.py`, `users.py` (manager-private preferences), and `audit_logs.py` (role/visibility filtering).
4. **Phase 4 — Bootstrap, Deterministic Demo Seed & Store Reads**: Implement `seed_service.py`, `cli.py` (`bootstrap-admin`, `seed-demo`), `store_service.py`, `stores.py` read endpoints, and `/health` + `/ready`.
5. **Phase 5 — Verification & Container Readiness**: Run full `pytest` suite (unit + integration + security/isolation/idempotency), verify Alembic clean-DB migration, and prepare Dockerfile/Compose target for local PostgreSQL + FastAPI verification.

## Testing Strategy

- **Unit Tests**: Password hashing/verification, JWT signing/expiry/tamper rejection, Pydantic `extra="forbid"` rejection of privilege-escalation fields (`role`, `store_id`).
- **Integration Tests (PostgreSQL-backed)**:
  - *Unauthorized Access*: `401` on missing/invalid/expired tokens; `403` when `Manager` calls Admin endpoints.
  - *Cross-Store Isolation*: `Manager A` (Store A) requesting Store B's warehouses/SKUs/employees/sales/audit logs receives `403` + `authz.denied` audit entry.
  - *Cross-Manager Private Isolation*: `Manager A` requesting `Manager B`'s personal preferences within the same store receives `403`.
  - *Account Deactivation, Logout & Replay*: Active JWT access tokens and refresh tokens are rejected immediately after logout, logout-all, Admin deactivation, or refresh-token replay detection.
  - *Database Integrity & Append-Only Audit*: Cross-store `sales_records`/`skus` FK violation and cross-org `users`/`stores` FK violation are rejected by PostgreSQL; `UPDATE`/`DELETE` on `audit_logs` fails under runtime DB role and trigger.
  - *Bootstrap & Seed Idempotency*: Repeated `bootstrap-admin` and `seed-demo` runs preserve exact counts (`1` store, `2` warehouses, `20` SKUs, `7` employees, `14` days sales) and never duplicate records; `seed-demo` refuses to run in `production`.
  - *Secrets Hygiene*: Assert `password`, `password_hash`, `JWT_SECRET_KEY`, and `DATABASE_URL` never appear in API error bodies or `audit_logs`.

## Remaining / Configurable Decisions

- Exact `ACCESS_TOKEN_TTL_MINUTES` (recommended default `15`) and `REFRESH_TOKEN_TTL_DAYS` (recommended default `7`) remain environment-configurable (`ADR-035`).
- Exact `policy_records` numeric defaults remain environment/seed-configurable (`ADR-036`) without hardcoding future `MON-*`/`AUT-*` thresholds.
- Argon2id (`pwdlib[argon2]` / `argon2-cffi`) wheel compatibility will be confirmed when initializing `backend/pyproject.toml` during `/speckit-implement`.

## Complexity Tracking

No Constitution Check violations. PostgreSQL-only session validation avoids unnecessary Redis complexity in this phase.
