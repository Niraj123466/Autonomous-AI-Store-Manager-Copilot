---

description: "Actionable, dependency-ordered task list for Feature 005 — Proactive Monitoring"
---

# Tasks: Proactive Monitoring

**Input**: Design documents from `/specs/005-proactive-monitoring/`  
**Prerequisites**: `plan.md`, `spec.md`, `research.md`, `data-model.md`, `contracts/monitoring-api.md`, `quickstart.md`

**Tests**: Included per Constitution Principle X and `quickstart.md` (`pytest` unit, integration, concurrency/idempotency, out-of-order replay, timezone/DST, scheduled auth, copilot integration, and tenant isolation tests).

**Organization**: Tasks are grouped by Setup, Foundational prerequisites, and User Stories (`US1`–`US5` from `spec.md`) so each increment can be implemented and tested independently.

## Format: `[ID] [P?] [Story] Description`

- **[P]**: Can run in parallel (different files, no dependencies on incomplete tasks)
- **[Story]**: User story label (`[US1]`–`[US5]`) for user story phases only
- Exact file paths are relative to the repository root (`backend/...` or `docs/...`)

---

## Phase 1: Setup (Shared Configuration & Exceptions)

**Purpose**: Add Feature 005 environment configuration for scheduled-trigger authentication and monitoring domain exceptions.

- [X] T001 Add `monitoring_schedule_token`, `monitoring_schedule_previous_token`, `monitoring_schedule_allowed_org_ids`, and `monitoring_schedule_allowed_store_ids` settings in `backend/src/app/core/config.py` and document them in `backend/.env.example`
- [X] T002 [P] Add monitoring exception classes (`MonitoringError`, `MonitoringNotFoundError`, `MonitoringForbiddenError`, `MonitoringValidationError`, `MonitoringConflictError`) and register FastAPI handlers in `backend/src/app/adapters/exceptions.py` and `backend/src/app/main.py`

---

## Phase 2: Foundational (Blocking Prerequisites)

**Purpose**: Additive database schema, ORM models, per-store serialized repository, Pydantic v2 contracts, and validated `PolicyRecord` resolver required before user story implementation.

**⚠️ CRITICAL**: No user story work can begin until this phase is complete.

