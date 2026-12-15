---

description: "Dependency-ordered task list for Feature 002: Simulated Supermarket Operational Systems"
---

# Tasks: Simulated Supermarket Operational Systems

**Input**: Design documents from `/specs/002-simulated-systems/`  
**Prerequisites**: `plan.md`, `spec.md`, `research.md`, `data-model.md`, `contracts/api-contracts.md`, `quickstart.md`

**Tests**: Included per Constitution Principle X and `quickstart.md` (unit tests for deterministic rules + integration tests per user story and security boundary).

**Organization**: Tasks are grouped by user story (`US1`–`US7`) to enable independent implementation and testing.

## Format: `[ID] [P?] [Story] Description`

- **[P]**: Can run in parallel (different files, no dependencies on incomplete tasks)
- **[Story]**: User story label (`US1`–`US7`) for user story phases only

---

## Phase 1: Setup (Shared Structure)

**Purpose**: Create package scaffolding for adapters, simulated schemas, and simulated API routers.

- [X] T001 Create package `__init__.py` files for `backend/src/app/adapters/__init__.py`, `backend/src/app/adapters/simulated/__init__.py`, `backend/src/app/schemas/simulated/__init__.py`, and `backend/src/app/api/v1/simulated/__init__.py`
- [X] T002 [P] Define domain exception hierarchy (validation, not-found, invariant-violation, state-transition errors) in `backend/src/app/adapters/exceptions.py`

---

## Phase 2: Foundational (Blocking Prerequisites)

**Purpose**: Database schema, ORM models, adapter protocol interfaces, store-scope authorization dependency, and core simulated clock lookup used across all simulated systems.

**⚠️ CRITICAL**: No user story implementation can begin until this phase is complete.

- [X] T003 [P] Create POS ORM models (`POSTransaction`, `POSTransactionItem`, `SalesTarget`) citing `data-model.md` constraints for `POSTransaction.transaction_ref`, `POSTransaction.transaction_type`, `POSTransaction.occurred_at`, `POSTransaction.total_amount`, `POSTransactionItem.quantity`, `POSTransactionItem.unit_price`, `POSTransactionItem.line_total`, `SalesTarget.target_date`, `SalesTarget.target_amount` in `backend/src/app/models/pos.py`
- [X] T004 [P] Create ERP ORM models (`Supplier`, `PurchaseRequisition`, `PurchaseOrder`) citing `data-model.md` constraints for `Supplier.supplier_code`, `Supplier.lead_time_days`, `PurchaseRequisition.requisition_ref`, `PurchaseRequisition.requested_quantity`, `PurchaseRequisition.status`, `PurchaseOrder.po_number`, `PurchaseOrder.ordered_quantity`, `PurchaseOrder.unit_cost`, `PurchaseOrder.status` in `backend/src/app/models/erp.py`
- [X] T005 [P] Create WMS ORM models (`InventoryBalance`, `StockMovement`) citing `data-model.md` constraints for `InventoryBalance.backroom_quantity`, `InventoryBalance.shelf_quantity`, `InventoryBalance.reserved_quantity`, `StockMovement.movement_type`, `StockMovement.quantity_delta` in `backend/src/app/models/wms.py`
- [X] T006 [P] Create HR ORM models (`EmployeeShift`, `EmployeeAvailability`, `ShiftCoverageRequirement`) citing `data-model.md` constraints for `EmployeeShift.start_time`, `EmployeeShift.end_time`, `EmployeeShift.status`, `EmployeeAvailability.start_time`, `EmployeeAvailability.end_time`, `ShiftCoverageRequirement.window_start`, `ShiftCoverageRequirement.window_end`, `ShiftCoverageRequirement.required_count` in `backend/src/app/models/hr.py`
- [X] T007 [P] Create Task & Service Desk ORM models (`OperationalTask`, `CustomerComplaint`, `ServiceTicket`) citing `data-model.md` constraints for `OperationalTask.task_ref`, `OperationalTask.priority`, `OperationalTask.status`, `OperationalTask.escalation_level`, `CustomerComplaint.complaint_ref`, `CustomerComplaint.severity`, `ServiceTicket.ticket_ref`, `ServiceTicket.priority`, `ServiceTicket.status` in `backend/src/app/models/task_desk.py`
- [X] T008 [P] Create Simulation ORM models (`SimulatedClock`, `SimulatedEvent`) citing `data-model.md` constraints for `SimulatedClock.store_id`, `SimulatedClock.current_sim_time`, `SimulatedClock.timezone`, `SimulatedEvent.event_key`, `SimulatedEvent.event_type`, `SimulatedEvent.scheduled_at`, `SimulatedEvent.status`, `SimulatedEvent.is_out_of_order` in `backend/src/app/models/simulation.py`
- [X] T009 Export all new Feature 002 models in `backend/src/app/models/__init__.py`
- [X] T010 Create Alembic migration `0002_simulated_systems` adding `uq_employees_store_id`, all 16 new tables with composite same-store FKs and check constraints, and `app_runtime` grants (`SELECT, INSERT, UPDATE, DELETE` on mutable tables; `SELECT, INSERT` on `stock_movements`) in `backend/alembic/versions/0002_simulated_systems.py`
- [X] T011 [P] Define modular `Protocol` adapter interfaces (`POSAdapter`, `ERPAdapter`, `WMSAdapter`, `HRAdapter`, `TaskServiceDeskAdapter`) in `backend/src/app/adapters/interfaces.py`
- [X] T012 [P] Add `require_store_scope` dependency (verifying `store_id` exists, allowing `Administrator`, restricting `Manager` to `ctx.store_id == store_id` with `authz.denied` audit logging) in `backend/src/app/core/deps.py`
- [X] T013 [P] Implement `SimulatedClockService` (per-store `get_current_time`, `advance_clock`, `reset_clock` with monotonic validation and audit logging) in `backend/src/app/services/simulated_clock_service.py`
- [X] T014 Establish shared simulated API infrastructure and register domain-exception-to-JSON-error-envelope handlers in `backend/src/app/main.py` (domain routers are registered incrementally as each story completes)

