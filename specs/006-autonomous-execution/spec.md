# Feature Specification: Autonomous Execution

**Feature Branch**: `006-autonomous-execution`

**Created**: 2026-12-17

**Updated**: 2026-12-17

**Status**: Refined (Architectural Decisions Incorporated; Pending Plan)

**Traceability Mapping**:
- **Primary Feature 006 Activities (Original IDs / Classifications)**:
  - `AUT-11` (Original PDF 11 / **A**): Low shelf stock — assign replenishment from available backroom stock.
  - `AUT-12` (Original PDF 12 / **H**): Low total stock — prepare purchase requisition with quantity and reason.
  - `AUT-13` (Original PDF 13 / **H**): Local shortage — request transfer from a location with surplus stock.
  - `AUT-22` (Original PDF 22 / **A**): New customer complaint — create and prioritize a service ticket.
  - `AUT-30` (Original PDF 30 / **A**): Overdue task — remind owner and escalate per configured SLA.
- **Integrated / Reused Platform Requirements**: `PLAT-05` (simulated clock & event replay), `INT-01` / `INT-04` / `INT-05` (modular adapters & governed MCP tool catalog), `SEC-02` (untrusted data isolation), `SEC-03` (server-side RBAC & policy enforcement), `SEC-04` (organization/store isolation), `SEC-05` (append-only audit history), `DASH-02` (pause/resume autonomous operations).

**Input**: User description + Architectural Refinement Decisions (ADR-031 PostgreSQL-backed persistent queue + worker, AUT-11 task-assignment-then-completion-event semantics, AUT-30 `SimulatedNotification` entity, AUT-13-before-AUT-12 precedence, distinct per-store autonomous execution pause/resume state, `HApprovalRequest` linkage without `ActionProposal` fabrication, and `OperationalTask` escalation-field reconciliation).

---

## Clarifications & Incorporated Architectural Decisions

### Session 2026-12-17

1. **Background Execution (`ADR-031`)**:
   - Adopt a **PostgreSQL-backed persistent execution-job queue** (`AutonomousExecutionJob`) with a dedicated Python worker using atomic job claiming (`SELECT ... FOR UPDATE SKIP LOCKED`).
   - Use a Kubernetes CronJob or authenticated scheduled trigger endpoint to initiate periodic scans; the CronJob initiates scans/jobs and **must not** replace the persistent queue.
   - PostgreSQL remains the single source of truth; Redis is **not required** for the initial implementation.
   - Support worker lease expiration (`lease_expires_at`), recovery of abandoned `executing` jobs, bounded retries with backoff for transient failures, and explicit `reconciliation_required` for ambiguous outcomes—never blindly retrying an operation whose previous outcome is unknown.

2. **`AUT-11` Execution Semantics**:
   - Automatically calculate deterministic replenishment quantity, check available backroom stock and eligible active employees, and create/assign an `OperationalTask`.
   - Do **not** mutate shelf/backroom inventory immediately upon task assignment.
   - Transition the job to `awaiting_task_completion` and wait for a simulated task-completion event before invoking the WMS `replenish_shelf` operation, then verify `StockMovement` and updated `InventoryBalance` before marking the workflow `completed`.

3. **`AUT-30` Notification Persistence**:
   - Create a dedicated `SimulatedNotification` entity and extend `TaskServiceDeskAdapter` / `SimulatedTaskServiceDeskAdapter`.
   - Persist reminders and escalations with task, recipient, notification type, escalation level, simulated timestamp, and deterministic idempotency information.
   - Keep `AuditLog` as the immutable audit record rather than the sole operational notification record. Do not integrate real email or SMS services.