- [X] T003 Create `MonitoringState`, `MonitoringRun`, and `MonitoringFinding` ORM models in `backend/src/app/models/monitoring.py` citing `data-model.md#monitoring_states` (`organization_id`, `store_id` UNIQUE, `status` CHECK `('active', 'paused')`, `reason`, `paused_by_user_id`, `paused_at`, `resumed_by_user_id`, `resumed_at`, `updated_at`), `data-model.md#monitoring_runs` (`organization_id`, `store_id`, `trigger_type` CHECK `('manual', 'event_replay', 'scheduled')`, `idempotency_key`, `triggered_by_user_id`, `evaluated_at_sim_time`, `status` CHECK `('running', 'completed', 'partial_failure', 'blocked', 'failed', 'skipped_paused')`, `activity_results_json`, `findings_created`, `findings_updated`, `findings_resolved`, `error_summary`, `started_at`, `completed_at`, and `uq_monitoring_runs_store_idempotency`), and `data-model.md#monitoring_findings` (`organization_id`, `store_id`, `activity_id` CHECK `('MON-01', 'MON-05', 'MON-07', 'MON-09')`, `dedup_key`, `target_entity_type`, `target_entity_id`, `severity` CHECK `('critical', 'high', 'medium', 'low')`, `status` CHECK `('open', 'acknowledged', 'resolved', 'dismissed')`, `title`, `business_impact`, `evidence_json`, `recommended_actions_json`, `first_detected_run_id`, `last_observed_run_id`, `first_detected_at`, `last_observed_at`, `acknowledged_by_user_id`, `acknowledged_at`, `acknowledgement_note`, `resolved_run_id`, `resolved_at`, `resolution_evidence_json`, `dismissed_by_user_id`, `dismissed_at`, `dismissal_note`, and partial unique index `uq_monitoring_findings_active_dedup`), with composite tenant FKs to `stores`
- [X] T004 Export `MonitoringState`, `MonitoringRun`, and `MonitoringFinding` in `backend/src/app/models/__init__.py`, create additive Alembic migration `backend/alembic/versions/0005_proactive_monitoring.py`, and verify `alembic upgrade head` and clean downgrade (depends on T003)
- [X] T005 [P] Implement `MonitoringRepository` in `backend/src/app/repositories/monitoring_repository.py` using `flush()` only (never calling `db.commit()` so `MonitoringService` retains the per-store lock across the full run transaction), supporting: `ensure_and_lock_state(store_id)` (`INSERT ... ON CONFLICT DO NOTHING` + `SELECT ... FOR UPDATE`), `get_run_by_idempotency_key`, `create_run`, `finalize_run`, `list_runs`, `get_active_finding_by_dedup_key`, `upsert_active_finding` (enforcing monotonic `(evaluated_at_sim_time, run_started_at) > (last_observed_at, last_observed_run.started_at)` while rejecting `is_out_of_order_replay` and preserving immutable `first_detected_at`), `auto_resolve_cleared_findings` (allowing later same-sim-time successful evaluations to resolve cleared conditions while blocking older/out-of-order replays), and scoped finding queries/lifecycle updates (depends on T003)
- [X] T006 [P] Create Pydantic v2 request/response and policy schemas (`MonitoringRunTriggerRequest`, `ScheduledRunRequest`, `MonitoringRunOut`, `MonitoringStateOut`, `MonitoringStateChangeRequest`, `MonitoringFindingOut`, `FindingActionRequest`, `PrioritizedIssueOut`, `PrioritizedIssuesResponse`, `MonitoringPolicyOut`, `SalesShortfallPolicy`, `StockLevelsPolicy`, `SupplyRiskPolicy`, `ShiftCoveragePolicy`, `PrioritizationPolicy`) matching `contracts/monitoring-api.md` and `data-model.md#3` in `backend/src/app/schemas/monitoring.py`
- [X] T007 [P] Implement `MonitoringPolicyService` in `backend/src/app/services/monitoring_policy_service.py` enforcing precedence (`Store-level PolicyRecord` > `Organization-level PolicyRecord` > `Documented Default`), all numeric bounds and cross-field validation rules for all five policy groups (`monitoring.sales_shortfall`, `monitoring.stock_levels`, `monitoring.supply_risk`, `monitoring.shift_coverage`, `monitoring.prioritization`) from `data-model.md#3`, and explicit `InvalidMonitoringPolicyError` on corrupted persisted policies (depends on T006)

**Checkpoint**: Foundation ready — user story implementation can now begin.

---

## Phase 3: User Story 1 - Proactive Detection of Sales, Stock, Supply, and Staffing Issues (Priority: P1) 🎯 MVP

**Goal**: Deterministically evaluate `MON-01` (using `Store.timezone`, `full_day` and `prorated_intraday` modes, DST-safe UTC elapsed math), `MON-05`, `MON-07`, and `MON-09` against Feature 002 adapters and configurable policies, persist evidence-backed findings without mutating operational systems, and expose on-demand run and finding read endpoints.

**Independent Test**: Seed a store with a sales shortfall, low/out-of-stock SKUs, an overdue/at-risk PO, and an understaffed upcoming shift; trigger `POST /api/v1/stores/{store_id}/monitoring/runs`; verify exact findings, severities, evidence payloads, and zero mutations in POS/WMS/ERP/HR/TaskDesk tables.

### Tests for User Story 1

- [X] T008 [P] [US1] Write unit tests for `MON-01` (`full_day`, `prorated_intraday`, `Store.timezone` midnight/open/close/DST boundaries, missing `SalesTarget` → `blocked`), `MON-05` (out-of-stock vs. below-reorder vs. negative/mismatched counts), `MON-07` (overdue PO + incoming supply risk lookahead), and `MON-09` (shift coverage gaps) in `backend/tests/unit/test_monitoring_evaluators.py`

