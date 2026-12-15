# Feature Specification: Simulated Supermarket Operational Systems

**Feature Branch**: `002-simulated-systems`

**Created**: 2026-12-16

**Status**: Draft

**Traceability Mapping**: `PLAT-04`, `PLAT-05`, `INT-01` (modular simulated-system boundaries), `SEC-03`, `SEC-04`, `SEC-05` (per `docs/requirements/REQUIREMENTS_TRACEABILITY.md`)

**Input**: User description: "Feature 002 — Simulated Systems (`002-simulated-systems`): Implement persistent simulated supermarket operational systems (POS, ERP, WMS, HR, Task & Service Desk), a Simulated Clock, and Timestamped Event Replay with tenant/store isolation, Admin/Manager authorization, atomic state transitions, and auditability."

## Clarifications

### Session 2026-12-16

- Q: Should the simulated business clock be maintained per store, or as a single global clock shared across all stores? → A: Per-store simulated clock (each store has its own independent simulated time).
- Q: When an authorized user triggers chronological event replay, how should event timestamps interact with the store's simulated clock? → A: Auto-advance the store's simulated clock to each processed event's timestamp (up to an optional target timestamp).
- Q: During event replay, how should the system handle an unprocessed event whose timestamp is earlier than the store's current simulated clock? → A: Process the event without moving the simulated clock backward, and mark it as processed with an out-of-order audit/status note.
- Q: Who should be authorized to advance a store's simulated clock and trigger timestamped event replay? → A: Strictly Administrator-only for advancing/resetting the simulated clock and triggering event replay; Managers have read-only visibility for their store.

## Scope Boundaries

### Included in This Feature

- Five logically separated simulated operational systems backed by persistent store-scoped data and exposed behind modular system boundaries (`INT-01`, `PLAT-04`):
  1. **POS (Point of Sale)**: Sales transactions, sales line items, returns, daily sales totals, product sales quantities, sales targets and target comparisons, and sales data queries.
  2. **ERP (Enterprise Resource Planning)**: Product and SKU business information, supplier information, purchase requisitions, purchase orders, inbound delivery tracking, reorder levels, and inventory-related business metadata.
  3. **WMS (Warehouse Management System)**: Warehouse and shelf/backroom stock levels, stock availability, stock movements, warehouse-to-warehouse transfers, replenishment operations, and authorized inventory adjustments.
  4. **HR (Human Resources)**: Employee roster details, employee shifts, shift schedules, staff availability, and shift coverage against staffing requirements.
  5. **Task & Service Desk**: Operational tasks (assignments, statuses, due dates, priorities, escalation metadata), customer complaints, and service tickets (priorities, ownership/queues, status).
- **Simulated Clock (`PLAT-05`)**: Persistent simulated business date/time independent of wall-clock system time, supporting inspection, controlled advancement, and deterministic time-based testing.
- **Timestamped Event Replay (`PLAT-05`)**: Persistent timestamped business events replayed in chronological order with deterministic execution, duplicate-execution safety (idempotency), event processing status tracking, and auditability.
- **Demo Operational Seed Extensions (`PLAT-04`)**: Deterministic, idempotent seed data extending Feature 001's baseline (1 store, 2 warehouses, 20 SKUs, 7 employees, 14 days of sales) with realistic initial operational records across POS, ERP, WMS, HR, Task & Service Desk, simulated clock state, and replayable events.
- **Authorization, Isolation, Integrity, and Auditability (`SEC-03`, `SEC-04`, `SEC-05`)**: Store-level tenant isolation, Administrator and Manager role enforcement, atomic state-changing operations, input/state validation, and audit trail recording for relevant state changes.

### Excluded from This Feature

- Real integrations with external POS, ERP, WMS, HR, or ticketing providers.
- Proactive monitoring workflows (`MON-01`–`MON-05`) and autonomous execution workflows (`AUT-11`, `AUT-12`, `AUT-13`, `AUT-22`, `AUT-30`) — deferred to `005-proactive-monitoring` and `006-autonomous-execution`, which will consume these simulated systems.
- Excluded assignment activities (monitoring `02–04, 06, 08` and execution `14–21, 23–29`), which remain out of current mandatory scope.
- Conversational copilot, LangGraph orchestration, MCP server registration, RAG document ingestion, memory management, push-to-talk voice, and frontend supervisor dashboard UI (deferred to their respective feature specifications).
- Recreating, resetting, or altering Feature 001 authentication, session management, user provisioning, or core reference entities unnecessarily.