**Checkpoint**: Foundation ready — user story phases can now be implemented independently.

---

## Phase 3: User Story 1 - POS Sales, Targets, and Transaction Queries (Priority: P1) 🎯 MVP

**Goal**: Query daily sales totals, SKU sales quantities, transactions/returns, and target comparisons; record new simulated POS transactions using the store's simulated clock.

**Independent Test**: Query seeded daily sales totals and target comparisons, record a multi-line sale and return, and verify updated totals and target variance in `backend/tests/integration/test_sim_pos.py`.

- [X] T015 [P] [US1] Create POS Pydantic request/response schemas (`POSTransactionCreate`, `POSTransactionItemIn`, `POSTransactionOut`, `DailySalesSummaryOut`, `SKUSalesSummaryOut`, `SalesTargetUpsert`) in `backend/src/app/schemas/simulated/pos.py`
- [X] T016 [US1] Implement `SimulatedPOSAdapter` (aggregating Feature 001 `sales_records` + `pos_transactions`/`pos_transaction_items`, target comparison math, simulated clock timestamp default, same-store SKU validation, audit logging) in `backend/src/app/adapters/simulated/pos_adapter.py`
- [X] T017 [US1] Implement thin POS API endpoints (`GET /transactions`, `POST /transactions`, `GET /daily-summary`, `GET /sku-sales`, `PUT /targets/{target_date}`) in `backend/src/app/api/v1/simulated/pos.py` and register the POS router in `backend/src/app/api/router.py`
- [X] T018 [P] [US1] Add integration tests with isolated, deterministic per-test fixtures (independent of `T039` demo seed) for POS transactions, returns, daily summaries, target variance, and SKU sales queries in `backend/tests/integration/test_sim_pos.py`

**Checkpoint**: User Story 1 is independently functional and testable.

---

## Phase 4: User Story 2 - ERP Purchasing & WMS Inventory Operations (Priority: P1)

**Goal**: Manage ERP suppliers, purchase requisitions, and purchase orders; query WMS inventory and stock movements; execute atomic replenishments, transfers, and authorized adjustments with non-negative stock enforcement.