### Implementation for User Story 1

- [X] T009 [P] [US1] Implement pure deterministic evaluators `evaluate_mon_01`, `evaluate_mon_05`, `evaluate_mon_07`, and `evaluate_mon_09` in `backend/src/app/services/monitoring_evaluators.py` consuming Feature 002 `POSAdapter`, `WMSAdapter`, `ERPAdapter`, `HRAdapter`, `SimulatedClock`, and `Store.timezone` (`zoneinfo.ZoneInfo`), returning structured `ActivityEvaluationResult` with deterministic `dedup_key`s and zero operational writes (depends on T007)
- [X] T010 [US1] Implement `MonitoringService.run_evaluation` and read methods (`list_runs`, `list_findings`, `get_finding`) in `backend/src/app/services/monitoring_service.py` owning the single transaction boundary (fetching any optional remote MCP enrichment *before* acquiring `MonitoringRepository.ensure_and_lock_state`, then holding the `FOR UPDATE` lock across idempotency check, run creation, local adapter evaluation, finding persistence/resolution, run finalization, and `AuditLog` insertion with clean rollback on unhandled failure), rejecting excluded activities (`02, 03, 04, 06, 08`), and isolating per-activity policy/adapter failures without blocking healthy activities (depends on T005, T007, T009)
- [X] T011 [US1] Implement FastAPI router `backend/src/app/api/v1/monitoring.py` for `POST /api/v1/stores/{store_id}/monitoring/runs`, `GET /api/v1/stores/{store_id}/monitoring/runs`, `GET /api/v1/stores/{store_id}/monitoring/findings`, and `GET /api/v1/stores/{store_id}/monitoring/findings/{finding_id}` enforcing `AuthenticatedContext` + store/org RBAC, and register `monitoring_router` in `backend/src/app/api/router.py` (depends on T010)

**Checkpoint**: User Story 1 is functional and independently testable as the MVP.

---

## Phase 4: User Story 2 - Prioritized Ranking of Unresolved Issues and Overdue Tasks (Priority: P1)

**Goal**: Implement `MON-10` deterministic urgency and business impact ranking over unresolved `MonitoringFinding`s (`open`, `acknowledged`), overdue `OperationalTask`s (`open`, `in_progress` with `due_at < sim_now`), and unresolved/overdue `ServiceTicket`s (`open`, `in_progress`, `escalated` where overdue, escalated, or `high`/`critical`), driven by configurable `monitoring.prioritization` policy weights.

**Independent Test**: Seed mixed findings and overdue tasks/tickets, call `GET /api/v1/stores/{store_id}/monitoring/priorities`, verify deterministic ordering, score breakdowns, tie-breaking, and dynamic re-ranking when policy weights change.

### Tests for User Story 2

- [X] T012 [P] [US2] Write unit tests for `MON-10` deterministic urgency/impact scoring, eligible task/ticket status & priority filtering, deterministic tie-breaking, and dynamic `PolicyRecord` weight updates in `backend/tests/unit/test_monitoring_prioritization.py`

### Implementation for User Story 2

- [X] T013 [US2] Implement `rank_unresolved_issues` (`MON-10`) in `backend/src/app/services/monitoring_prioritization.py` combining active `MonitoringFinding`s, overdue `OperationalTask`s, and eligible `ServiceTicket`s via `TaskServiceDeskAdapter` using `monitoring.prioritization` policy weights (depends on T007, T010)
- [X] T014 [US2] Add `GET /api/v1/stores/{store_id}/monitoring/priorities`, `GET /api/v1/stores/{store_id}/monitoring/policies`, and `PUT /api/v1/stores/{store_id}/monitoring/policies/{policy_key}` (`Administrator` only) to `backend/src/app/api/v1/monitoring.py` (depends on T011, T013)

**Checkpoint**: User Stories 1 and 2 are both functional and independently testable.

---

## Phase 5: User Story 3 - Deduplication, Lifecycle Management, Scheduled Triggers & Pause/Resume Control (Priority: P2)

