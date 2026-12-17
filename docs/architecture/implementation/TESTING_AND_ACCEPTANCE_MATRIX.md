# Testing and Acceptance Matrix

> **Phase**: Phase 2.2 — Implementation Readiness Review (No Tests Executed or Modified)
> **Rule**: All PostgreSQL RLS/permission suites must run via `runtime_db_session` (`app_runtime`) and `analytics_db_session` (`analytics_readonly`) non-superuser fixtures.

## 1. Milestone Gate Mapping (20 Phase 2 Suites + 3 Phase 1 Mandatory Criteria)

| Milestone | Test Category | Mapped Acceptance Suites & Verification | Gate Requirement to Advance |
|---|---|---|---|
| **A.1–A.6 (Foundation)** | DB/RLS, Migration, Unit | A.1 (`0009`–`0011`, roles, fixtures) -> A.2 (`security_ctx` funcs) -> A.3 (context-aware `deps.py` & worker + full existing regression) -> A.4 (`0012` `FORCE RLS` activation) -> A.5 (`analytics_readonly` pool + 30s hash-only tickets) -> A.6 (`0013` seeds + Phase 1 Tests 1–26) | A.4 blocked until A.3 passes; 100% pass under `app_runtime` & `analytics_readonly` |
| **B (Phase 2 DB)** | DB/RLS, Migration | Phase 2 Tests 9 (immutability), 11 (Phase 2 RLS), 13 (upgrade/rollback preservation), 20 (composite FKs) | Clean `0014` upgrade/downgrade/re-upgrade |
| **C (Registry)** | Unit, Integration | Phase 2 Tests 1 (5-state), 2 (collision), 14 (publication vs. authorization), 15 (global `org=NULL` + `server_slug`) | All built-ins seeded & non-shadowable |
| **D (Policy Engine)** | Unit, Integration | Phase 2 Tests 5 (pure 4-outcome), 6 (precedence), 7 (fail-closed), 16 (`FinancialResolver`), 18 (`allow_store_relaxation`), 19 (zero I/O purity) | 100% pure unit pass with mocked DB/LLM raising |
| **E (Approvals & Exec)** | Integration, Worker | Phase 2 Tests 8 (LLM cannot override), 10 (in-flight pinning), 17 (approval binding/invalidation) + `test_copilot_*` + `test_autonomous_worker_*` | Zero regression in existing Copilot/Worker tests |
| **F (MCP Integration)** | Integration, Security | Phase 2 Tests 2 (collision-free `mcp.<server_slug>.<tool>`), 3 (`allowed_roles` + `requires_h_approval` in `MCPActionPolicyInput`), 4 (schema drift auto-disable), 8 & 17 (runtime policy re-evaluation before MCP writes) + `test_mcp_*` SSRF/Vault suite | Zero silent collisions; `allowed_roles`, `requires_h_approval`, drift lock, and pre-write policy re-evaluation pass |
| **G (Legacy Migration)** | Parity, Integration | Phase 2 Test 12 + Shadow-mode parity tests for `MON-01,05,07,09,10` & `AUT-11,12,13,22,30` (`AUT-13` before `AUT-12`) | 100% parity before `0016` drops legacy CHECKs |
| **H (Frontend UI)** | Frontend (Vitest) | Component & RBAC tests for `CapabilitiesPage`, `PoliciesPage`, `McpGovernancePage`, `Sidebar` | Admin/Manager UI matches backend RBAC |
| **I (Final Validation)** | Full Suite + E2E Demo | `ruff check`, `mypy --strict`, full `pytest` (unit + integration + non-superuser RLS), `vitest`, E2E demo flow | Zero failures, zero skipped security assertions |

