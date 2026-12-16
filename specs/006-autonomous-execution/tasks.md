---

description: "Actionable, dependency-ordered task list for Feature 006 — Autonomous Execution"
---

# Tasks: Autonomous Execution

**Input**: Design documents from `/specs/006-autonomous-execution/`  
**Prerequisites**: `plan.md`, `spec.md`, `research.md`, `data-model.md`, `contracts/autonomous-execution-api.md`, `quickstart.md`

**Tests**: Included per Constitution Principle X and `quickstart.md` (`pytest` unit, integration, concurrency/lease-recovery, event-replay idempotency, notification deduplication, pause-fence, H-approval sync, policy validation, tenant isolation, migration rollback, and Feature 001–005 regression tests).

**Organization**: Tasks are grouped by Setup, Foundational prerequisites, and User Stories (`US1`–`US5` from `spec.md`) so each increment can be implemented and tested independently.

## Format: `[ID] [P?] [Story] Description`

- **[P]**: Can run in parallel (different files, no dependencies on incomplete tasks)
- **[Story]**: User story label (`[US1]`–`[US5]`) for user story phases only
- Exact file paths are relative to the repository root (`backend/...` or `docs/...`)

---

## Phase 1: Setup (Shared Configuration & Exceptions)

**Purpose**: Add Feature 006 environment configuration for scheduled-trigger authentication and worker defaults, plus autonomous execution domain exceptions.

- [X] T001 Add `execution_schedule_token`, `execution_schedule_previous_token`, `execution_schedule_allowed_org_ids`, `execution_schedule_allowed_store_ids`, and worker fallback settings (`execution_worker_lease_seconds`, `execution_worker_max_retries`, `execution_worker_backoff_base_seconds`) in `backend/src/app/core/config.py` and document them in `backend/.env.example`
- [X] T002 [P] Add autonomous execution exception classes (`AutonomousExecutionError`, `AutonomousExecutionNotFoundError`, `AutonomousExecutionForbiddenError`, `AutonomousExecutionValidationError`, `AutonomousExecutionConflictError`, `InvalidAutonomousPolicyError`) and register FastAPI handlers in `backend/src/app/adapters/exceptions.py` and `backend/src/app/main.py`

---

## Phase 2: Foundational (Blocking Prerequisites)

**Purpose**: Additive database schema (with verified composite tenant FKs and supporting unique constraints), ORM models, concurrency-safe repository with pause fence and lease recovery, Pydantic v2 contracts, validated `PolicyRecord` resolver, and `TaskServiceDeskAdapter` notification extension.

**⚠️ CRITICAL**: No user story work can begin until this phase is complete.