## User Scenarios & Testing *(mandatory)*

### User Story 1 - POS Sales, Targets, and Transaction Queries (Priority: P1)

An authorized Manager or downstream operational workflow queries Point of Sale (POS) data for their assigned store—including individual sales transactions with line items, returns, daily sales totals, product sales quantities, and sales performance against daily targets—and records new simulated POS transactions or returns.

**Why this priority**: Accurate sales, returns, and target-comparison data are foundational for store visibility and future daily sales monitoring (`MON-01`).

**Independent Test**: Can be fully tested by querying seeded daily sales totals, line-item transactions, and target comparisons for the demo store, recording a new multi-line sale and a return, and verifying updated totals and target variance without mutating unrelated stores.

**Acceptance Scenarios**:

1. **Given** an authenticated Manager assigned to a store with 14 days of seeded sales and configured daily sales targets, **When** they query daily sales totals and target comparisons for a date range, **Then** the system returns deterministic totals, target values, and variance/shortfall calculations for their store only.
2. **Given** an authenticated Manager or authorized simulation workflow, **When** a new POS sales transaction with one or more line items is recorded, **Then** the transaction and its line items are persisted atomically, product sales quantities and daily totals reflect the new sale, and the transaction timestamp comes from the simulated clock when not explicitly supplied.
3. **Given** a POS query for a specific SKU or category over a date range, **When** the Manager requests product sales quantities, **Then** the system returns accurate aggregated quantities and sales values derived from persisted line items and sales records.

---

### User Story 2 - ERP Purchasing & WMS Inventory Operations (Priority: P1)

An authorized Manager or operational workflow inspects SKU business details, suppliers, reorder levels, purchase requisitions, and purchase orders in the simulated ERP, while querying warehouse/backroom/shelf stock availability and executing validated stock movements, replenishment operations, inter-warehouse transfers, and authorized inventory adjustments in the simulated WMS.

**Why this priority**: Inventory accuracy across the store's two warehouses and backroom/shelf locations, together with supplier/purchasing state, is required for stock monitoring (`MON-02`, `MON-03`) and replenishment/purchasing/transfer execution (`AUT-11`, `AUT-12`, `AUT-13`).

**Independent Test**: Can be fully tested by querying stock across the two seeded warehouses, performing a backroom-to-shelf replenishment and an inter-warehouse transfer, creating and receiving a purchase requisition/order, and verifying stock balances, movement history, and rejection of negative-stock operations.

**Acceptance Scenarios**:

1. **Given** a store with 2 warehouses and 20 SKUs having seeded stock balances and reorder levels, **When** an authorized user queries warehouse inventory and stock availability, **Then** the system returns current on-hand, backroom, shelf, and available quantities per warehouse/location.
2. **Given** sufficient backroom stock for a SKU, **When** a replenishment operation moves stock from backroom to shelf (or a transfer moves stock from a surplus warehouse to a destination warehouse), **Then** source and destination balances update atomically within a single transaction and a corresponding stock movement record is persisted.
3. **Given** an attempt to move, transfer, or adjust stock that would result in negative inventory or reference a non-existent/cross-store SKU or warehouse, **When** the operation is submitted, **Then** the system rejects the operation with a validation error and leaves all inventory balances unchanged.
4. **Given** an authorized user creating a purchase requisition or purchase order for a valid supplier and store SKU, **When** the requisition is submitted or converted/updated through valid lifecycle states (such as pending, approved, ordered, received, or cancelled), **Then** the state transition is validated, persisted, and audited.

---

### User Story 3 - HR Rostering, Shifts, and Coverage Visibility (Priority: P1)

An authorized Manager or operational workflow queries employee information, shift schedules, individual shift assignments, staff availability, and upcoming shift coverage against required staffing levels, and creates or updates shift schedules for their assigned store.