**Independent Test**: Query two-warehouse stock, execute backroom-to-shelf replenishment and inter-warehouse transfer, create/receive a PO, and verify negative-stock rejection in `backend/tests/integration/test_sim_erp_wms.py`.

- [X] T019 [P] [US2] Create ERP Pydantic schemas (`SupplierOut`, `PurchaseRequisitionCreate`, `PurchaseRequisitionStatusUpdate`, `PurchaseOrderCreate`, `PurchaseOrderStatusUpdate`, `PurchaseOrderOut`) in `backend/src/app/schemas/simulated/erp.py`
- [X] T020 [P] [US2] Create WMS Pydantic schemas (`InventoryBalanceOut`, `StockMovementOut`, `ReplenishmentRequest`, `TransferRequest`, `InventoryAdjustmentRequest`) in `backend/src/app/schemas/simulated/wms.py`
- [X] T021 [US2] Implement `SimulatedWMSAdapter` (stock availability queries, atomic replenishment, inter-warehouse transfer, authorized adjustments, immutable `stock_movements` ledger, non-negative stock & same-store validation, audit logging) in `backend/src/app/adapters/simulated/wms_adapter.py`
- [X] T022 [US2] Implement `SimulatedERPAdapter` (supplier queries, requisition/PO creation, state-transition validation, overdue PO detection against simulated clock, atomic PO receipt triggering WMS stock receipt, audit logging) in `backend/src/app/adapters/simulated/erp_adapter.py` (depends on T021)
- [X] T023 [US2] Implement thin ERP API endpoints (`/suppliers`, `/requisitions`, `/purchase-orders`) in `backend/src/app/api/v1/simulated/erp.py` and register the ERP router in `backend/src/app/api/router.py`
- [X] T024 [US2] Implement thin WMS API endpoints (`/inventory`, `/movements`, `/replenishments`, `/transfers`, `/adjustments`) in `backend/src/app/api/v1/simulated/wms.py` and register the WMS router in `backend/src/app/api/router.py` (after `T023` to avoid concurrent edits to `router.py`)
- [X] T025 [P] [US2] Add integration tests with isolated, deterministic per-test fixtures (independent of `T039` demo seed) for ERP requisitions/PO lifecycle, PO receipt stock updates, WMS replenishments, transfers, adjustments, and negative-stock rollback in `backend/tests/integration/test_sim_erp_wms.py`

**Checkpoint**: User Story 2 is independently functional and testable.

---

## Phase 5: User Story 3 - HR Rostering, Shifts, and Coverage Visibility (Priority: P1)

**Goal**: Query employee shifts and availability, schedule shifts with overlap/active-employee validation, and compute deterministic shift coverage shortfalls.

**Independent Test**: Query seeded shifts and coverage requirements, create a valid shift, reject invalid/cross-store/overlapping shifts, and verify coverage shortfall calculations in `backend/tests/integration/test_sim_hr_task_desk.py`.

- [X] T026 [P] [US3] Create HR Pydantic schemas (`EmployeeShiftCreate`, `EmployeeShiftStatusUpdate`, `EmployeeShiftOut`, `EmployeeAvailabilityOut`, `ShiftCoverageOut`) in `backend/src/app/schemas/simulated/hr.py`
- [X] T027 [US3] Implement `SimulatedHRAdapter` (shift queries, active same-store employee & overlap validation, shift status updates, availability queries, deterministic coverage shortfall calculation, audit logging) in `backend/src/app/adapters/simulated/hr_adapter.py`
- [X] T028 [US3] Implement thin HR API endpoints (`/shifts`, `/availability`, `/coverage`) in `backend/src/app/api/v1/simulated/hr.py` and register the HR router in `backend/src/app/api/router.py`

**Checkpoint**: User Story 3 is independently functional and testable.

---

## Phase 6: User Story 4 - Task & Service Desk Operations (Priority: P1)

**Goal**: Create, assign, update, escalate, and query operational tasks, customer complaints, and service tickets with validated status transitions.