- [X] T003 Verify existing Feature 001–005 table constraints (`stores`, `users`, `employees`, `h_approval_requests`, `operational_tasks`, `service_tickets` in `backend/alembic/versions/0001_platform_foundation.py`–`0004_conversational_copilot.py`) and create `AutonomousExecutionState`, `AutonomousExecutionJob` (`backend/src/app/models/autonomous_execution.py`), and `SimulatedNotification` (`backend/src/app/models/task_desk.py`) citing `data-model.md#autonomous_execution_states` (`organization_id`, `store_id` UNIQUE, `status` CHECK `('active', 'paused')`, `reason`, `paused_by_user_id`, `paused_at`, `resumed_by_user_id`, `resumed_at`, `updated_at`), `data-model.md#autonomous_execution_jobs` (`organization_id`, `store_id`, `activity_code` CHECK `('AUT-11', 'AUT-12', 'AUT-13', 'AUT-22', 'AUT-30')`, `classification` CHECK `('A', 'H')`, `trigger_type`, `source_ref_type`, `source_ref_id`, `shortage_scope_key`, `idempotency_key`, `status` CHECK excluding `'skipped_paused'`, `lifecycle_stage`, `attempt_count`, `max_retries`, `next_retry_at`, `lease_owner`, `lease_expires_at`, `h_approval_request_id` composite FK to `h_approval_requests(organization_id, store_id, id)`, `linked_task_id` composite FK to `operational_tasks(store_id, id)`, `linked_ticket_id` composite FK to `service_tickets(store_id, id)`, `payload_json`, `verification_evidence_json`, `error_code`, `error_summary`, `triggered_at_sim_time`, `started_at`, `completed_at`, `uq_auto_exec_jobs_tenant_idem`, `uq_auto_exec_jobs_active_shortage_scope` including `'reconciliation_required'`, and `ix_auto_exec_jobs_claim` covering `('queued', 'evaluating', 'executing', 'verifying')`), and `data-model.md#simulated_notifications` (`organization_id`, `store_id`, `task_id` composite FK to `operational_tasks(store_id, id)`, `recipient_type` CHECK `('employee', 'manager')`, `recipient_employee_id` composite FK to `employees(store_id, id)`, `recipient_user_id` composite FK to `users(organization_id, id)`, `ck_sim_notifications_single_recipient`, `notification_type`, `escalation_level`, `idempotency_key`, `message`, `sent_at_sim_time`, `uq_sim_notifications_tenant_idem`)
- [X] T004 Export `AutonomousExecutionState`, `AutonomousExecutionJob`, and `SimulatedNotification` in `backend/src/app/models/__init__.py`, create additive Alembic migration `backend/alembic/versions/0006_autonomous_execution.py` (adding supporting unique constraints `uq_h_approval_requests_org_store_id`, `uq_operational_tasks_store_id`, `uq_service_tickets_store_id`, `uq_employees_store_id`, `uq_users_org_id` where absent, plus all 3 new tables, composite FKs, partial unique indexes including `'reconciliation_required'` in `uq_auto_exec_jobs_active_shortage_scope`, and clean `downgrade()`), and verify `alembic upgrade head` and `alembic downgrade -1` -> `upgrade head` (depends on T003)
- [X] T005 Implement `AutonomousExecutionRepository` in `backend/src/app/repositories/autonomous_execution_repository.py` using `flush()` only, supporting: `ensure_and_lock_state(organization_id, store_id)` (`INSERT ... ON CONFLICT DO NOTHING` + `SELECT ... FOR UPDATE` pause fence), `enqueue_job_idempotent` (`(organization_id, store_id, idempotency_key)`), `has_active_shortage_job(organization_id, store_id, sku_id)` (including `reconciliation_required`), `claim_next_job` (`SELECT ... FOR UPDATE SKIP LOCKED` joined/fenced with `autonomous_execution_states.status = 'active'` so paused stores are never claimed), `renew_lease`, `find_and_recover_expired_leases` (separate handling for `evaluating`, `executing` -> `reconciliation_required`, and `verifying`), `get_job_by_h_approval_id`, `get_awaiting_job_by_task_id`, and scoped list/query helpers (depends on T003)
- [X] T006 [P] Create Pydantic v2 request/response, reconciliation, notification, and policy schemas (`ExecutionScanRequest`, `ExecutionScanResponse`, `ScheduledExecutionRequest`, `AutonomousExecutionJobOut`, `AutonomousExecutionStateOut`, `ExecutionStateChangeRequest`, `JobReconcileRequest`, `SimulatedNotificationOut`, `AutonomousPolicyEntryOut`, `ReplenishmentPolicy`, `TransferPolicy`, `PurchasingPolicy`, `ComplaintsPolicy`, `OverdueTasksPolicy`, `WorkerPolicy`) matching `contracts/autonomous-execution-api.md` and `research.md#8` in `backend/src/app/schemas/autonomous_execution.py`
- [X] T007 [P] Implement `AutonomousPolicyService` in `backend/src/app/services/autonomous_policy_service.py` enforcing `Store > Organization > Documented Default` precedence, all numeric bounds and cross-field rules for the 6 `autonomous.*` policy keys, and raising `InvalidAutonomousPolicyError` without silent default fallback so invalid policy blocks only the affected activity (depends on T006)
- [X] T008 [P] Extend `TaskServiceDeskAdapter` (`backend/src/app/adapters/interfaces.py`) and `SimulatedTaskServiceDeskAdapter` (`backend/src/app/adapters/simulated/task_desk_adapter.py`) with `send_notification` and `list_notifications`, validating `recipient_type` (`employee` | `manager`), single-recipient rule, employee store membership, and Manager/Admin user org/store assignment (`User.role == 'Manager'` requires `User.store_id == store_id`), with `(organization_id, store_id, idempotency_key)` idempotency (depends on T003, T004)

**Checkpoint**: Foundation ready — user story implementation can now begin.

