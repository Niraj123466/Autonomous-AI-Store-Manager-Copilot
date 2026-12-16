# Feature Specification: Proactive Monitoring

**Feature Branch**: `005-proactive-monitoring`

**Created**: 2026-12-17

**Status**: Draft (Clarified)

**Traceability Mapping**:
- **Primary Feature 005 Activities (Original IDs / SRS Aliases)**:
  - `MON-01` (Original PDF 01 / SRS `MON-01`): Compare daily sales against target and flag significant shortfalls.
  - `MON-05` (Original PDF 05 / SRS `MON-02`): Detect out-of-stock and below-reorder-level products.
  - `MON-07` (Original PDF 07 / SRS `MON-03`): Detect overdue deliveries and incoming supply risks.
  - `MON-09` (Original PDF 09 / SRS `MON-04`): Detect upcoming shifts with insufficient staff coverage.
  - `MON-10` (Original PDF 10 / SRS `MON-05`): Rank unresolved issues and overdue tasks by urgency and impact.
- **Integrated / Reused Platform Requirements**: `PLAT-05` (simulated clock & event replay), `COP-01` / `COP-02` (conversational copilot read/analysis integration), `INT-01` / `INT-04` (modular adapters & approved read-only MCP catalog), `SEC-02` (untrusted data isolation), `SEC-03` (server-side RBAC & policy enforcement), `SEC-04` (organization/store isolation), `SEC-05` (audit history), `DASH-02` (pause/resume autonomous monitoring operations).

**Input**: User description: "Feature 005 — Proactive Monitoring: Proactively identify important supermarket operational issues across five selected monitoring activities (MON-01, MON-05, MON-07, MON-09, MON-10), evaluate their severity and business impact using deterministic calculations, persist and deduplicate findings, rank unresolved issues and overdue tasks, integrate with the Conversational Copilot so managers can discuss detected issues, and reuse Feature 001–003 governance, RBAC, tenant isolation, and simulated operational systems without introducing Feature 006 autonomous execution."

---

## Clarifications

### Session 2026-12-17

- Q: Should `MON-01` evaluate only completed/full-day sales or also support pro-rated mid-day shortfall detection, and what default policy threshold should define a "significant shortfall"? → A: Support both `full_day` and `prorated_intraday` evaluation modes configurable via `PolicyRecord`, defaulting to `full_day` with a default `10%` significant shortfall threshold and configurable store operating hours; missing, incomplete, or stale source data must not produce misleading findings.
- Q: Should Feature 005 include an autonomous background periodic scheduler/worker loop, or provide on-demand/event-replay triggers and an authenticated scheduled-trigger endpoint for external invocation? → A: Support on-demand API triggers, `SimulatedClock`/`SimulatedEvent` replay hooks, and an authenticated internal scheduled-trigger endpoint invokable by an external CronJob/Kubernetes CronJob or future Feature 006 worker; do not introduce a permanent background scheduler, Celery, or Redis worker in Feature 005, and enforce idempotency and authorization on scheduled invocations.
- Q: When a subsequent monitoring run observes that a previously flagged condition has cleared, should the system automatically transition the finding to `resolved` or require manual closure? → A: Automatically transition `open` or `acknowledged` findings to `resolved` when a subsequent successful monitoring evaluation confirms the underlying condition has cleared, recording resolution timestamp, evidence, and evaluation run reference while preserving acknowledgement history and actor attribution; never auto-resolve when source data is missing, stale, incomplete, or evaluation fails.

---

## Problem Statement

Store managers cannot continuously inspect POS sales dashboards, warehouse and shelf inventory tables, supplier purchase orders, staff rosters, and task/service-desk queues to catch emerging operational problems before they hurt revenue or customer experience. Without automated, deterministic proactive monitoring:

- Significant daily sales shortfalls go unnoticed until end-of-day or end-of-week reviews.
- Out-of-stock shelves and below-reorder-level SKUs cause lost sales before replenishment or purchasing is considered.
- Overdue supplier deliveries and incoming supply risks create unexpected stockouts.
- Understaffed upcoming shifts are discovered too late to adjust coverage.
- Managers lack a unified, objective ranking of unresolved issues and overdue tasks by urgency and business impact, and cannot ask their conversational copilot about active store alerts.