**Goal**: Complete finding lifecycle endpoints (`acknowledge`, `dismiss`, `resolve`), auto-resolution on cleared conditions (with monotonic `last_observed_at` guard against older replays and no auto-resolution on failed/blocked runs), per-store `MonitoringState` pause/resume controls, `SimulatedEvent` replay hook, and the authenticated `POST /api/v1/monitoring/scheduled-runs` endpoint.

**Independent Test**: Run repeated/concurrent/out-of-order evaluations, verify zero duplicate findings and monotonic evidence preservation, test `open`/`acknowledged` → `resolved` auto-transition on clearance, toggle pause/resume, and invoke `POST /api/v1/monitoring/scheduled-runs` with `X-Monitoring-Schedule-Token` and `idempotency_key`.

### Tests for User Story 3

- [X] T015 [P] [US3] Write integration tests covering: repeated runs deduplication, older out-of-order `SimulatedEvent` replay after a newer evaluation (no backward `last_observed_at`, no evidence overwrite, no stale auto-resolve), later successful evaluation at equal `evaluated_at_sim_time` resolving a cleared condition, duplicate replay event not overwriting newer evidence, concurrent runs serialization + same `idempotency_key` deduplication, auto-resolution preserving acknowledgement history, pause/resume skipping background/scheduled runs, and `X-Monitoring-Schedule-Token` dual-key rotation + Admin JWT auth in `backend/tests/integration/test_monitoring_lifecycle.py`

### Implementation for User Story 3

- [X] T016 [US3] Extend `MonitoringService` in `backend/src/app/services/monitoring_service.py` with `acknowledge_finding`, `dismiss_finding`, `resolve_finding`, `get_state`, `pause_monitoring`, `resume_monitoring`, and `trigger_scheduled_run` (enforcing org/store ownership and `skipped_paused` behavior) (depends on T010)
- [X] T017 [US3] Hook `event_replay_service.py` (`backend/src/app/services/event_replay_service.py`) to trigger `MonitoringService.run_evaluation(trigger_type='event_replay')` after replayed events, respecting `MonitoringState.status == 'paused'` and event `scheduled_at` timestamps (depends on T016)
- [X] T018 [US3] Add finding lifecycle endpoints (`acknowledge`, `dismiss`, `resolve`), `GET .../state`, `POST .../pause`, `POST .../resume`, and `POST /api/v1/monitoring/scheduled-runs` (with constant-time `X-Monitoring-Schedule-Token` / `previous_token` + `Administrator` JWT distinction and org/store allowlist checks) in `backend/src/app/api/v1/monitoring.py` (depends on T011, T016)

**Checkpoint**: User Stories 1, 2, and 3 are independently testable.

---

## Phase 6: User Story 4 - Discussing Monitoring Findings via Conversational Copilot (Priority: P2)

**Goal**: Expose read-only monitoring tools to Feature 004's `CopilotToolCatalog` so authorized managers can ask about active findings, `MON-10` priorities, and monitoring status in chat with `<untrusted_data>` wrapping (`SEC-02`) and zero unconfirmed mutations.

**Independent Test**: Seed findings for Store A, ask Feature 004 Copilot about top store priorities as Store A's Manager, verify accurate read-only response, verify `<untrusted_data>` wrapping prevents prompt injection from finding fields, and verify Store B's Manager cannot access Store A's findings via chat.

### Implementation for User Story 4

- [X] T019 [US4] Register read-only tools `monitoring_list_findings`, `monitoring_get_prioritized_issues`, and `monitoring_get_status_summary` in `CopilotToolCatalog._simulated_read_tools()` and implement their scoped execution in `backend/src/app/services/copilot_tool_catalog.py` with `wrap_untrusted_data(..., source="monitoring_finding")` (`SEC-02`) (depends on T013, T016)

---

## Phase 7: User Story 5 - Multi-Tenant Isolation, Missing Data Handling, and Auditability (Priority: P1)