**Why this priority**: Shift schedules and coverage data are required to evaluate staffing gaps (`MON-04`) and assign eligible on-shift staff to operational tasks (`AUT-11`).

**Independent Test**: Can be fully tested by querying the 7 seeded employees, their upcoming shift schedules and availability windows, creating/updating a shift assignment, and verifying coverage calculations identify understaffed shifts deterministically.

**Acceptance Scenarios**:

1. **Given** a store with 7 seeded employees, shift schedules, and configured coverage requirements, **When** an authorized user queries upcoming shifts and coverage for a time window, **Then** the system returns scheduled staff, available staff, required headcount/roles, and any coverage shortfall.
2. **Given** an employee belonging to the Manager's store, **When** a new shift or availability update is recorded without overlapping-shift conflicts, **Then** the shift is persisted and reflected in subsequent staff availability and coverage queries.
3. **Given** an attempt to assign a shift to an inactive employee, an employee from another store, or an invalid time range (end before start), **When** the operation is submitted, **Then** the system rejects it with a clear validation error.

---

### User Story 4 - Task & Service Desk Operations (Priority: P1)

An authorized Manager or operational workflow creates, assigns, updates, and queries operational tasks (with due dates, priorities, statuses, and escalation levels), customer complaints, and service tickets within their assigned store.

**Why this priority**: Task and ticket management underpins issue ranking (`MON-05`), customer complaint handling (`AUT-22`), and overdue task escalation (`AUT-30`).

**Independent Test**: Can be fully tested by creating an operational task with an assignee and due date, recording a customer complaint and linked service ticket, transitioning task/ticket statuses and escalation state, and verifying queries filter accurately by status, priority, and due date.

**Acceptance Scenarios**:

1. **Given** an authenticated Manager, **When** they create an operational task assigned to an active employee in their store with a due date and priority, **Then** the task is persisted with initial status and is retrievable via task queries.
2. **Given** a customer complaint event or submission, **When** a customer complaint and service ticket are recorded, **Then** both records persist with priority, category, status, and escalation metadata scoped to the store.
3. **Given** an existing task or service ticket, **When** an authorized user updates its status, assignee, priority, or escalation level using a valid state transition, **Then** the update is persisted and an audit record is created; invalid status transitions are rejected.

---

### User Story 5 - Simulated Clock Control (Priority: P1)

An Administrator (or authorized simulation workflow) inspects and advances the simulated business clock so time-dependent operations, sales dates, shift windows, delivery due dates, and task SLAs evaluate deterministically against simulated business time rather than the host system clock.

**Why this priority**: Deterministic time control (`PLAT-05`) is essential for reproducible testing and demonstrating a full simulated store day without waiting for real time to pass.

**Independent Test**: Can be fully tested by reading the current simulated time, advancing it by a fixed duration or to a specific future timestamp, creating a POS transaction or task, and verifying its timestamps reflect the simulated clock rather than wall-clock time.

**Acceptance Scenarios**:

1. **Given** an initialized simulated clock, **When** an authorized user queries the current simulated time, **Then** the system returns the persisted simulated timestamp and timezone consistently across requests and application restarts.
2. **Given** an authenticated Administrator, **When** they advance the simulated clock by a positive duration or to a future target timestamp, **Then** the simulated clock updates persistently, an audit event is recorded, and subsequent simulated business operations use the new simulated time.
3. **Given** an attempt to move the simulated clock backward in time (unless explicitly authorized for a controlled test reset) or a non-Administrator attempting to mutate the global/store clock, **When** the request is submitted, **Then** the system rejects it with an appropriate validation or authorization error.

---

### User Story 6 - Timestamped Event Replay and Idempotent Processing (Priority: P1)

An Administrator (or authorized simulation workflow) defines or loads timestamped business events—such as POS sales bursts, inbound delivery arrivals or delays, stock changes, shift call-outs, or customer complaints—and replays them in chronological order to drive deterministic operational scenarios safely without duplicate side effects.

**Why this priority**: Chronological, idempotent event replay (`PLAT-05`) enables realistic, repeatable end-to-end operational scenarios and protects against duplicate mutations under retries or out-of-order delivery.