Feature 005 delivers **Proactive Monitoring** as a modular, deterministic, auditable detection and prioritization layer on top of Feature 001 (authentication, RBAC, tenant isolation, audit logging), Feature 002 (simulated operational systems, configurable policies, simulated clock, event replay), Feature 003 (governed MCP catalog where applicable), and Feature 004 (Conversational Copilot).

---

## Goals & Non-Goals

### Goals

1. **Five Selected Monitoring Activities Only**: Implement `MON-01`, `MON-05`, `MON-07`, `MON-09`, and `MON-10` with deterministic evaluation logic, configurable thresholds, severity scoring, business impact assessment, evidence capture, and recommended next steps.
2. **Persistent, Deduplicated Findings & Run Traceability**: Persist monitoring runs and findings per store so detections survive restarts, avoid duplicate alerts across repeated runs or out-of-order event replays, and support manager acknowledgment/resolution tracking.
3. **Unified Urgency & Impact Prioritization (`MON-10`)**: Rank all unresolved monitoring findings and overdue operational tasks/tickets using configurable, deterministic urgency and impact rules.
4. **Copilot Discussion Integration**: Enable authorized managers to query, summarize, and discuss active monitoring findings and prioritized issues through the Feature 004 Conversational Copilot without triggering unconfirmed state changes.
5. **Pause/Resume & Simulation Alignment**: Respect per-store pause/resume controls for proactive monitoring (`DASH-02`) and evaluate against the store's simulated clock and event replay stream.
6. **Multi-Tenant Security & Auditability**: Enforce Feature 001 organization/store isolation, `Administrator` and `Manager` RBAC, and append-only audit logging across all monitoring runs, findings, and state changes.

### Non-Goals / Explicit Exclusions

- **Autonomous Execution (`Feature 006`)**: Feature 005 MUST NOT automatically execute replenishment tasks (`AUT-11`), create purchase requisitions (`AUT-12`), initiate inter-warehouse transfers (`AUT-13`), create customer service tickets (`AUT-22`), or send/escalate overdue task reminders (`AUT-30`). Monitoring findings may include recommended next steps, but execution belongs to Feature 006 or explicit manager-confirmed chat actions in Feature 004.
- **Excluded Monitoring Activities**: Original assignment monitoring activities `02, 03, 04, 06, and 08` MUST NOT be implemented.
- **Supervisor Dashboard UI (`Feature 007`)**: Frontend screens and visualizations are deferred to Feature 007; Feature 005 exposes backend capabilities and structured data contracts.
- **RAG, Long-Term Memory, and Voice (`Features 008–010`)**: Out of scope for Feature 005.

---

## User Scenarios & Testing *(mandatory)*

### User Story 1 - Proactive Detection of Sales, Stock, Supply, and Staffing Issues (Priority: P1)

An authorized store manager or system schedule triggers a proactive monitoring evaluation for a store. The system evaluates daily sales against target (`MON-01`), product stock levels across shelf, backroom, and warehouses (`MON-05`), supplier purchase orders and incoming supply risks (`MON-07`), and upcoming shift staffing coverage (`MON-09`) using deterministic rules and configurable store/organization policies. Each detected issue is persisted as an evidence-backed finding with severity, business impact, and recommended next steps—without mutating operational systems.

**Why this priority**: Accurate, deterministic detection of the four operational signal domains (`MON-01`, `MON-05`, `MON-07`, `MON-09`) is the core value of proactive monitoring and provides the inputs needed for issue prioritization and copilot discussion.

**Independent Test**: Can be fully tested by seeding a store with sales shortfalls, low-stock/out-of-stock SKUs, overdue/at-risk purchase orders, and understaffed upcoming shifts, running monitoring evaluation, and verifying that exact, evidence-backed findings are persisted with zero mutations to POS, WMS, ERP, HR, or Task Desk records.