---

## Phase 3: User Story 1 - Automatic Shelf Replenishment with Task Completion Verification (`AUT-11`, Type A) (Priority: P1) 🎯 MVP

**Goal**: Deterministically detect low shelf stock with available backroom stock and eligible active employees, create/assign an `OperationalTask`, transition to `awaiting_task_completion` without mutating inventory, wake on `desk.task_completed` event replay, execute `WMSAdapter.replenish_shelf` idempotently, and verify `StockMovement` + `InventoryBalance`.

**Independent Test**: Seed low shelf stock + sufficient backroom stock + eligible employee; run scan/worker to verify `OperationalTask` creation and `awaiting_task_completion` with zero inventory change; replay `desk.task_completed` twice and verify exactly one `StockMovement`, updated `InventoryBalance`, and `completed` job status.

### Tests for User Story 1

- [X] T009 [P] [US1] Write unit tests for `AUT-11` deterministic replenishment quantity, eligible active employee selection, cooldown check, and `blocked` conditions in `backend/tests/unit/test_autonomous_rules.py`
- [X] T010 [P] [US1] Write integration tests for `AUT-11` two-phase lifecycle (`awaiting_task_completion` -> `desk.task_completed` replay -> `executing` -> `verifying` -> `completed`), duplicate completion-event idempotency (zero duplicate `StockMovement`), and missing-backroom/missing-employee `blocked` paths in `backend/tests/integration/test_autonomous_execution_lifecycle.py`

### Implementation for User Story 1

- [X] T011 [US1] Implement `AUT-11` deterministic rule calculator (`compute_aut_11_replenishment`) in `backend/src/app/services/autonomous_rule_engine.py` reading `ReplenishmentPolicy`, `WMSAdapter.list_inventory`, and `HRAdapter` / active `Employee` availability (depends on T007)
- [X] T012 [US1] Implement `AUT-11` two-phase orchestration in `backend/src/app/services/autonomous_execution_service.py`: Phase A (`OperationalTask` creation via `SimulatedTaskServiceDeskAdapter.create_task` -> `awaiting_task_completion` with `linked_task_id` and zero inventory mutation) and Phase B (on task completion, pre-check `StockMovement` by `reference_id=job.idempotency_key`, call `SimulatedWMSAdapter.replenish_shelf`, verify `StockMovement` + updated `InventoryBalance`, record `AuditLog`) (depends on T005, T011)
- [X] T013 [US1] Extend `backend/src/app/services/event_replay_service.py` `_dispatch_event` to handle `desk.task_completed` transactionally within the event SAVEPOINT: mark `OperationalTask.status = 'completed'` and transition any linked `AUT-11` `AutonomousExecutionJob` from `awaiting_task_completion` to `queued` (ready for worker fulfillment) without duplicating event replay logic (depends on T005, T012)

**Checkpoint**: User Story 1 (`AUT-11` MVP) is independently functional and testable.

---

## Phase 4: User Story 2 - Inter-Warehouse Transfer Precedence & Purchase Requisition Approvals (`AUT-13` & `AUT-12`, Type H) (Priority: P1)

**Goal**: Enforce `AUT-13`-before-`AUT-12` shortage precedence per `(organization_id, store_id, sku_id)`, prepare `pending` `TransferRequest` / `PurchaseRequisition` records and formal `HApprovalRequest` records via Feature 004's `HApprovalService` without fabricating `ActionProposal` rows, and synchronize approval, rejection, expiration, execution, and fallback transitions back to `AutonomousExecutionJob`.

**Independent Test**: Seed single-warehouse shortage with surplus in second warehouse to verify `AUT-13` suppresses `AUT-12` (including while `reconciliation_required`); reject `AUT-13` to verify `AUT-12` fallback; approve `AUT-12`/`AUT-13` via `HApprovalService` to verify `PurchaseOrder`/`transfer_stock` execution and `AutonomousExecutionJob` sync without any `ActionProposal` creation.

### Tests for User Story 2

