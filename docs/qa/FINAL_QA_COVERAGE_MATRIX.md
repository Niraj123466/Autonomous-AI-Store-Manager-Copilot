# Autonomous AI Store Manager — Final QA Coverage Matrix

**Date:** 2026-12-22

| Feature / Layer | Unit Tests | Ruff / Mypy | Vitest / TS / Build | Live Browser UI | Postgres Integration | Docker CLI |
|---|---|---|---|---|---|---|
| **Auth / JWT / Refresh** | PASS | PASS | PASS | PASS (silent 401 refresh) | BLOCKED (`TEST_DATABASE_URL` unset) | BLOCKED |
| **RBAC / Tenant Isolation** | PASS | PASS | PASS | PASS (`/users` redirect, `SEC-CROSS`) | BLOCKED | BLOCKED |
| **Store Overview (`/`)** | N/A | N/A | PASS (5 tests) | PASS (`UI-001`, `003`, `004`, `012`, `015`) | BLOCKED | BLOCKED |
| **Copilot & Guardrails (`/copilot`)** | PASS | PASS | PASS (6 tests) | PASS (`BUG-002`–`011`, `UI-017`, `020`) | BLOCKED | BLOCKED |
| **Approvals (`AUT-12`, `AUT-13`)** | PASS | PASS | PASS | Inspected persisted threads | BLOCKED | BLOCKED |
| **Autonomous Exec (`AUT-11..30`)** | PASS | PASS | PASS (3 tests) | PASS (`UI-005`, `006`, `013`) | BLOCKED | BLOCKED |
| **Monitoring (`MON-01..10`)** | PASS | PASS | PASS | PASS (`UI-010`, `015`, `019`) | BLOCKED | BLOCKED |
| **Activity Builder / Triggers** | PASS | PASS | PASS (3 tests) | PASS (`UI-007`–`009`, `018`, `019`) | BLOCKED | BLOCKED |
| **Audit Logs (`/audit-logs`)** | PASS | PASS | PASS | PASS (`UI-014` green badges) | BLOCKED | BLOCKED |
| **MCP Governance (`/mcp`)** | PASS | PASS | PASS | Unit-verified (`UI-020`, Admin-only) | BLOCKED (`SYS-BUG-001` skip-verified) | BLOCKED |
| **User Management (`/users`)** | PASS | PASS | PASS | Unit-verified (`UI-011`, Admin-only) | BLOCKED | BLOCKED |
| **Config & Compose (`SYS-BUG-003`)** | PASS (6 tests) | PASS | N/A | N/A | N/A | BLOCKED (YAML syntax PASS) |

**Legend:** `PASS` = executed and succeeded with evidence; `BLOCKED` = could not execute due to missing `TEST_DATABASE_URL` or unavailable Docker Compose CLI in this environment.