**Acceptance Scenarios**:

1. **Given** a store with daily sales below the configured daily sales target beyond the configured shortfall threshold (`MON-01`), **When** monitoring runs for that store and simulated date, **Then** a finding is persisted containing actual sales, target amount, shortfall amount and percentage, severity, business impact summary, and recommended next steps.
2. **Given** a store where one or more SKUs have zero shelf/total stock or stock below the configured reorder level (`MON-05`), **When** monitoring runs, **Then** findings are persisted identifying each affected SKU, location (shelf, backroom, or warehouse), current stock versus reorder level, severity (e.g., out-of-stock ranked higher than below-reorder), and recommended next steps.
3. **Given** a store with open purchase orders past their expected delivery timestamp or facing incoming supply risk (`MON-07`), **When** monitoring runs against the simulated clock, **Then** findings are persisted identifying the purchase order, supplier, SKU, overdue duration or supply risk details, severity, and business impact.
4. **Given** a store with upcoming shifts where scheduled staff count or role coverage is below configured shift coverage requirements (`MON-09`), **When** monitoring runs, **Then** findings are persisted identifying the shift date/time window, required versus scheduled headcount/roles, coverage gap, and severity.
5. **Given** a store where all metrics are within configured healthy thresholds, **When** monitoring runs, **Then** the run completes with zero new active findings and records an auditable run summary.

---

### User Story 2 - Prioritized Ranking of Unresolved Issues and Overdue Tasks (Priority: P1)

A store manager needs to know what requires attention first across all active monitoring findings and unresolved operational tasks/tickets. Using `MON-10`, the system computes a deterministic priority ranking of unresolved issues and overdue tasks based on configurable urgency and business impact criteria, enabling the manager to focus on the highest-risk items first.

**Why this priority**: Detecting dozens of alerts without prioritization overwhelms managers; deterministic ranking (`MON-10`) turns raw detections and overdue tasks into an actionable queue.

**Independent Test**: Can be fully tested by seeding multiple monitoring findings across different severities alongside overdue tasks in Task Desk, requesting the `MON-10` prioritized ranking, and verifying deterministic ordering, tie-breaking, and score breakdown against configured weights.

**Acceptance Scenarios**:

1. **Given** a store with active findings across `MON-01`, `MON-05`, `MON-07`, `MON-09` and overdue tasks in Task Desk, **When** `MON-10` prioritization is evaluated, **Then** the system returns a deterministically ordered list ranked by configurable urgency and impact scores, including the score breakdown and source references for each item.
2. **Given** two unresolved items with identical urgency and impact scores, **When** `MON-10` ranks them, **Then** tie-breaking is deterministic and reproducible across repeated evaluations.
3. **Given** an Administrator updates the configurable urgency/impact weighting policy for the store or organization, **When** `MON-10` is re-evaluated, **Then** the ranking order reflects the updated policy without code changes.

---

### User Story 3 - Deduplication, Lifecycle Management, and Pause/Resume Control (Priority: P2)

During normal operations, monitoring runs repeatedly on schedule, during simulated clock advances, and across out-of-order event replays. The system prevents duplicate findings for the same ongoing issue, tracks finding lifecycle transitions (acknowledgment, resolution, dismissal), and respects per-store pause/resume controls so paused stores do not run background monitoring.

**Why this priority**: Without deduplication and pause/resume controls, repeated runs or event replays flood managers with duplicate alerts and violate operational safety requirements (`DASH-02`, Constitution Principle VIII).

**Independent Test**: Can be fully tested by running monitoring multiple times against unchanged data, replaying duplicate/out-of-order simulated events, acknowledging/resolving findings, and toggling monitoring pause/resume for a store.

**Acceptance Scenarios**:

1. **Given** an active `open` finding for SKU-001 below reorder level, **When** monitoring runs again (or a duplicate/out-of-order event is replayed) while the condition persists, **Then** no duplicate finding is created; the existing finding's evidence and last-observed timestamp are updated idempotently.
2. **Given** an authorized Manager or Administrator, **When** they acknowledge or dismiss a finding with an optional note, **Then** the finding status updates, an audit event is recorded, and subsequent runs do not re-create a duplicate while the finding remains tracked.
3. **Given** proactive monitoring is paused for Store A, **When** a scheduled trigger or event-driven background monitoring run attempts to execute for Store A, **Then** the evaluation is skipped, zero new findings are generated, and the pause state is preserved across application restarts.
4. **Given** proactive monitoring is resumed for Store A, **When** the next evaluation runs, **Then** Store A resumes normal monitoring and catches any conditions that emerged while paused.

---

### User Story 4 - Discussing Monitoring Findings via Conversational Copilot (Priority: P2)

A Store Manager opens the Feature 004 Conversational Copilot and asks natural-language questions such as "What are the most urgent issues in my store right now?", "Why was SKU-004 flagged?", or "Do we have any staffing gaps this weekend?". The copilot retrieves the store's authorized monitoring findings and `MON-10` rankings, explains the deterministic evidence and recommended next steps, and—if the manager asks to take action—routes through Feature 004's existing confirmation and H-approval gates.

**Why this priority**: Proactive monitoring is most valuable when managers can explore findings conversationally (`COP-01`, `COP-02`) without leaving their copilot workflow or bypassing action safety gates.

**Independent Test**: Can be fully tested by seeding findings for Store A, asking the Feature 004 copilot about active alerts and top priorities as Store A's manager, verifying accurate evidence-backed answers with zero unintended mutations, and verifying Store B's manager cannot access Store A's findings through chat.

**Acceptance Scenarios**:

1. **Given** active monitoring findings and a `MON-10` ranking for Store A, **When** Store A's Manager asks the copilot "What are my top store issues today?", **Then** the copilot retrieves Store A's ranked findings via read-only tools and presents the severity, evidence, and recommended next steps without mutating any records.
2. **Given** a monitoring finding containing adversarial text inside an underlying operational field (e.g., a supplier note or task description), **When** the copilot summarizes that finding, **Then** the field is treated as untrusted data and cannot trigger unauthorized tool calls.
3. **Given** Store A's Manager discusses a low-stock finding and asks the copilot to raise a purchase requisition (`AUT-12`), **When** the copilot responds, **Then** it follows Feature 004's `ActionProposal` confirmation and `HApprovalRequest` workflow rather than executing directly from the monitoring finding.

---

### User Story 5 - Multi-Tenant Isolation, Missing Data Handling, and Auditability (Priority: P1)

All monitoring evaluations, findings, policy configurations, and pause/resume controls strictly enforce Feature 001's organization and store isolation and RBAC (`Administrator` and `Manager`). Missing or stale source data is reported clearly as a blocked or partial monitoring run rather than inventing thresholds or metrics, and every monitoring lifecycle action is recorded in the append-only audit log.

**Why this priority**: Data isolation (`SEC-04`), server-side RBAC (`SEC-03`), auditability (`SEC-05`), and refusal to fabricate missing data (Constitution Principle IV) are non-negotiable platform invariants.

**Independent Test**: Can be fully tested by attempting cross-store finding access as a Store A Manager against Store B, simulating missing `PolicyRecord` or unavailable adapter data, and verifying `403`/`404` denials, explicit `blocked`/`partial` run statuses, and `AuditLog` entries.

**Acceptance Scenarios**:

1. **Given** a Manager scoped to Store A, **When** they attempt to view findings, trigger monitoring, or pause monitoring for Store B, **Then** the system denies access (`403 Forbidden`) and records an `authz.denied` audit event.
2. **Given** required source data or policy configuration is missing or an operational adapter fails during a run, **When** monitoring executes, **Then** the affected activity is recorded as `blocked` or `failed` with a clear diagnostic reason, unaffected activities can still complete if isolated, and no numbers are invented.
3. **Given** any monitoring run, finding creation, status update, or pause/resume change, **When** the operation completes, **Then** an append-only audit event is persisted with actor, scope, and outcome details.