4. **Precedence, Approvals, Pause/Resume & Model Alignment**:
   - **Precedence (`AUT-13` before `AUT-12`)**: Prefer feasible internal inter-warehouse transfers (`AUT-13`) before external procurement (`AUT-12`); evaluate `AUT-12` only when no feasible surplus transfer exists or after the transfer outcome is known and a net shortage remains.
   - **Approval Boundaries**: Preserve Feature 004 chat confirmation for chat-initiated state changes, and preserve formal `HApprovalRequest` approval via `HApprovalService` for all H-type actions (including background-originated `AUT-12` and `AUT-13`) **without** fabricating `ActionProposal` records for background jobs.
   - **Job-to-Approval Linkage**: Background-originated `HApprovalRequest` records use `source_channel="autonomous_execution"` and `target_type`/`target_id` pointing to `PurchaseRequisition` or `TransferRequest`, while `AutonomousExecutionJob.h_approval_request_id` links the job back to its `HApprovalRequest` for lifecycle synchronization upon approval, rejection, expiration, or execution.
   - **Pause/Resume (`DASH-02`)**: Define a distinct per-store `AutonomousExecutionState` (`active` | `paused`) independent of Feature 005's `MonitoringState`, so managers/administrators can pause or resume autonomous execution without disabling proactive monitoring.
   - **`OperationalTask` Escalation Reconciliation**: Reconcile `AUT-30` verification against the existing `OperationalTask` model (`status IN ('open', 'in_progress', 'completed', 'cancelled')`, `escalation_level >= 0`, `escalated_at`) rather than expecting an invalid `'escalated'` status value.

---

## Goals & Non-Goals

### Goals

1. **Five Selected Autonomous Activities Only**: Implement `AUT-11` (A), `AUT-12` (H), `AUT-13` (H), `AUT-22` (A), and `AUT-30` (A) with deterministic business rules, configurable store/organization policies, and source-system verification.
2. **Strict A/H Classification Preservation**: Execute A-type activities (`AUT-11`, `AUT-22`, `AUT-30`) automatically within configured policy limits; for H-type activities (`AUT-12`, `AUT-13`), prepare validated domain records and formal `HApprovalRequest` records without committing any purchase order or stock transfer prior to explicit human approval.
3. **Reliable PostgreSQL-Backed Background Execution**: Support scheduled, event-driven, and finding-driven background execution via a persistent queue, atomic worker claiming, lease expiration/abandoned-job recovery, and per-store pause/resume controls (`DASH-02`).
4. **Idempotency, Recovery, and Verification**: Prevent duplicate tasks, requisitions, transfers, tickets, reminders, or escalations under repeated events, out-of-order replays, or retries; verify resulting state in the target system before marking any execution `completed`; handle ambiguous outcomes via explicit reconciliation.
5. **Security & Auditability**: Enforce organization/store isolation, server-side RBAC, untrusted-data handling, and append-only audit logging across every lifecycle transition.

### Non-Goals / Explicit Exclusions

- **Excluded Execution Activities**: Original assignment activities `AUT-14` through `AUT-21` and `AUT-23` through `AUT-29` MUST NOT be implemented.
- **Reimplementing Existing Features**: Must NOT duplicate Proactive Monitoring (`Feature 005`), Conversational Copilot (`Feature 004` chat/proposal flow or `HApprovalService`), Dynamic MCP Registry (`Feature 003`), or Simulated Systems (`Feature 002` systems of record).
- **Deferred Capabilities**: Supervisor Dashboard UI (`Feature 007`), RAG (`Feature 008`), Long-Term Memory (`Feature 009`), Voice (`Feature 010`), Redis worker queues, and real external POS/ERP/WMS/HR/notification integrations are out of scope.

---

## User Scenarios & Testing *(mandatory)*

### User Story 1 - Automatic Shelf Replenishment with Task Completion Verification (`AUT-11`, Type A) (Priority: P1)

When shelf stock for a SKU falls below its configured shelf threshold while sufficient stock is available in the store's backroom, the autonomous execution engine detects the eligible condition, calculates the deterministic replenishment quantity, checks available backroom stock and eligible active employees, creates and assigns an `OperationalTask`, and transitions the job to `awaiting_task_completion` without mutating inventory. When a simulated task-completion event arrives, the engine executes the WMS shelf replenishment, verifies the resulting `StockMovement` and `InventoryBalance`, and marks the workflow `completed`.

**Why this priority**: Shelf replenishment directly prevents lost sales on the store floor while demonstrating end-to-end A-type autonomous execution across inventory, HR availability, tasking, event-driven completion, and source-system verification.

**Independent Test**: Seed a store with low shelf stock and sufficient backroom stock, run autonomous execution to verify `OperationalTask` creation and `awaiting_task_completion` state with zero inventory mutation, then replay/deliver a task-completion event and verify `replenish_shelf`, `StockMovement`, updated `InventoryBalance`, and `completed` job status.

**Acceptance Scenarios**:

1. **Given** a store with `SKU-001` having shelf stock below the configured shelf threshold, sufficient available backroom stock in `WH-001`, and an eligible active employee, **When** the autonomous execution worker processes `AUT-11` while execution is active, **Then** it calculates the deterministic replenishment quantity, creates and assigns an `OperationalTask`, transitions the job to `awaiting_task_completion`, and leaves `InventoryBalance` unmutated.
2. **Given** an `AUT-11` job in `awaiting_task_completion` linked to an `OperationalTask`, **When** a simulated task-completion event for that task is processed, **Then** the system invokes `WMSAdapter.replenish_shelf`, verifies the persisted `StockMovement` and updated shelf/backroom `InventoryBalance`, and transitions the job to `completed` with verification evidence.
3. **Given** an ongoing low-shelf condition that already has an active (`queued`, `awaiting_task_completion`, `executing`) or recently completed replenishment job within the policy cooldown window, **When** the scan runs again or a duplicate event is delivered, **Then** zero duplicate `OperationalTask` or `StockMovement` records are created.
4. **Given** a SKU with low shelf stock and zero available backroom stock (or no eligible active employee), **When** `AUT-11` evaluates eligibility, **Then** the job transitions to `blocked` with explicit reason and zero inventory mutation.

---

### User Story 2 - Inter-Warehouse Transfer Precedence & Purchase Requisition Approvals (`AUT-13` & `AUT-12`, Type H) (Priority: P1)

When stock is short, the autonomous execution engine evaluates `AUT-13` (inter-warehouse transfer) before `AUT-12` (external purchase requisition). If one warehouse has a shortage while the other holds surplus above its safety buffer, `AUT-13` prepares a `TransferRequest` (`status="pending"`) and a formal `HApprovalRequest` without fabricating an `ActionProposal` and without mutating inventory. Only when no feasible surplus transfer exists—or after the transfer outcome is known and a net store shortage remains—does `AUT-12` prepare a `PurchaseRequisition` (`status="pending"`) and a formal `HApprovalRequest`. Neither transfers nor purchase orders are committed until formally approved by an authorized Manager or Administrator.

**Why this priority**: Enforcing `AUT-13`-before-`AUT-12` precedence prevents unnecessary external purchasing when internal stock exists, while formal `HApprovalRequest` gating preserves human accountability.

**Independent Test**: Seed single-warehouse shortage with surplus in the second warehouse to verify `AUT-13` runs first and `AUT-12` is deferred; seed store-wide shortage with no surplus to verify `AUT-12` prepares a `PurchaseRequisition` + `HApprovalRequest`; test formal approval, rejection, and chat-confirmation-only boundaries.

**Acceptance Scenarios**:

1. **Given** Warehouse A is below its local threshold while Warehouse B has surplus above its safety buffer (`AUT-13`), **When** autonomous execution runs, **Then** `AUT-13` creates a `TransferRequest` (`status="pending"`) and a linked `HApprovalRequest` (`source_channel="autonomous_execution"`, zero `ActionProposal` created), `AUT-12` does not create a competing `PurchaseRequisition` while the transfer is pending, and zero `InventoryBalance` mutations occur before approval.
2. **Given** an `AUT-13` `HApprovalRequest` is rejected (or completes and a net store shortage still remains), **When** stock is re-evaluated, **Then** `AUT-12` evaluates total store shortage, creates a `PurchaseRequisition` (`status="pending"`) and a linked `HApprovalRequest` with deterministic quantity and justification, and creates zero `PurchaseOrder` records before approval.
3. **Given** a pending `HApprovalRequest` for `AUT-12` or `AUT-13` linked to an `AutonomousExecutionJob`, **When** an authorized Manager formally approves it via `HApprovalService`, **Then** the linked `PurchaseOrder` or `transfer_stock` movement executes, source-system state is verified, and both `HApprovalRequest.execution_status` and `AutonomousExecutionJob.status` transition to `completed`.
4. **Given** a pending `HApprovalRequest` for `AUT-12` or `AUT-13`, **When** an authorized Manager formally rejects it, **Then** the linked `PurchaseRequisition`/`TransferRequest` and `AutonomousExecutionJob` reflect rejection with zero operational commits.
5. **Given** a chat-initiated action proposal in Feature 004, **When** a manager confirms chat intent without formal `HApprovalRequest` approval, **Then** H-type commitments remain blocked until formal H-approval is recorded.

