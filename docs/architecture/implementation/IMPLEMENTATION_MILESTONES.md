# Implementation Milestones and Dependencies

> **Phase**: Phase 2.2 — Implementation Readiness Review (Zero Code Implemented)

---

## 1. Milestone Dependency Graph

```mermaid
flowchart TD
    MA["Milestone A: Foundation & Phase 1 Prerequisites\n(0009–0013, security_ctx, analytics_readonly)"] --> MB["Milestone B: Capability & Policy DB Schema\n(0014, ORM models, composite FKs, RLS)"]
    MB --> MC["Milestone C: Universal Capability Contract & Registry\n(0015 seeds, 5-state lifecycle, health/circuit breaker)"]
    MB --> MD["Milestone D: Deterministic Policy Engine\n(PolicyEvaluationRequest, FinancialResolver, precedence)"]
    MC & MD --> ME["Milestone E: Approval & Execution Integration\n(ActionProposal, HApproval binding, Worker context)"]
    MC & MD --> MF["Milestone F: MCP Integration\n(server_slug, drift auto-lock, allowed_roles, H-flag)"]
    ME & MF --> MG["Milestone G: Legacy MON/AUT Migration\n(Shadow -> Parity -> Cutover -> 0016 CHECK drop)"]
    ME & MF --> MH["Milestone H: Frontend Governance UI\n(/capabilities, /policies, health & approval UI)"]
    MG & MH --> MI["Milestone I: Final Security & Regression Validation\n(Full 20+3 acceptance suite, non-superuser RLS)"]
```

**Parallelism & Shared-Contract Freeze Rule**:
Parallel implementation is permitted **only after shared interfaces and contracts are frozen**:
- **C and D** may run in parallel **only after** `schemas/capability.py` (`UniversalCapabilityContract`) and `schemas/policy.py` (`PolicyEvaluationRequest`, `PolicyDecision`) are frozen and agreed.
- **E and F** must consume the exact same frozen capability and policy contracts (covering Copilot, H-Approval, Worker, and MCP integration).
- **G and H** may run in parallel **only after** backend APIs (`/api/v1/capabilities`, `/api/v1/policies`, `/api/v1/mcp`) are stable; `0016` constraint relaxation in **G** must wait for 100% shadow-mode parity.

---

## 2. Milestone Specifications (A through I)

### Milestone A — Foundation and Schema Prerequisites (Staged A.1–A.6)
**Hard Rule**: Do **not** enable `FORCE ROW LEVEL SECURITY` (A.4) until all protected FastAPI and `AutonomousWorkerService` paths establish trusted transaction context and pass A.3 compatibility verification.

| Task | Scope & Exact Files | Migration Deps | Tests & Acceptance Criteria | Rollback Behavior |
|---|---|---|---|---|
| **A.1** | **DB Roles, Config & Test Fixtures**: Provision `analytics_readonly` (`LOGIN`, `NOBYPASSRLS`, zero `app_runtime` membership), add `analytics_database_url` (`core/config.py`), and add `runtime_db_session` (`app_runtime`) + `analytics_db_session` (`analytics_readonly`) in `tests/conftest.py`. | `0008` -> `0009`, `0010`, `0011` | `0009`–`0011` upgrade/downgrade; `analytics_readonly` `SET ROLE app_runtime` fails. | `alembic downgrade 0008_runtime_grants` (revokes grants, drops empty schemas & `0009` tables). |
| **A.2** | **Auth Bootstrap & Security Context Functions**: Deploy `security_ctx.active_contexts`, `security_ctx.analytics_tickets`, `authenticate_session/login/refresh`, `set_context`, and `cleanup_stale_contexts` (without activating `FORCE RLS` yet). | `0011` (functions deployed before `0012` RLS activation) | Direct `authenticate_*` returns min identity; `set_context` rejects mismatched org/store/worker and is tx-immutable. | Drop `security_ctx` functions & tables; zero impact on baseline queries. |
| **A.3** | **Context-Aware FastAPI & Worker**: Update `core/deps.py`, `services/auth_service.py`, and `services/autonomous_worker_service.py` to call `authenticate_*` and `set_context(...)` per request/job. | Requires A.2 functions | Existing `test_auth_*`, `test_monitoring_*`, `test_autonomous_*`, `test_copilot_*` pass 100% with context setter active. | Toggle context-setter flag off or revert app code; baseline DB untouched. |
| **A.4** | **RLS Policies & `FORCE ROW LEVEL SECURITY` Activation**: Apply `0012` `FORCE ROW LEVEL SECURITY` and `CREATE POLICY` rules across `users`, `stores`, and all tenant/Phase 1 tables. | `0011` -> `0012` (**blocked until A.3 passes**) | Phase 1 Tests 2, 3, 11, 12, 16–24 pass under `runtime_db_session` (`app_runtime`). | Disable analytics -> compatible app state -> `alembic downgrade 0011`. |
| **A.5** | **Dedicated `analytics_readonly` Pool & 30s Tickets**: Add dedicated `analytics_readonly` SQLAlchemy engine (`db/session.py`), `analytics.v_*` views (`WITH (security_invoker = true)`), and `issue_analytics_ticket` / `claim_analytics_ticket` (SHA-256 hash-only, single-use, 30s TTL). | `0012` | Phase 1 Criteria #1 & #2 + Tests 4, 5, 6, 25 (`analytics_db_session`). | Disable dynamic analytics flag; drop views/ticket grants on `0012` downgrade. |
| **A.6** | **Legacy Activity Seeds & Phase 1 Regression**: Apply `0013_seed_legacy_activity_definitions` for the 10 verified `MON`/`AUT` activities and run full Phase 1 regression. | `0012` -> `0013` | Phase 1 Criterion #3 (rollback preserves seeded/referenced records) + Test 1, 13, 14, 26. | `alembic downgrade 0012` deletes only unreferenced `system_seed` rows. |