- [X] T014 [P] [US2] Write unit tests for `AUT-13` surplus/shortage calculation, `AUT-12` reorder quantity calculation, and `AUT-13`-before-`AUT-12` precedence rules in `backend/tests/unit/test_autonomous_rules.py`
- [X] T015 [P] [US2] Write integration tests for `AUT-13`/`AUT-12` precedence (including active/reconciliation_required mutual exclusion), `HApprovalRequest` creation without `ActionProposal` fabrication, formal approval (`decided_by_user_id` recorded, job transitions `awaiting_h_approval` -> `queued` unleased and never creates an unleased `executing` job, `lifecycle_stage` & `idempotency_key` preserved, worker claims & sets lease before `executing`), duplicate approval callback idempotency (zero duplicate execution), rejection + `AUT-12` fallback, expiration, and chat-confirmation-only non-execution in `backend/tests/integration/test_autonomous_execution_lifecycle.py`

### Implementation for User Story 2

- [X] T016 [US2] Implement `AUT-13` and `AUT-12` deterministic calculators (`compute_aut_13_transfer`, `compute_aut_12_purchase`) and shortage-precedence evaluator in `backend/src/app/services/autonomous_rule_engine.py` (depends on T007, T011)
- [X] T017 [US2] Implement `AUT-13` and `AUT-12` preparation in `backend/src/app/services/autonomous_execution_service.py`: enforce `shortage_scope_key` mutual exclusion (blocking `AUT-12` while `AUT-13` is `queued`, `evaluating`, `awaiting_h_approval`, `executing`, `verifying`, or `reconciliation_required`), create `pending` `TransferRequest` / `PurchaseRequisition`, call `HApprovalService.create_approval_request(..., source_channel="autonomous_execution", requested_by_user_id=None)` without `ActionProposal`, and store `h_approval_request_id` (depends on T005, T016)
- [X] T018 [US2] Add `_sync_linked_execution_job_status` hook in `backend/src/app/services/h_approval_service.py` alongside `_sync_linked_proposal_status` so background-originated `HApprovalRequest` (`source_channel="autonomous_execution"`) approval transitions the linked `AutonomousExecutionJob` from `awaiting_h_approval` -> `queued` (unleased: `lease_owner=None`, `lease_expires_at=None`, preserving `lifecycle_stage` and `idempotency_key`, idempotent on duplicate approval callbacks) rather than unleased `executing`, syncs `rejected`/`expired`, and triggers `AUT-12` fallback eligibility check when `AUT-13` is rejected/expired/failed (depends on T005, T017)

**Checkpoint**: User Stories 1 and 2 (`AUT-11`, `AUT-12`, `AUT-13`) are independently functional and testable.

---

## Phase 5: User Story 3 - Customer Complaint Ticket Creation (`AUT-22`, Type A) (Priority: P2)

**Goal**: Detect unprocessed `CustomerComplaint` records (including via `desk.customer_complaint` event replay), deterministically compute ticket priority, queue, and SLA due time, create and verify a linked `ServiceTicket`, and prevent duplicates across repeated events.

**Independent Test**: Replay a `desk.customer_complaint` event twice and verify exactly one `ServiceTicket` is created with deterministic priority/SLA, `complaint_id` linkage, and `verification_evidence_json`.

### Tests for User Story 3

- [X] T019 [P] [US3] Write unit tests for `AUT-22` deterministic priority, queue, and SLA calculation in `backend/tests/unit/test_autonomous_rules.py`
- [X] T020 [P] [US3] Write integration tests for `AUT-22` complaint-to-ticket creation, `complaint_id` linkage verification, and duplicate `desk.customer_complaint` event idempotency in `backend/tests/integration/test_autonomous_execution_lifecycle.py`

### Implementation for User Story 3

- [X] T021 [US3] Implement `AUT-22` deterministic complaint prioritization (`compute_aut_22_ticket`) in `backend/src/app/services/autonomous_rule_engine.py` reading `ComplaintsPolicy` and `SimulatedClock` (depends on T007)
- [X] T022 [US3] Implement `AUT-22` execution & read-back verification in `backend/src/app/services/autonomous_execution_service.py` (pre-check existing `ServiceTicket` by `complaint_id` / `ticket_ref`, call `SimulatedTaskServiceDeskAdapter.create_ticket`, verify persistence, link `linked_ticket_id`) and wire `desk.customer_complaint` enqueueing in `backend/src/app/services/event_replay_service.py` (depends on T005, T021)

**Checkpoint**: User Story 3 (`AUT-22`) is independently functional and testable.

---