---

### Edge Cases

- **Unauthenticated or Inactive User**: Requests without valid authentication or from deactivated users are rejected (`401 Unauthorized`) before accessing monitoring data or triggers.
- **Repeated / Out-of-Order Event Replay**: Replaying the same `SimulatedEvent` twice or out of chronological order MUST NOT create duplicate findings or regress a newer finding's evidence with older stale data.
- **Simulated Clock Time Travel / Boundary Dates**: Evaluating `MON-01` or `MON-09` when the simulated clock is at the start of a business day, end of a business day, or across midnight/timezone boundaries MUST use the store's `SimulatedClock` date/time consistently.
- **Missing Sales Target for a Date**: If no sales target is configured for the evaluated date in `MON-01`, the system MUST NOT invent a target; it records the activity evaluation as `blocked` or `skipped_missing_target` with a clear reason.
- **Zero or Negative Stock / Inconsistent Warehouse Totals**: Negative or mismatched shelf/warehouse counts in `MON-05` MUST still be flagged accurately (never silently clamped to zero in evidence).
- **Partial Run Failure Across Activities**: If one monitoring activity (e.g., `MON-07` ERP adapter) fails or times out while others succeed, the run records `partial_failure` with per-activity status rather than discarding valid findings from `MON-01`, `MON-05`, or `MON-09`.
- **Paused Monitoring vs. Manual Inspection**: When monitoring is paused for a store, managers MUST still be able to view and acknowledge/dismiss existing findings and query them in the copilot, while background/scheduled triggers skip evaluation.
- **Excluded Activities Requested**: Any attempt to configure or trigger excluded monitoring activities (`02, 03, 04, 06, 08`) MUST be rejected as unsupported.

---

## Requirements *(mandatory)*

### Functional Requirements

#### Selected Monitoring Activities & Deterministic Evaluation

