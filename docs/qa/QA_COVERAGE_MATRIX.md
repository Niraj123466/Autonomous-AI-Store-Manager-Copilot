# Autonomous AI Store Manager — QA Coverage Matrix

**Date:** 2026-12-22

| Area | Unit Tests | Static (`ruff`/`mypy`) | Frontend Vitest/Build | Live Browser UI | Postgres Integration | Docker E2E |
|---|---|---|---|---|---|---|
| **Auth / Sessions / Refresh** | Covered | Ruff PASS | Covered (3 tests) | Verified (silent 401 refresh) | **BLOCKED** (no `TEST_DATABASE_URL`) | **BLOCKED** |
| **RBAC / RLS / Tenant Isolation** | Covered | Ruff PASS | Covered | Cross-org Copilot blocked | **BLOCKED** (no `TEST_DATABASE_URL`) | **BLOCKED** |
| **Store Overview (`/`)** | N/A | N/A | Covered (2 tests) | Audited (`UI-001`, `003`, `004`, `012`) | **BLOCKED** | **BLOCKED** |
| **Copilot Chat & Guardrails (`/copilot`)** | Covered (30+ tests) | Ruff PASS, 1 mypy err (`copilot_service.py`) | Covered (5 tests) | Verified (39+ live Gemini turns) | **BLOCKED** (29 skipped) | **BLOCKED** |
| **Approvals (`AUT-12`, `AUT-13`)** | Covered | Ruff PASS | Covered | Inspected persisted threads | **BLOCKED** | **BLOCKED** |
| **Autonomous Exec (`AUT-11..30`)** | Covered | Ruff PASS, 1 mypy err (`autonomous_policy_service.py`) | Covered | `AUT-30` bug fixed (unit-verified) | **BLOCKED** | **BLOCKED** |
| **Monitoring (`MON-01..10`)** | Covered | Ruff PASS, 2 mypy err (`monitoring_policy_service.py`) | Covered | Audited (`UI-010`, `015`) | **BLOCKED** | **BLOCKED** |
| **Activity Builder / Workflows** | Covered | Ruff PASS | Covered (2 tests) | Audited (`UI-007`–`009`, `018`) | **BLOCKED** | **BLOCKED** |
| **MCP Governance (`/mcp`)** | Covered | Ruff PASS | Covered | Audited (`UI-020`) | **BLOCKED** (1 crash `SYS-BUG-001`) | **BLOCKED** |
| **User Management (`/users`)** | Covered | Ruff PASS | Covered | Audited (`UI-011`) | **BLOCKED** | **BLOCKED** |
| **Deployment / Worker (`docker-compose.yml`)** | N/A | N/A | N/A | N/A | N/A | **BLOCKED** (`SYS-BUG-003` inspected) |

**Legend:** `Verified` = actually executed against live running app; `Covered` = executed via automated test suite; `BLOCKED` = skipped due to missing `TEST_DATABASE_URL` or Docker runtime in this session.