## Phase 6: User Story 4 - Overdue Task Reminders & SLA Escalation (`AUT-30`, Type A) (Priority: P2)

**Goal**: Detect overdue `OperationalTask` records against `SimulatedClock`, send cooldown-deduplicated `SimulatedNotification` reminders (`employee`) and escalations (`manager` or `employee` per policy/assignee availability), increment `OperationalTask.escalation_level` and `escalated_at` (preserving valid `status`), and record `AuditLog` entries.

**Independent Test**: Seed an overdue `OperationalTask` (and an unassigned overdue task), advance `SimulatedClock` past reminder and escalation SLAs, run repeatedly, and verify `SimulatedNotification` records, single-recipient constraint, `escalation_level` cap, and cooldown deduplication.

### Tests for User Story 4

- [X] T023 [P] [US4] Write unit tests for `AUT-30` reminder SLA, escalation SLA, cooldown window, `max_escalation_level` cap, and unassigned-task Manager escalation rules in `backend/tests/unit/test_autonomous_rules.py`
- [X] T024 [P] [US4] Write integration tests for `AUT-30` `SimulatedNotification` persistence (`employee` & `manager` recipients), `(organization_id, store_id, idempotency_key)` deduplication, `OperationalTask.escalation_level`/`escalated_at` verification, and cooldown enforcement in `backend/tests/integration/test_autonomous_execution_lifecycle.py`

### Implementation for User Story 4

- [X] T025 [US4] Implement `AUT-30` deterministic overdue-task SLA evaluator (`compute_aut_30_action`) in `backend/src/app/services/autonomous_rule_engine.py` reading `OverdueTasksPolicy`, `SimulatedClock`, and recent `SimulatedNotification` history (depends on T007, T008)
- [X] T026 [US4] Implement `AUT-30` execution & verification in `backend/src/app/services/autonomous_execution_service.py`: persist `SimulatedNotification` via `SimulatedTaskServiceDeskAdapter.send_notification`, call `update_task(..., escalate=True)` when escalation SLA is breached, verify `OperationalTask.escalation_level` and `escalated_at` (not `status == 'escalated'`), and record `AuditLog` (depends on T005, T008, T025)

**Checkpoint**: User Story 4 (`AUT-30`) is independently functional and testable.

---

## Phase 7: User Story 5 - Persistent Queue, Worker Recovery, Pause/Resume & API Surface (Priority: P1)

**Goal**: Deliver the PostgreSQL-backed `AutonomousWorkerService` (`SKIP LOCKED`, lease acquisition/renewal/expiry recovery, race-safe pause fence), scan/MonitoringFinding integration, REST API endpoints (`/api/v1/stores/{store_id}/executions/*` and `/api/v1/executions/scheduled-runs`), manual `/reconcile` with mandatory read-back verification, and `run-execution-worker` CLI command.

**Independent Test**: Run concurrent worker claims, simulate expired leases in `evaluating`, `executing`, and `verifying`, test race-safe pause/resume with `MonitoringState` independence, test `/reconcile` read-back verification, and verify cross-tenant RBAC denial.

### Tests for User Story 5

- [X] T027 [P] [US5] Write integration tests for worker `SKIP LOCKED` concurrency, approved H-type `queued` job claimability & atomic lease establishment (`lease_owner`/`lease_expires_at`), expired-lease recovery across `evaluating` (backoff retry), `executing` (`reconciliation_required`, zero blind retry — including crash after claiming an approved H-type job), and `verifying` (idempotent read-back), plus manual `/reconcile` verification in `backend/tests/integration/test_autonomous_worker_recovery_and_security.py`
- [X] T028 [P] [US5] Write integration tests for race-safe `AutonomousExecutionState` pause/resume (`skipped_paused` scan outcome, `queued`/`awaiting_*` preservation, `MonitoringState` independence), dual-token `/api/v1/executions/scheduled-runs` auth, invalid policy activity isolation, and cross-org/cross-store RBAC/DB FK isolation in `backend/tests/integration/test_autonomous_worker_recovery_and_security.py`

### Implementation for User Story 5