**Independent Test**: Create an operational task and customer complaint/service ticket, update statuses and escalation levels, and verify invalid state transitions are rejected in `backend/tests/integration/test_sim_hr_task_desk.py`.

- [X] T029 [P] [US4] Create Task & Service Desk Pydantic schemas (`OperationalTaskCreate`, `OperationalTaskUpdate`, `OperationalTaskOut`, `CustomerComplaintCreate`, `CustomerComplaintOut`, `ServiceTicketCreate`, `ServiceTicketUpdate`, `ServiceTicketOut`) in `backend/src/app/schemas/simulated/task_desk.py`
- [X] T030 [US4] Implement `SimulatedTaskServiceDeskAdapter` (task CRUD/escalation, complaint recording, service ticket CRUD, state-machine validation, simulated clock timestamps, same-store employee validation, audit logging) in `backend/src/app/adapters/simulated/task_desk_adapter.py`
- [X] T031 [US4] Implement thin Task & Service Desk API endpoints (`/tasks`, `/complaints`, `/tickets`) in `backend/src/app/api/v1/simulated/task_desk.py` and register the Task & Service Desk router in `backend/src/app/api/router.py`
- [X] T032 [P] [US4] Add integration tests with isolated, deterministic per-test fixtures (independent of `T039` demo seed) for HR shifts/coverage and Task/Service Desk task, complaint, and ticket lifecycles in `backend/tests/integration/test_sim_hr_task_desk.py`

**Checkpoint**: User Stories 3 and 4 are independently functional and testable.

---

## Phase 7: User Story 5 - Simulated Clock Control (Priority: P1)

**Goal**: Expose per-store simulated clock inspection (`Admin` and store-scoped `Manager`) and controlled advancement/reset (`Admin` only).

**Independent Test**: Read clock, advance clock forward, verify backward clock advance is rejected, and confirm new POS/task operations use simulated time in `backend/tests/integration/test_sim_clock_replay.py`.

- [X] T033 [P] [US5] Create Simulation Pydantic schemas (`SimulatedClockOut`, `ClockAdvanceRequest`, `ClockResetRequest`, `SimulatedEventCreate`, `SimulatedEventOut`, `EventReplayRequest`, `EventReplayResultOut`) in `backend/src/app/schemas/simulated/simulation.py`
- [X] T034 [US5] Implement thin Clock API endpoints (`GET /clock`, `POST /clock/advance`, `POST /clock/reset`) enforcing `require_store_scope` on read and `require_admin` on mutations in `backend/src/app/api/v1/simulated/simulation.py` and register the simulation router in `backend/src/app/api/router.py`

**Checkpoint**: User Story 5 is independently functional and testable.

---

## Phase 8: User Story 6 - Timestamped Event Replay and Idempotent Processing (Priority: P1)

**Goal**: Register timestamped business events and replay them in strict chronological order with auto-advancing simulated clock, duplicate `event_key` idempotency, out-of-order handling, and per-event `SAVEPOINT` failure isolation.

**Independent Test**: Register multi-domain events, run replay up to a target time, re-run replay and submit duplicate/out-of-order/invalid events, and verify deterministic state and zero duplicate mutations in `backend/tests/integration/test_sim_clock_replay.py`.

- [X] T035 [US6] Implement `EventReplayService` (idempotent event registration on `(store_id, event_key)`, chronological query `(scheduled_at, created_at, id)`, clock auto-advance up to optional `target_time`, out-of-order flag without backward clock move, per-event `SAVEPOINT` rollback & `failed` status recording, dispatch to `POSAdapter`/`ERPAdapter`/`WMSAdapter`/`HRAdapter`/`TaskServiceDeskAdapter`, audit logging) in `backend/src/app/services/event_replay_service.py`
- [X] T036 [US6] Add Event Replay API endpoints (`GET /events`, `POST /events`, `POST /events/replay`) enforcing `require_store_scope` on read and `require_admin` on register/replay in `backend/src/app/api/v1/simulated/simulation.py`
- [X] T037 [P] [US6] Add integration tests with isolated, deterministic per-test fixtures (independent of `T039` demo seed) for simulated clock advancement, chronological replay, target-time bounding, duplicate-event idempotency, out-of-order arrival, and per-event failure isolation in `backend/tests/integration/test_sim_clock_replay.py`