- **FR-001**: System MUST implement ONLY the five selected proactive monitoring activities—`MON-01` (daily sales vs. target), `MON-05` (out-of-stock / below-reorder products), `MON-07` (overdue deliveries / incoming supply risks), `MON-09` (insufficient upcoming shift coverage), and `MON-10` (ranking unresolved issues and overdue tasks)—and MUST NOT implement excluded monitoring activities (`02, 03, 04, 06, 08`).
- **FR-002**: All monitoring calculations (sales variances, stock deficits, overdue durations, supply risk checks, shift coverage gaps, severity classifications, and priority scores) MUST be executed deterministically in application code using stored operational data and configurable policy records (`PolicyRecord`), never free-form LLM arithmetic.
- **FR-003**: **MON-01 (Daily Sales vs. Target)**: System MUST support both `full_day` (completed simulated-day sales vs. configured daily target) and `prorated_intraday` (actual sales vs. target prorated by elapsed configurable store operating hours) evaluation modes via `PolicyRecord`, defaulting to `full_day` and a `10%` significant shortfall threshold. Missing, incomplete, or stale POS/target data MUST NOT produce misleading shortfall findings and MUST instead record the evaluation as blocked/incomplete.
- **FR-004**: **MON-05 (Out-of-Stock & Below-Reorder Products)**: System MUST evaluate product inventory across store shelf, backroom, and warehouse locations against configured reorder levels and safety thresholds, distinguishing out-of-stock conditions from below-reorder-level conditions with severity reflecting stock criticality.
- **FR-005**: **MON-07 (Overdue Deliveries & Incoming Supply Risks)**: System MUST evaluate open purchase orders against their expected delivery timestamps relative to the store's simulated clock to detect overdue deliveries, and flag incoming supply risks when an open purchase order's expected delivery falls within a configurable risk lookahead window while the corresponding SKU is already below reorder/safety level or when a supplier has active overdue orders.
- **FR-006**: **MON-09 (Insufficient Upcoming Shift Coverage)**: System MUST compare scheduled shifts and staff availability within a configurable upcoming lookahead window (relative to the store's simulated clock) against configured shift headcount and role coverage requirements, flagging shifts with coverage deficits.
- **FR-007**: **MON-10 (Rank Unresolved Issues & Overdue Tasks)**: System MUST deterministically rank all unresolved monitoring findings and open/overdue operational tasks or service tickets for a store by urgency and business impact using configurable weighting criteria, producing a reproducible ordered list with score breakdowns.
- **FR-008**: Every persisted monitoring finding MUST include: stable activity ID (`MON-01`, `MON-05`, `MON-07`, `MON-09`), store/organization scope, severity level, human-readable summary, business impact description, structured evidence payload (exact source entity IDs, observed metrics, policy thresholds, evaluation timestamp), and recommended next steps (informational only; no automatic execution).

#### Triggering, Scheduling, Lifecycle & Deduplication

- **FR-009**: System MUST support triggering monitoring evaluations via: (a) on-demand API triggers by an authorized Manager or Administrator, (b) `SimulatedClock` / `SimulatedEvent` replay hooks, and (c) an authenticated internal scheduled-trigger endpoint invokable by an external CronJob, Kubernetes CronJob, or future Feature 006 worker—enforcing idempotency and authorization on all invocations. Feature 005 MUST NOT introduce a permanent background scheduler, Celery, or Redis worker.
- **FR-010**: System MUST persist each monitoring run (`MonitoringRun`) with trigger type, simulated evaluation timestamp, per-activity execution status (`completed`, `blocked`, `failed`, `skipped_paused`), diagnostic error details if any, and counts of findings created, updated, and resolved.
- **FR-011**: System MUST enforce idempotent deduplication using a deterministic deduplication key per store, monitoring activity, and target subject/window so repeated runs or replayed/out-of-order simulated events update existing active findings rather than creating duplicates.
- **FR-012**: System MUST support finding lifecycle management (`open`, `acknowledged`, `resolved`, `dismissed`) with actor attribution, optional manager notes, and timestamps. When a subsequent successful monitoring evaluation confirms that the underlying condition has cleared, `open` or `acknowledged` findings MUST automatically transition to `resolved`, recording the resolution timestamp, clearing evidence, and evaluation run reference while preserving prior acknowledgement history and actor attribution. Failed, incomplete, or missing/stale-data evaluations MUST NEVER auto-resolve existing findings.

#### Pause/Resume, Scope Isolation, Copilot Integration & Auditability

- **FR-013**: System MUST provide per-store proactive monitoring pause and resume controls (`DASH-02`) persisted in PostgreSQL; when paused, scheduled or event-driven background monitoring evaluations MUST be skipped without generating new findings, while existing findings remain readable and manageable.
- **FR-014**: Feature 005 MUST NOT execute any state-changing Feature 006 autonomous actions (`AUT-11`, `AUT-12`, `AUT-13`, `AUT-22`, `AUT-30`) or mutate POS, ERP, WMS, HR, or Task Desk operational records.
- **FR-015**: System MUST expose read-only monitoring query and `MON-10` ranking capabilities to the Feature 004 Conversational Copilot so managers can discuss active findings, evidence, and priorities in chat, while treating finding text/evidence as untrusted data (`SEC-02`) and routing any user-requested follow-up actions through Feature 004's confirmation and H-approval gates.
- **FR-016**: System MUST enforce Feature 001 authentication, RBAC (`Administrator` within organization scope; `Manager` within assigned store scope), and strict organization/store isolation across all monitoring endpoints, runs, findings, policy configurations, and scheduled-trigger invocations.
- **FR-017**: System MUST record append-only audit events via Feature 001's audit service for monitoring runs, finding detections/transitions, policy threshold changes, pause/resume changes, and authorization denials.
- **FR-018**: System MUST consume Feature 002 operational systems exclusively through their modular adapter interfaces (`POSAdapter`, `ERPAdapter`, `WMSAdapter`, `HRAdapter`, `TaskServiceDeskAdapter`) and optionally enrich read-only context via Feature 003's approved, active, healthy MCP tools where configured.

### Key Entities

- **MonitoringPolicy**: Store- or organization-scoped configurable thresholds, lookahead windows, severity rules, and `MON-10` urgency/impact weights stored via the platform policy mechanism (`PolicyRecord`), with explicit documented demo defaults.
- **MonitoringState**: Per-store persisted operational control state tracking whether proactive monitoring is `active` or `paused`, who paused/resumed it, reason, and timestamps.
- **MonitoringRun**: Persistent record of a monitoring evaluation execution for a store, capturing `run_id`, `organization_id`, `store_id`, `trigger_type` (`manual`, `event_replay`, `scheduled`), `evaluated_at_sim_time`, `status` (`completed`, `partial_failure`, `blocked`, `failed`, `skipped_paused`), per-activity results, and summary counts.
- **MonitoringFinding**: Persistent operational issue detected by `MON-01`, `MON-05`, `MON-07`, or `MON-09`, capturing `id`, `organization_id`, `store_id`, `activity_id`, `dedup_key`, `target_entity_type`, `target_entity_id`, `severity` (`critical`, `high`, `medium`, `low`), `status` (`open`, `acknowledged`, `resolved`, `dismissed`), `title`, `business_impact`, `evidence_json`, `recommended_actions_json`, `first_detected_at`, `last_observed_at`, `resolved_at`, and `acknowledged_by_user_id`.
- **PrioritizedIssueItem (`MON-10` View/Projection)**: Deterministic ranked item combining unresolved `MonitoringFinding` records and open/overdue `Task`/`Ticket` records with `urgency_score`, `impact_score`, `composite_priority_score`, `rank`, and source references.

---

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001 (Deterministic Detection Accuracy)**: 100% of seeded test scenarios for `MON-01`, `MON-05`, `MON-07`, and `MON-09` produce exact, evidence-backed findings matching deterministic calculations against configured policy thresholds, with zero fabricated metrics.
- **SC-002 (Prioritization Reproducibility)**: 100% of `MON-10` ranking evaluations produce identical, deterministic ordering and score breakdowns for unchanged inputs, and dynamically reflect policy weight changes.
- **SC-003 (Idempotency & Deduplication)**: 100% of repeated monitoring runs, duplicate events, and out-of-order event replays produce zero duplicate active findings for the same underlying operational issue.
- **SC-004 (Zero Unauthorized Mutations)**: 100% of monitoring evaluations and copilot finding discussions perform zero write operations against POS, ERP, WMS, HR, or Task Desk operational tables.
- **SC-005 (Pause/Resume & Restart Durability)**: 100% of paused-store background/event triggers skip evaluation with zero new findings, and 100% of persisted findings, runs, and pause states survive application restarts.
- **SC-006 (Tenant & Role Isolation)**: 100% of cross-store and cross-organization monitoring read, trigger, or pause/resume attempts are denied (`403`/`404`) and recorded in the audit log.
- **SC-007 (Scope Discipline)**: 0 excluded monitoring activities (`02, 03, 04, 06, 08`) and 0 Feature 006 autonomous execution commits are present or triggered by Feature 005.

---

## Assumptions

- **Feature 001–004 Baseline**: Feature 001 (auth, RBAC, stores, `PolicyRecord`, `AuditLog`), Feature 002 (simulated POS, ERP, WMS, HR, Task Desk adapters, `SimulatedClock`, `SimulatedEvent` replay, seeded 1-store / 2-warehouse / 20-SKU / 7-employee / 14-day sales dataset), Feature 003 (governed MCP catalog), and Feature 004 (`CopilotGraph` / `CopilotToolCatalog`) are operational and reused directly.
- **Configurable Policy Defaults**: All numeric thresholds (sales shortfall %, lookahead hours/days, urgency/impact weights) will be stored in `PolicyRecord` with explicit, documented demo defaults rather than hardcoded in business logic (`ADR-036`).
- **Backend-First Delivery**: Supervisor Dashboard UI components for viewing findings and toggling pause/resume will be built in Feature 007 on top of Feature 005's backend APIs and data models.