---

### User Story 3 - Customer Complaint Ticket Creation (`AUT-22`, Type A) (Priority: P2)

When a new `CustomerComplaint` is recorded (including via `desk.customer_complaint` event replay), the autonomous execution engine detects the unprocessed complaint, determines ticket priority, queue, and SLA due time using deterministic business rules, creates a linked `ServiceTicket` in the Task & Service Desk system, verifies ticket persistence, and prevents duplicate tickets on repeated events.

**Why this priority**: Automates customer-issue triage and guarantees every complaint becomes a tracked, prioritized service ticket without duplicates.

**Independent Test**: Replay a `desk.customer_complaint` event twice, run autonomous execution, and verify exactly one `ServiceTicket` is created with deterministic priority, `complaint_id` linkage, and persisted verification evidence.

**Acceptance Scenarios**:

1. **Given** a new `CustomerComplaint` with severity `high` and category `product_quality` that has no linked `ServiceTicket`, **When** autonomous execution runs, **Then** a `ServiceTicket` is created with deterministically derived priority, queue, and SLA due timestamp, linked via `complaint_id`, and verified as persisted.
2. **Given** the same `CustomerComplaint` or duplicate event is replayed multiple times, **When** autonomous execution runs again, **Then** zero duplicate `ServiceTicket` records are created.

---

### User Story 4 - Overdue Task Reminders & SLA Escalation (`AUT-30`, Type A) (Priority: P2)

When an `OperationalTask` becomes overdue relative to `SimulatedClock`, the autonomous execution engine evaluates configured SLA rules, persists a `SimulatedNotification` reminder to the assigned employee via the Task Service Desk adapter, escalates the task (`escalation_level` incremented, `escalated_at` set, keeping `status` in `open`/`in_progress`) and persists an escalation `SimulatedNotification` when the escalation SLA threshold is exceeded, and prevents duplicate notifications or over-escalation within the same policy window.

**Why this priority**: Ensures operational tasks do not silently miss deadlines and provides durable, queryable notification and escalation evidence.

**Independent Test**: Seed an overdue `OperationalTask`, advance `SimulatedClock` past reminder and escalation thresholds, run autonomous execution repeatedly, and verify `SimulatedNotification` records, `escalation_level`/`escalated_at` updates, `AuditLog` entries, and cooldown deduplication.

**Acceptance Scenarios**:

1. **Given** an `open` or `in_progress` `OperationalTask` past `due_at` within the reminder SLA window, **When** autonomous execution runs, **Then** a `SimulatedNotification` (`notification_type="reminder"`) is persisted for the assigned employee, an `AuditLog` event is recorded, and repeated runs within the reminder cooldown window create zero duplicate reminders.
2. **Given** an overdue `OperationalTask` past the escalation SLA threshold, **When** autonomous execution runs, **Then** `OperationalTask.escalation_level` increments and `escalated_at` is set (preserving valid `OperationalTask.status`), a `SimulatedNotification` (`notification_type="escalation"`) is persisted, and repeated runs within the same escalation window do not over-escalate.

---

### User Story 5 - Persistent Queue, Worker Recovery, and Pause/Resume Control (Priority: P1)

Autonomous execution runs in the background via a PostgreSQL-backed persistent queue (`AutonomousExecutionJob`) with a dedicated Python worker using `SELECT ... FOR UPDATE SKIP LOCKED` and lease expiration. Scheduled scans (e.g., Kubernetes CronJob or authenticated trigger) enqueue/initiate scans without replacing the queue. Per-store pause/resume (`AutonomousExecutionState`) halts autonomous execution independently of monitoring. Worker crashes, lease expirations, transient errors, and ambiguous external timeouts are handled safely without blind duplicate retries.

**Why this priority**: Background reliability, pause/resume isolation, and crash/timeout recovery are mandatory architectural requirements across Constitution Principles VII–IX and `ADR-031`.

**Independent Test**: Enqueue jobs across concurrent workers, simulate worker crash/lease expiration mid-execution, simulate transient vs. ambiguous timeout failures, and toggle `AutonomousExecutionState` pause/resume.

**Acceptance Scenarios**:

1. **Given** `AutonomousExecutionState.status == "paused"` for Store A while `MonitoringState.status == "active"`, **When** a scheduled scan or worker processes Store A, **Then** autonomous execution for Store A is skipped (`skipped_paused`) with zero operational mutations, while Store A's proactive monitoring continues normally.
2. **Given** a worker claims an `AutonomousExecutionJob` with a lease (`lease_expires_at`) and crashes before completion, **When** the lease expires and another worker runs recovery, **Then** non-mutating/safe pre-execution stages can be reclaimed up to `max_retries`, whereas jobs that crashed during external/mutation execution transition to `reconciliation_required` rather than blindly re-executing.
3. **Given** an execution fails with a transient error before any irreversible mutation, **When** `attempt_count < max_retries`, **Then** the job is rescheduled with bounded backoff; once `attempt_count >= max_retries`, it transitions to `failed` with sanitized error details and an `AuditLog` entry.
4. **Given** an external MCP or adapter call times out with an ambiguous outcome, **When** failure handling runs, **Then** the job transitions to `reconciliation_required` and does not blindly retry the mutation.

---

### Edge Cases

- What happens when `SKU.reorder_level`, `Supplier` records, or `PolicyRecord` thresholds are missing or invalid? Workflow marks the job `blocked` with explicit reason and never invents numeric defaults.
- What happens when an `OperationalTask` is overdue (`AUT-30`) but `assigned_employee_id` is `None` or the employee is inactive? Reminder is skipped/logged and task is escalated directly to the store Manager with `SimulatedNotification` (`notification_type="escalation"`) and `missing_assignee` evidence.
- What happens when an out-of-order `SimulatedEvent` arrives after a newer state was already processed? Idempotency keys and current source-system state checks prevent stale overwrites or duplicate actions.
- What happens when an external MCP write tool is unapproved, inactive, unreachable, or returns a schema mismatch? Execution is denied/failed server-side without mutating local records, and untrusted MCP payloads are sanitized.

---

## Requirements *(mandatory)*

### Functional Requirements

- **FR-001**: System MUST implement exactly five autonomous execution activities: `AUT-11` (A), `AUT-12` (H), `AUT-13` (H), `AUT-22` (A), and `AUT-30` (A), and MUST reject any request to execute excluded activities (`AUT-14`–`AUT-21`, `AUT-23`–`AUT-29`).
- **FR-002**: System MUST separate the execution lifecycle into explicit persisted stages: condition detection, eligibility evaluation, action preparation, authorization/approval (or `awaiting_task_completion` for `AUT-11`), execution, source-system verification, and completion or reconciliation.
- **FR-003**: System MUST compute all operational quantities (replenishment quantity, purchase requisition quantity, warehouse transfer quantity), complaint priority/SLA, and task reminder/escalation eligibility using deterministic backend rules reading from `PolicyRecord` and stored source data—never relying on free-form LLM arithmetic.
- **FR-004**: For `AUT-11` (A), system MUST verify shelf shortage, available backroom stock, and eligible active employees, create/assign an `OperationalTask`, transition to `awaiting_task_completion` without mutating inventory, invoke `WMSAdapter.replenish_shelf` only upon receiving a simulated task-completion event, and verify `StockMovement` + `InventoryBalance` before marking `completed`.
- **FR-005**: System MUST enforce deterministic `AUT-13`-before-`AUT-12` precedence: evaluate feasible inter-warehouse transfers (`AUT-13`) first and evaluate external purchase requisitions (`AUT-12`) only when no feasible surplus transfer exists or after a transfer outcome leaves a net shortage.
- **FR-006**: For `AUT-12` (H) and `AUT-13` (H), system MUST persist a `PurchaseRequisition` or `TransferRequest` (`status="pending"`), create or reuse a formal `HApprovalRequest` via `HApprovalService` (`source_channel="autonomous_execution"`) without fabricating `ActionProposal` records, link `AutonomousExecutionJob.h_approval_request_id`, and MUST NOT create a `PurchaseOrder` or mutate `InventoryBalance` before formal human approval.
- **FR-007**: For `AUT-22` (A), system MUST detect unprocessed `CustomerComplaint` records, deterministically assign priority, queue, and SLA due time, persist a linked `ServiceTicket`, verify persistence, and prevent duplicate tickets for the same complaint.
- **FR-008**: For `AUT-30` (A), system MUST detect overdue `OperationalTask` records against `SimulatedClock`, persist reminders and escalations as `SimulatedNotification` records via an extended `TaskServiceDeskAdapter`, update `OperationalTask.escalation_level` and `escalated_at` (preserving valid `OperationalTask.status` values), record `AuditLog` entries, and prevent duplicate notifications/escalations within configured cooldown windows.
- **FR-009**: System MUST execute background jobs via a PostgreSQL-backed persistent queue (`AutonomousExecutionJob`) and a dedicated Python worker using `SELECT ... FOR UPDATE SKIP LOCKED`, worker lease expiration, abandoned-job recovery, bounded retries for transient failures, `reconciliation_required` for ambiguous outcomes, and a Kubernetes CronJob / authenticated scheduled trigger that initiates periodic scans without replacing the persistent queue.
- **FR-010**: System MUST maintain a distinct per-store `AutonomousExecutionState` (`active` | `paused`) for `DASH-02` pause/resume control independent of `MonitoringState`, and MUST enforce organization/store isolation (`SEC-04`), `Administrator`/`Manager` RBAC (`SEC-03`), untrusted-data isolation (`SEC-02`), and append-only audit logging (`SEC-05`).

