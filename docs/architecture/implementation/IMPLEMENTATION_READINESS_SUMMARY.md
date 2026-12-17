# Implementation Readiness Summary

> **Phase**: Phase 2.2 — Implementation Readiness Review & Execution Blueprint
> **Original Pre-Implementation Verdict**: **READY FOR IMPLEMENTATION (Starting at Milestone A)**
> **Phase 1 Execution Status (2026-12-20)**: **COMPLETE (Milestones A.1–A.6 + Migration 0014)**

> [!NOTE]
> **Historical Context & Phase 1 Completion Note**: Sections 1–4 below preserve the original pre-Phase-1 baseline audit at commit `33810f3` (`0008_runtime_grants`). Since that baseline, **Phase 1 (Milestones A.1–A.6)** has been implemented and verified:
> - **Completed Milestones**: `A.1` (roles & non-superuser test fixtures), `A.2` (`0009`–`0010` `security_ctx` bootstrap & remediation), `A.3` (context-aware app/worker/CLI), `A.4` (`0011` `FORCE ROW LEVEL SECURITY` & policies), `A.5` (`0012` `analytics_readonly` pool & single-use tickets), and `A.6` (`0013` `activity_definitions` / `activity_versions` & 10 seeded legacy activities).
> - **Additional Migration (`0014`)**: `0014_worker_claim_stage` (`backend/alembic/versions/0014_worker_claim_stage.py`) was added to preserve `lifecycle_stage` in `security_ctx.worker_claim_next_job`.
> - **Verified Results**:
>   - `93` backend unit tests passed (`pytest tests/unit`).
>   - `98` backend integration tests passed (`pytest tests/integration`).
>   - `ruff` passed across source, tests, and migrations `0009`–`0014`.
>   - `mypy` passed across `136` source files.
>   - `git diff --check` passed.
> - **Database Revisions**:
>   - PostgreSQL `16.15` test database is at migration `0014_worker_claim_stage`.
>   - Demo database remains untouched at migration `0008_runtime_grants`.
> - **Phase 2 (Milestones B–I)**: Remains pending; Phase 2 table migrations will follow `0014_worker_claim_stage`.

---

## 1. Verified Repository Baseline (Historical Pre-Phase-1 Snapshot)
- **Git**: `main...origin/main` at `33810f3` (`phase 2`), clean working tree.
- **Alembic**: Head is `0008_runtime_grants` (**41 ORM tables**). Zero Phase 1 (`0009`+) or Phase 2 (`0014`+) tables/migrations exist yet.
- **Gaps Found**: `allowed_roles` in `mcp_tools.action_policy_json` is unenforced; `MCPActionPolicyInput` omits `requires_h_approval`; `mcp.{tool.name}` can collide across servers; `conftest.py` lacks non-superuser `app_runtime`/`analytics_readonly` fixtures; `db/session.py` has only one engine.

## 2. Milestone Sequence & Relative Complexity

| Milestone | Scope | Complexity | Dependencies |
|---|---|---|---|
| **A.1–A.6** | Phase 1 foundation staged (`A.1` roles/fixtures -> `A.2` `security_ctx` -> `A.3` context-aware app/worker -> `A.4` `0012` `FORCE RLS` -> `A.5` `analytics_readonly` pool/tickets -> `A.6` `0013` seeds) | **High** | `0008_runtime_grants` |
| **B** | Phase 2 DB foundation (`0014`, 5 tables, composite FKs, immutable triggers, RLS) | **Medium** | Milestone A (A.6 complete) |
| **C** | Universal Capability Contract & Registry (`0015` global built-in seeds, 5-state lifecycle, health/circuit breaker) | **Medium** | Milestone B (parallel with D only after shared schemas freeze) |
| **D** | Deterministic Policy Engine (`PolicyEvaluationRequest`, `FinancialResolver`, precedence, `allow_store_relaxation`) | **High** | Milestone B (parallel with C only after shared schemas freeze) |
| **E** | Approval & Execution Integration (`ActionProposal`, `HApproval` binding/invalidation, runtime policy re-eval, Worker `security_ctx`) | **High** | Milestones C & D (parallel with F using frozen contracts) |
| **F** | MCP Integration (`server_slug`, `allowed_roles`, `requires_h_approval`, schema drift auto-disable, pre-write policy re-eval) | **Medium** | Milestones C & D (parallel with E using frozen contracts) |
| **G** | Legacy `MON`/`AUT` Strangler Migration (`legacy -> shadow -> parity -> generic -> 0016`) | **High** | Milestones E & F (`0016` supersedes Phase 1 `0014` proposal) |
| **H** | Frontend Governance UI (`/capabilities`, `/policies`, health & approval UI) | **Medium** | Milestones E & F (parallel with G) |
| **I** | Final Security & Regression Validation (Full 20+3 acceptance suite) | **Medium** | Milestones G & H |

## 3. Major Implementation Risks & Blocking Dependencies
1. **RLS Deployment Ordering (`0012`)**: Enabling `FORCE ROW LEVEL SECURITY` before `deps.py` and `AutonomousWorkerService` call `security_ctx.set_context(...)` will cause all runtime queries to fail closed (0 rows). Mitigated by Milestone A's 6-step deployment sequence.
2. **Non-Superuser Testing Gap**: Testing RLS only as `postgres` produces false positives; Milestone A must add `runtime_db_session` and `analytics_db_session` first.
3. **Deferred `0016` Constraint Drop**: Dropping `ck_monitoring_findings_activity_id` and `ck_auto_exec_jobs_activity` must remain deferred until Milestone G shadow-mode parity passes.

## 4. Recommended First Implementation Task
**Begin Milestone A, Task A.1**: Provision `analytics_readonly` and `analytics_database_url` in `core/config.py` / `db/session.py`, add non-superuser `runtime_db_session` and `analytics_db_session` fixtures to `backend/tests/conftest.py`, and implement Phase 1 migrations `0009`–`0013` with `security_ctx` auth bootstrap and `FORCE ROW LEVEL SECURITY`.