### Milestone B — Capability & Policy Database Foundation
- **Scope**: Implement `0014_capability_registry_and_policy_schema` (5 Phase 2 tables, `mcp_servers.server_slug`, approval/step FKs, composite FKs, immutable triggers, `FORCE RLS`) and ORM models.
- **Prerequisites**: Milestone A.
- **Exact Files**: `alembic/versions/0014_*.py`, `models/capability.py`, `models/policy.py`, `models/mcp_server.py`, `models/action_proposal.py`, `models/h_approval_request.py`, `models/__init__.py`.
- **DB Impact**: +5 tables (53 public/security tables total), zero existing rows modified.
- **Tests & Acceptance**: Tests 9, 11, 13, 20 (composite FKs, immutability triggers, non-superuser RLS).
- **Rollback**: `alembic downgrade 0013_seed_legacy_activity_definitions`.
- **Definition of Done**: Upgrade/downgrade/re-upgrade passes cleanly under `app_runtime` and `postgres`.

### Milestone C — Universal Capability Contract & Registry
- **Scope**: Pydantic contracts, `CapabilityRepository`, `CapabilityRegistryService` (5-state lifecycle, global `org=NULL` built-in seeds in `0015`, collision detection, health/circuit breaker), and `/api/v1/capabilities` read/admin APIs.
- **Prerequisites**: Milestone B.
- **Exact Files**: `alembic/versions/0015_*.py`, `schemas/capability.py`, `repositories/capability_repository.py`, `services/capability_registry_service.py`, `api/v1/capabilities.py`.
- **DB Impact**: Idempotent `0015` seed of global built-ins (`organization_id IS NULL`).
- **Tests & Acceptance**: Tests 1, 2, 14, 15.
- **Rollback**: `alembic downgrade 0014` (deletes unreferenced `system_seed` capabilities).
- **Definition of Done**: Built-ins + 15+ previously hidden adapter methods registered; 5-state transitions enforced.

### Milestone D — Deterministic Policy Engine
- **Scope**: `PolicyEvaluationRequest`, `PolicyDecision`, `FinancialResolver`, `PolicyContextBuilder`, `PolicyRepository`, pure `PolicyEngine.evaluate()` (zero I/O), `allow_store_relaxation` bounds, and `/api/v1/policies` APIs.
- **Prerequisites**: Milestone B.
- **Exact Files**: `schemas/policy.py`, `repositories/policy_repository.py`, `services/financial_resolver.py`, `services/policy_context_builder.py`, `services/policy_engine.py`, `api/v1/policies.py`.
- **DB Impact**: None beyond Milestone B.
- **Tests & Acceptance**: Tests 5, 6, 7, 16, 18, 19.
- **Rollback**: Revert API router mount / service wiring; DB untouched.
- **Definition of Done**: Pure unit suite passes with mocked DB/LLM raising on access; `FinancialResolver` verified.