**Checkpoint**: User Stories 5 and 6 are independently functional and testable.

---

## Phase 9: User Story 7 - Store Isolation, Role Authorization, and Auditability (Priority: P1)

**Goal**: Verify end-to-end multi-store isolation, Admin-vs-Manager RBAC across all simulated endpoints, and append-only audit log recording.

**Independent Test**: Provision two stores with separate Managers and verify cross-store reads/writes and Manager clock/replay mutations are denied (`403`) and audited in `backend/tests/integration/test_sim_isolation_rbac.py`.

- [X] T038 [P] [US7] Add cross-store isolation, Manager-vs-Admin RBAC, and audit log verification tests with isolated, deterministic per-test fixtures (independent of `T039` demo seed) across POS, ERP, WMS, HR, Task & Service Desk, Clock, and Event Replay in `backend/tests/integration/test_sim_isolation_rbac.py`

**Checkpoint**: All 7 user stories are independently functional and verified.

---

## Phase 10: Polish & Cross-Cutting Concerns

**Purpose**: Extend deterministic demo seeding, add unit tests for deterministic calculations, and run full quality/validation gates.

- [X] T039 Extend `seed_demo_data` idempotently to populate initial sales targets, suppliers, purchase requisitions/orders, two-warehouse inventory balances, employee shifts/availability/coverage requirements, operational tasks/complaints/tickets, store simulated clock, and sample replayable events while preserving Feature 001 exact baseline counts in `backend/src/app/services/seed_service.py`
- [X] T040 [P] Add unit tests for deterministic target variance, stock invariants, state-machine transitions, and shift coverage calculations in `backend/tests/unit/test_simulated_rules.py`
- [X] T041 Update `backend/tests/integration/test_demo_seed.py` (or verify existing assertions pass alongside Feature 002 seed extensions) without weakening Feature 001 assertions
- [X] T042 Run `uv run alembic upgrade head`, `uv run pytest`, `uv run ruff check src tests`, and `uv run mypy src` in `backend/` and validate `quickstart.md`

---

## Dependencies & Execution Order

### Phase Dependencies

- **Setup (Phase 1)**: No dependencies.
- **Foundational (Phase 2)**: Depends on Phase 1 — BLOCKS all user stories.
- **User Stories (Phases 3–9)**: All depend on Phase 2 completion.
  - `US1` (POS), `US2` (ERP/WMS), `US3` (HR), `US4` (Task/Desk), `US5` (Clock) can run in parallel after Phase 2.
  - `US6` (Event Replay) integrates with `US1`–`US5` adapters and `SimulatedClockService`.
  - `US7` (Isolation & RBAC tests) runs once endpoints for `US1`–`US6` are wired.
- **Polish (Phase 10)**: Depends on all user stories being complete.

### Parallel Opportunities

- Models `T003`–`T008` in Phase 2 can be created in parallel.
- Interfaces `T011`, `require_store_scope` `T012`, and `SimulatedClockService` `T013` can be implemented in parallel.
- Schemas across `US1`–`US5` (`T015`, `T019`, `T020`, `T026`, `T029`, `T033`) can be created in parallel.
- Integration test files (`T018`, `T025`, `T032`, `T037`, `T038`) and unit tests (`T040`) can be authored in parallel with their corresponding phases.

---

## Implementation Strategy

### MVP First (User Story 1 Only)

1. Complete Phase 1 (Setup) + Phase 2 (Foundational).
2. Complete Phase 3 (User Story 1: POS).
3. Validate `test_sim_pos.py` independently.

### Incremental Delivery

1. Phase 1 + Phase 2 → Foundation ready.
2. `US1` (POS) → `US2` (ERP/WMS) → `US3` (HR) → `US4` (Task/Desk) → `US5` (Clock) → `US6` (Event Replay) → `US7` (Isolation/RBAC) → Polish & Seed Extensions.
3. Run full `pytest`, `ruff`, `mypy`, and `quickstart.md` verification.