### Key Entities *(include if feature involves data)*

- **`AutonomousExecutionJob`**: PostgreSQL-backed persistent execution queue and lifecycle record (`organization_id`, `store_id`, `activity_code`, `classification`, `trigger_type`, `source_ref_type`, `source_ref_id`, `idempotency_key`, `status`, `lifecycle_stage`, `attempt_count`, `max_retries`, `next_retry_at`, `lease_owner`, `lease_expires_at`, `h_approval_request_id`, `linked_task_id`, `payload_json`, `verification_evidence_json`, `error_code`, `error_summary`).
- **`AutonomousExecutionState`**: Per-store autonomous execution pause/resume state (`organization_id`, `store_id`, `status` [`active` | `paused`], `reason`, `paused_by_user_id`, `paused_at`, `resumed_by_user_id`, `resumed_at`).
- **`SimulatedNotification`**: Persistent simulated reminder/escalation notification record (`store_id`, `task_id`, `recipient_employee_id`, `notification_type` [`reminder` | `escalation`], `escalation_level`, `idempotency_key`, `message`, `sent_at_sim_time`, `created_at`).
- **`MonitoringFinding` (Reused, Feature 005)**: Consumed as an input signal without duplicating Feature 005 detection logic.
- **`HApprovalRequest` (Reused, Feature 004)**: Formal human-approval gate reused for `AUT-12` and `AUT-13` without fabricating `ActionProposal` records.

---

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**: All 5 selected autonomous activities (`AUT-11`, `AUT-12`, `AUT-13`, `AUT-22`, `AUT-30`) execute end-to-end from background/event triggers without chat prompts and pass automated `pytest` unit and integration suites.
- **SC-002**: 100% of `AUT-11` assignments enter `awaiting_task_completion` with 0 immediate `InventoryBalance` mutations, and 100% of `completed` `AUT-11` workflows occur only after a simulated task-completion event and verified `StockMovement`/`InventoryBalance` updates.
- **SC-003**: 100% of H-type executions (`AUT-12`, `AUT-13`) enforce `AUT-13`-before-`AUT-12` precedence, create `HApprovalRequest` records without fabricating `ActionProposal` records, and commit 0 `PurchaseOrder` or `StockMovement` mutations prior to formal approval.
- **SC-004**: Repeated events, out-of-order event replays, and concurrent worker claims produce 0 duplicate tasks, requisitions, transfer requests, service tickets, or `SimulatedNotification` records within configured cooldown windows.
- **SC-005**: Expired worker leases and mid-execution crashes recover safely without blind duplicate mutations, transitioning ambiguous outcomes to `reconciliation_required`, and 0% of paused-store triggers (`AutonomousExecutionState.status == "paused"`) mutate operational state.

---

## Assumptions

- Feature 001–005 models, repositories, adapters, and services remain intact and are reused directly.
- `PolicyRecord` is the authoritative store/organization configuration source for numeric thresholds, cooldown windows, SLA durations, retry limits, and replenishment/transfer/reorder rules (`ADR-036`).
- All business timestamps (due dates, SLAs, cooldowns, notification timestamps) are evaluated against `SimulatedClock`; worker lease timestamps (`lease_expires_at`, `next_retry_at`) use UTC wall-clock time for infrastructure reliability.