**Independent Test**: Can be fully tested by registering a sequence of timestamped events across multiple simulated systems, executing replay up to a target simulated time, re-running the same replay or delivering a duplicate event key, and verifying chronological execution, preserved status/audit records, and zero duplicate side effects.

**Acceptance Scenarios**:

1. **Given** a set of pending timestamped events with varying timestamps, **When** an authorized user triggers event replay (either all pending events or up to a target simulated timestamp), **Then** events are processed in strict chronological order, the simulated clock advances as required (or respects the target bound), and each event's status transitions to processed with outcome details.
2. **Given** an event that has already been processed (identified by its stable event identity/idempotency key), **When** the same event is submitted or replayed again (including out-of-order delivery), **Then** the system detects the duplicate, skips re-applying side effects, preserves the original processed state, and records the duplicate-skip outcome safely.
3. **Given** an event whose payload is invalid or whose processing fails mid-execution, **When** replay processes that event, **Then** that event's state change is rolled back atomically, the event is marked failed with error details, and an audit entry is recorded without corrupting prior or subsequent valid events.

---

### User Story 7 - Store Isolation, Role Authorization, and Auditability (Priority: P1)

Every simulated operational system enforces server-side organization/store isolation and Admin/Manager authorization, validates all state-changing requests, executes multi-step changes atomically, and records audit entries for significant operational and simulation mutations.

**Why this priority**: Preserves Feature 001's security and multi-manager isolation guarantees (`SEC-03`, `SEC-04`, `SEC-05`) across all newly introduced operational domains.

**Independent Test**: Can be fully tested by creating two stores (Store A and Store B) with separate Managers, attempting cross-store reads and writes across POS, ERP, WMS, HR, Task/Service Desk, Clock, and Event Replay, and verifying all cross-store attempts are denied and audited.

**Acceptance Scenarios**:

1. **Given** Manager A assigned to Store A and Manager B assigned to Store B, **When** Manager A attempts to read or mutate POS, ERP, WMS, HR, or Task/Service Desk records belonging to Store B, **Then** the system denies access and logs an authorization-denial audit event.
2. **Given** a Manager attempting to perform an Administrator-only simulation control action (such as advancing/resetting a store's simulated clock or triggering event replay), **When** the request is evaluated, **Then** the system rejects the request as unauthorized and logs the denial, while still allowing the Manager read-only visibility into their own store's simulated time and event statuses.
3. **Given** valid state-changing operations (such as stock movements, purchase order state changes, task/ticket updates, clock advances, or event replays), **When** they succeed or fail validation, **Then** meaningful state changes and denials are recorded in the append-only audit log.

---

### Edge Cases

- **Insufficient stock on movement/transfer/adjustment**: Attempting to move, transfer, or decrement more stock than available in the source warehouse/location MUST fail atomically without partial deduction.
- **Cross-store entity references**: Attempting to link a Store A warehouse with a Store B SKU, or assign a Store A employee to a Store B task or shift, MUST be rejected.
- **Duplicate event replay and out-of-order arrival**: Replaying an already-processed event MUST NOT duplicate sales, stock movements, tasks, or complaints; duplicate events are safely skipped. Unprocessed events arriving with a `scheduled_at` earlier than the store's current simulated clock MUST be processed without moving the simulated clock backward and recorded with an out-of-order flag in event status/audit metadata.
- **Partial failure during event replay**: If a batch replay encounters an invalid event after processing earlier valid events, earlier committed events remain valid while the failing event rolls back cleanly and records its failure reason.
- **Concurrent or repeated seeding**: Running demo seed initialization multiple times MUST remain idempotent and never duplicate stores, warehouses, SKUs, employees, sales history, initial inventory, shifts, tasks, clock state, or seed events.
- **Clock boundary conditions**: Advancing the simulated clock by zero or negative duration (outside explicit test reset) MUST be rejected; operations without explicit timestamps MUST default to the current simulated clock, never wall-clock time.
- **Unauthorized or unauthenticated access**: All simulated system operations MUST reject unauthenticated callers before accessing store data.

## Requirements *(mandatory)*

### Functional Requirements

- **FR-001 (Modular System Boundaries)**: The system MUST organize POS, ERP, WMS, HR, and Task & Service Desk behind separate, modular service/adapter interfaces with explicit structured input/output contracts so simulated adapters can be replaced by real external integrations in the future without redesigning consuming workflows (`INT-01`).
- **FR-002 (Single Source of Truth & No Feature 001 Duplication)**: All five simulated systems MUST persist their state in the existing relational database and reuse Feature 001's `Organization`, `Store`, `Warehouse`, `SKU`, `Employee`, `SalesRecord`, `PolicyRecord`, and `AuditLog` entities without duplicating them.
- **FR-003 (POS Capabilities)**: The simulated POS MUST support recording and querying sales transactions, sales line items, returns, daily sales totals, product sales quantities, and daily sales targets with deterministic target-versus-actual comparisons scoped by store and date range.
- **FR-004 (ERP Capabilities)**: The simulated ERP MUST support managing and querying SKU business attributes (including reorder levels), supplier records, purchase requisitions, purchase orders, and expected/actual inbound delivery tracking with validated lifecycle state transitions.
- **FR-005 (WMS Capabilities)**: The simulated WMS MUST support querying warehouse, backroom, and shelf stock availability, recording stock movements, executing backroom-to-shelf replenishments, executing inter-warehouse transfers, and performing authorized inventory adjustments—all enforcing non-negative stock constraints and atomic balance updates.
- **FR-006 (HR Capabilities)**: The simulated HR MUST support querying employee profiles, managing and querying employee shifts and shift schedules, tracking staff availability, and computing upcoming shift coverage against configured staffing requirements.
- **FR-007 (Task & Service Desk Capabilities)**: The simulated Task & Service Desk MUST support creating, assigning, updating, and querying operational tasks (with due dates, priorities, statuses, and escalation metadata), customer complaints, and service tickets with validated status transitions and priority/SLA fields.
- **FR-008 (Simulated Clock)**: The system MUST maintain a persistent per-store simulated clock representing each store's current business date and time independently, allow authorized inspection and controlled forward advancement, and ensure all simulated operational workflows and default business timestamps use that store's simulated clock rather than wall-clock system time (`PLAT-05`).
- **FR-009 (Timestamped Event Replay)**: The system MUST persist timestamped business events with a stable unique event identity (idempotency key), event type, scheduled timestamp, payload, and processing status; replay pending events in chronological order while automatically advancing the store's simulated clock to each processed event's timestamp (bounded by an optional target timestamp); prevent duplicate side effects when events are replayed or delivered repeatedly; and preserve processing status and error/audit metadata (`PLAT-05`).
- **FR-010 (Deterministic Demo Operational Seed)**: The system MUST extend deterministic, environment-restricted demo seeding (`PLAT-04`) to populate realistic initial state across all five simulated systems (while preserving Feature 001's exact baseline counts of 1 store, 2 warehouses, 20 SKUs, 7 employees, and 14 days of sales), an initialized simulated clock, and a set of replayable timestamped events, remaining strictly idempotent across repeated runs.
- **FR-011 (Transactional Atomicity & Validation)**: All state-changing operations across the simulated systems, clock updates, and event replays MUST validate inputs and business invariants before committing and MUST execute within atomic database transactions so failures leave no partial state.
- **FR-012 (Tenant/Store Isolation & RBAC)**: Every read and write operation across all simulated systems MUST derive caller identity, role (`Administrator` or `Manager`), and store scope from verified server-side authentication context, blocking cross-store access and restricting simulated clock advancement/reset and event replay execution strictly to `Administrator`s (while allowing `Manager`s read-only visibility of their own assigned store's simulated time and event statuses) (`SEC-03`, `SEC-04`).
- **FR-013 (Auditability)**: The system MUST record append-only audit log entries for significant simulated-system state changes, simulation clock advances, event replay executions/failures, and authorization denials without exposing secrets (`SEC-05`).

### Key Entities *(include if feature involves data)*

- **POS Transaction & Line Item / Sales Target**: Represents a point-of-sale checkout or return event (`transaction_ref`, `occurred_at`, `transaction_type`, `total_amount`) with itemized SKU quantities/prices, plus configurable daily sales targets per store/date for target comparison.
- **Supplier**: External vendor supplying SKUs to a store (`supplier_code`, `name`, `contact_info`, `lead_time_days`, `is_active`).
- **Purchase Requisition & Purchase Order**: ERP purchasing documents tracking requested and ordered SKU quantities, supplier, status lifecycle, expected delivery timestamp, and actual receipt timestamp.
- **Inventory Balance & Stock Movement**: WMS stock quantities per store, warehouse, and SKU (distinguishing on-hand, backroom, shelf, and reserved/available quantities) paired with an immutable ledger of stock movements (replenishment, transfer, receipt, adjustment, sale).
- **Employee Shift & Shift Coverage Requirement**: HR shift schedules assigning store employees to time windows and roles, employee availability windows, and required staffing counts per shift window/role.
- **Operational Task**: Store task with title, description, assigned employee, priority, status, due timestamp, and escalation level/metadata.
- **Customer Complaint & Service Ticket**: Customer-reported issue and its tracked service ticket with priority, category, status, assignee/queue, and resolution metadata.
- **Simulated Clock**: Persistent per-store simulation clock record holding `store_id`, `current_sim_time`, timezone, and last-advanced metadata.
- **Simulated Event**: Timestamped business event (`event_key`, `store_id`, `event_type`, `scheduled_at`, `payload`, `status`, `processed_at`, `error_message`) supporting chronological replay and idempotent processing.

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**: 100% of simulated operational systems (POS, ERP, WMS, HR, Task & Service Desk) are accessible through distinct, documented modular interfaces with zero direct coupling to transport/route handlers.
- **SC-002**: Repeated demo seed validation confirms exact baseline quantities remain intact (1 store, 2 warehouses, 20 SKUs, 7 employees, 14 days of sales) alongside deterministic initial records for inventory, suppliers/orders, shifts, tasks/tickets, simulated clock, and replay events.
- **SC-003**: Deterministic event replay tests confirm that replaying the same chronological event sequence twice from the same starting state produces identical final operational balances, counts, and statuses, with 0 duplicate side effects on repeated event delivery.
- **SC-004**: Simulated clock tests confirm 100% of time-dependent operations (new POS transactions, task due-date checks, shift windows, event replay bounds) evaluate against the simulated clock rather than host wall-clock time.
- **SC-005**: Transactional integrity tests confirm 0 partial mutations occur when invalid operations (such as negative stock transfers, cross-store assignments, or invalid state transitions) are submitted.
- **SC-006**: Cross-store and RBAC isolation tests confirm 0 instances of a Manager reading or modifying another store's simulated operational data or invoking Administrator-only simulation controls.

## Assumptions

- **Existing Feature 001 Foundation**: Feature 001's `Organization`, `Store`, `Warehouse`, `SKU`, `Employee`, `SalesRecord`, `PolicyRecord`, `User`, and `AuditLog` models, authentication, and RBAC dependencies remain authoritative and are extended rather than replaced.
- **No External Systems**: All operational systems are simulated locally against the platform's persistent relational database (`ADR-011`, `ADR-014`); no real third-party POS, ERP, WMS, HR, or ticketing APIs are called.
- **Clock Scope**: Each store maintains its own independent simulated clock (`store_id`-scoped), allowing multi-store isolation and independent time-based testing without cross-store interference.
- **Out-of-Order Event Policy**: Events are replayed in chronological order by `scheduled_at`. If an event arrives with an already-processed `event_key`, it is idempotently skipped. If an unprocessed event has a `scheduled_at` earlier than the store's current simulated clock, it is processed without moving the simulated clock backward and flagged as out-of-order in its processing metadata and audit log.
- **Future Monitoring & Execution Consumers**: Features `005-proactive-monitoring` and `006-autonomous-execution` will consume these simulated systems' interfaces; therefore, all fields required by `MON-01`–`MON-05` and `AUT-11`/`12`/`13`/`22`/`30` (such as sales targets, reorder levels, delivery due dates, shift coverage, task due dates/SLAs, backroom vs. shelf stock, and multi-warehouse balances) are included in the simulated domain models.