### Milestone E — Approval & Execution Integration
- **Scope**: Integrate `PolicyEngine` + `CapabilityRegistryService` into `CopilotGraph`, `CopilotService`, `CopilotToolExecutor`, `HApprovalService` (cryptographic binding + invalidation when bound execution data changes + runtime policy re-evaluation before writes), and `AutonomousWorkerService` (`system_worker` `security_ctx`).
- **Prerequisites**: Milestones C & D (with frozen capability and policy contracts).
- **Exact Files**: `services/copilot_graph.py`, `copilot_service.py`, `copilot_tool_catalog.py`, `copilot_tool_executor.py`, `h_approval_service.py`, `autonomous_worker_service.py`.
- **DB Impact**: Populates `policy_evaluation_logs` and binding columns on `h_approval_requests` / `action_proposals`.
- **Tests & Acceptance**: Tests 8, 10, 17 (approval invalidation on bound data drift & runtime policy re-evaluation) + existing `test_copilot_*` regression suite.
- **Rollback**: Feature-flag toggle back to legacy executor; `policy_evaluation_logs` preserved.
- **Definition of Done**: Approval binding invalidates on any argument/version/policy mutation; worker sets `security_ctx`.

### Milestone F — MCP Integration
- **Scope**: Own and resolve all MCP security gaps: (1) enforce `allowed_roles` in `CapabilityRegistryService` and `PolicyEngine`; (2) add and enforce `requires_h_approval` in `MCPActionPolicyInput` (`schemas/mcp.py`); (3) migrate `mcp.{tool.name}` to collision-free `mcp.<server_slug>.<tool_name>`; (4) enforce runtime policy re-evaluation before MCP writes; (5) auto-disable affected capabilities on `schema_hash` drift; and (6) wire per-server circuit-breaker overrides.
- **Prerequisites**: Milestones C & D (using the exact same frozen capability and policy contracts as Milestone E).
- **Exact Files**: `schemas/mcp.py`, `services/mcp_server_service.py`, `mcp_tool_service.py`, `mcp_tool_repository.py`, `capability_registry_service.py`, `policy_engine.py`.
- **DB Impact**: Populates `capability_definitions` / `capability_versions` / `capability_health` for MCP tools.
- **Tests & Acceptance**: Tests 2, 3 (`allowed_roles` + `requires_h_approval`), 4 (schema drift auto-disable), 8, 15 (`server_slug`), 17 + `test_mcp_*` SSRF/Vault suite.
- **Rollback**: Disable MCP capability routing flag; `mcp_servers` / `mcp_tools` remain intact.
- **Definition of Done**: Zero silent tool collisions; `allowed_roles`, `requires_h_approval`, schema drift lock, and pre-write policy re-evaluation verified end-to-end.

### Milestone G — Legacy MON/AUT Migration
- **Scope**: Strangler migration (`legacy -> shadow -> parity -> generic -> 0016_relax_legacy_check_constraints`) for all 5 `MON-*` and 5 `AUT-*` activities, preserving `AUT-13`-before-`AUT-12`.
- **Prerequisites**: Milestones E & F.
- **Exact Files**: `services/monitoring_service.py`, `autonomous_execution_service.py`, `alembic/versions/0016_relax_legacy_check_constraints.py`.
- **DB Impact**: Deferred `0016` drops `ck_monitoring_findings_activity_id` and `ck_auto_exec_jobs_activity` only after 100% parity.
- **Tests & Acceptance**: Test 12 + full shadow-mode parity suite.
- **Rollback**: Flip `policy_records` flag `engine.legacy_migration.<CODE>` back to `"legacy"`.
- **Definition of Done**: 100% behavioral parity across all 10 activities; zero regression in `test_monitoring_*` and `test_autonomous_*`.

### Milestone H — Frontend Governance UI
- **Scope**: Add `CapabilitiesPage.tsx`, `PoliciesPage.tsx`, capability detail/schema drawer, health/circuit-breaker badges, and fix `McpGovernancePage.tsx` approval form (`allowed_roles`, `requires_h_approval`).
- **Prerequisites**: Milestones E & F (stable backend APIs).
- **Exact Files**: `frontend/src/App.tsx`, `Sidebar.tsx`, `api/capabilities.ts`, `api/policies.ts`, `pages/CapabilitiesPage.tsx`, `pages/PoliciesPage.tsx`, `pages/McpGovernancePage.tsx`.
- **DB Impact**: None.
- **Tests & Acceptance**: Vitest + Testing Library component/RBAC tests.
- **Rollback**: Remove routes/nav items in frontend build.
- **Definition of Done**: Admin/Manager RBAC views match backend permissions; zero hardcoded approval payloads.

### Milestone I — Final Security & Regression Validation
- **Scope**: Execute complete unit, integration, non-superuser RLS, adversarial security, legacy parity, frontend, and end-to-end demo tests.
- **Prerequisites**: Milestones G & H.
- **Tests & Acceptance**: All 20 Phase 2 acceptance suites + 3 Phase 1 mandatory criteria + full existing test suite.
- **Definition of Done**: Zero failures, zero skipped security assertions, `ruff` + `mypy --strict` + `pytest` + `vitest` green.