- [X] T029 [US5] Implement scan orchestration (`scan_and_enqueue` consuming `MonitoringFinding` `MON-05` + direct adapters with `AUT-13`-before-`AUT-12` precedence), pause/resume (`pause_execution`, `resume_execution` under `ensure_and_lock_state` fence), and manual `reconcile_job` (requiring `operator_note` and mandatory source-system read-back verification for `confirm_completed`) in `backend/src/app/services/autonomous_execution_service.py` (depends on T012, T017, T022, T026)
- [X] T030 [US5] Implement `AutonomousWorkerService` in `backend/src/app/services/autonomous_worker_service.py` (atomic `SKIP LOCKED` claiming fenced by `AutonomousExecutionState.status == 'active'`, establishing `lease_owner` + `lease_expires_at` atomically before transitioning to `executing`, executing approved H-type `queued` jobs via `CopilotToolExecutor.execute_approved_h_action` and syncing `HApprovalRequest.execution_status`, lease renewal, stage-specific expired-lease recovery for `evaluating`/`executing`/`verifying`, bounded exponential backoff retries, and pre-mutation pause re-check) and add `run-execution-worker` command in `backend/src/app/cli.py` (depends on T005, T018, T029)
- [X] T031 [US5] Implement FastAPI router `backend/src/app/api/v1/executions.py` (`/api/v1/stores/{store_id}/executions/scan`, `/jobs`, `/jobs/{job_id}`, `/jobs/{job_id}/reconcile`, `/state`, `/pause`, `/resume`, `/policies`, `/policies/{policy_key}`, `/notifications`, and `/api/v1/executions/scheduled-runs` with `X-Execution-Schedule-Token` rotation + Admin JWT check) and register `executions_router` in `backend/src/app/api/router.py` (depends on T006, T029, T030)

**Checkpoint**: All 5 user stories (`US1`–`US5`) are complete and independently testable.

---

## Phase 8: Polish, Documentation & Regression Verification

**Purpose**: Verify full regression compatibility with Features 001–005, type-checking, linting, and update project documentation.

- [X] T032 [P] Update `docs/requirements/REQUIREMENTS_TRACEABILITY.md`, `docs/learning/codebase-walkthrough.md`, and `docs/ai-usage-log.md` with Feature 006 evidence and `ADR-031` summary
- [X] T033 Run `uv run pytest` (all Feature 006 unit/integration tests + full Feature 001–005 regression suite), `uv run mypy src`, and `uv run ruff check src tests` in `backend/` and record results (depends on T004, T010, T015, T020, T024, T027, T028, T031)

---

## Dependencies & Execution Order

### Phase Dependencies
- **Setup (Phase 1: T001–T002)**: No dependencies — start immediately.
- **Foundational (Phase 2: T003–T008)**: Depends on Phase 1 — **BLOCKS** all user stories.
- **User Stories (Phases 3–7)**:
  - **US1 (`AUT-11`, T009–T013)**: Depends on Phase 2.
  - **US2 (`AUT-13`/`AUT-12`, T014–T018)**: Depends on Phase 2 (and `autonomous_rule_engine.py` structure from T011).
  - **US3 (`AUT-22`, T019–T022)**: Depends on Phase 2.
  - **US4 (`AUT-30`, T023–T026)**: Depends on Phase 2 (specifically T008 `TaskServiceDeskAdapter` extension).
  - **US5 (Worker, Pause/Resume & APIs, T027–T031)**: Depends on US1–US4 service methods (T012, T017, T022, T026).
- **Polish & Regression (Phase 8: T032–T033)**: Depends on all implementation and test tasks.

### Suggested Implementation Order
1. **Batch 1 (Setup + Foundation)**: `T001`, `T002` → `T003` → `T004` → `T005`, `T006`, `T007`, `T008` (verify migration upgrade/downgrade).
2. **Batch 2 (MVP — US1 `AUT-11`)**: `T009`, `T010` → `T011` → `T012` → `T013`.
3. **Batch 3 (US2 `AUT-13`/`AUT-12` H-Approvals)**: `T014`, `T015` → `T016` → `T017` → `T018`.
4. **Batch 4 (US3 `AUT-22` & US4 `AUT-30`)**: `T019`–`T022` and `T023`–`T026` (can proceed in parallel).
5. **Batch 5 (US5 Worker, Pause Fence & APIs)**: `T027`, `T028` → `T029` → `T030` → `T031`.
6. **Batch 6 (Docs & Full Regression)**: `T032`, `T033`.