**Goal**: Verify strict cross-org/cross-store isolation (`403`/`404` + `authz.denied` audit), invalid policy isolation (blocking only the affected activity without auto-resolving findings), missing/stale source data handling, and copilot security boundaries across end-to-end integration tests.

**Independent Test**: Attempt cross-store access as Store A Manager against Store B, inject corrupted `PolicyRecord` and prompt-injection payloads in finding fields, and verify denials, `blocked` run isolation, and `AuditLog` entries.

### Tests for User Story 5

- [X] T020 [P] [US5] Write integration tests for cross-store/cross-org isolation (`403`/`404` + `authz.denied`), Manager rejection on `/api/v1/monitoring/scheduled-runs`, scheduled-token redaction (verifying current and previous `MONITORING_SCHEDULE_TOKEN` values never appear in `AuditLog`, application logs via `caplog`, or API responses), invalid `PolicyRecord` isolating only the affected activity without clearing existing findings, missing `SalesTarget`/adapter failure handling, copilot finding discussion + prompt-injection defense (`SEC-02`), and `AuditLog` completeness in `backend/tests/integration/test_monitoring_copilot_and_security.py` (depends on T014, T018, T019)

---

## Phase 8: Polish & Cross-Cutting Concerns

**Purpose**: Update traceability documentation, run static analysis and full test suite, and execute `quickstart.md` validation.

- [X] T021 [P] Update `docs/requirements/REQUIREMENTS_TRACEABILITY.md` mapping `MON-01`–`MON-05` (original `MON-01`, `MON-05`, `MON-07`, `MON-09`, `MON-10`) to `005-proactive-monitoring` implementation and test evidence
- [X] T022 Run `ruff check`, `mypy --strict`, and `pytest` across unit and integration suites in `backend/` and verify all scenarios in `specs/005-proactive-monitoring/quickstart.md` pass without skipped or relaxed assertions (depends on T008, T012, T015, T020, T021)

---

## Dependencies & Execution Order

### Phase Dependencies

- **Phase 1 (Setup)**: No dependencies — start immediately.
- **Phase 2 (Foundational)**: Depends on Phase 1 — **BLOCKS** all user stories (`US1`–`US5`).
- **Phase 3 (`US1` - P1)**: Depends on Phase 2 (`T005`, `T007`).
- **Phase 4 (`US2` - P1)**: Depends on Phase 2 (`T007`) and `US1` (`T010`, `T011`).
- **Phase 5 (`US3` - P2)**: Depends on `US1` (`T010`, `T011`).
- **Phase 6 (`US4` - P2)**: Depends on `US2` (`T013`) and `US3` (`T016`).
- **Phase 7 (`US5` - P1)**: Verification suite depends on `US2` (`T014`), `US3` (`T018`), and `US4` (`T019`).
- **Phase 8 (Polish)**: Depends on all prior phases.

### Parallel Opportunities

- **Phase 1**: `T001` and `T002` can run in parallel.
- **Phase 2**: `T005`, `T006`, and `T007` can run in parallel after `T003` (with `T004` running alongside `T005`–`T007` once `T003` is done).
- **Phase 3 (`US1`)**: `T008` (unit tests) and `T009` (evaluators) can run in parallel.
- **Phase 4 & Phase 5**: `T012` (`US2` unit tests) and `T015` (`US3` integration tests) can be authored in parallel with implementation tasks.

### Implementation Strategy (MVP First)

1. Complete **Phase 1** + **Phase 2** → Database schema, locking repository, schemas, and policy validator ready.
2. Complete **Phase 3 (`US1`)** → **MVP**: Deterministic `MON-01`, `MON-05`, `MON-07`, `MON-09` detection + on-demand API.
3. Complete **Phase 4 (`US2`)** → `MON-10` deterministic prioritization + policy management APIs.
4. Complete **Phase 5 (`US3`)** → Deduplication/out-of-order replay safety, auto-resolution, pause/resume, and scheduled trigger.
5. Complete **Phase 6 (`US4`)** + **Phase 7 (`US5`)** + **Phase 8** → Copilot integration, security/isolation verification, and full test/lint pass.

