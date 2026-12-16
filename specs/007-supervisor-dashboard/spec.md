# Feature Specification: Supervisor Dashboard

**Feature Branch**: `007-supervisor-dashboard`  
**Created**: 2026-12-17  
**Status**: Draft  
**Input**: User description: "Feature 007 — Supervisor Dashboard (`DASH-01`, `DASH-02`) for the Autonomous AI Store Manager project: a single web application providing the supervisor/manager interface across store overview, conversational AI copilot, human approval management, operational tasks and autonomous execution status, proactive monitoring findings, audit log viewing, MCP server/tool governance, user management, document management interface, and per-store autonomous execution pause/resume controls."

## User Scenarios & Testing *(mandatory)*

### User Story 1 - Store Operational Overview, Monitoring Findings & Pause/Resume Control (Priority: P1)

A Store Manager or Administrator signs in to the supervisor dashboard and lands on the Store Overview. The dashboard resolves the active store context from the user's authorized store list: a Manager is scoped to their assigned store, while an Administrator selects an active store from the stores belonging to their organization (defaulting to the first available organization store when none is yet selected) and can switch stores across all store-scoped views. They immediately see the store's operational health summary—daily sales versus target, inventory alerts, staffing coverage status, overdue tasks, active monitoring status, and autonomous execution status—alongside the prioritized issue queue and proactive monitoring findings (`MON-01` through `MON-05`). From this view or the dedicated monitoring and execution views, they can inspect finding evidence and recommended actions, acknowledge/dismiss/resolve findings (with an optional note), trigger an on-demand monitoring scan, and pause or resume autonomous execution (and/or proactive monitoring) for the store with an optional recorded reason.

**Why this priority**: Satisfies the core `DASH-01` (monitoring, tasks, approvals, and activity visibility) and `DASH-02` (pause/resume autonomous operations) requirements, giving supervisors immediate situational awareness and an emergency brake over autonomous store actions.

**Independent Test**: Can be tested by signing in as a Manager, viewing the store overview metrics, acknowledging a monitoring finding, pausing autonomous execution with a reason, verifying that the paused state persists across page reloads and blocks new autonomous execution scans, and resuming autonomous execution.

**Acceptance Scenarios**:

1. **Given** an authenticated Manager assigned to a store, **When** they open the Store Overview, **Then** they see only their assigned store's operational summary (sales vs. target, stock/inventory alerts, shift coverage, open findings, pending approvals, and active/paused status for both monitoring and autonomous execution).
2. **Given** an open proactive monitoring finding (`MON-01`–`MON-05`), **When** the Manager inspects it, **Then** they see the severity, evidence details, and recommended next steps, and can acknowledge, dismiss, or resolve it with an optional note.
3. **Given** autonomous execution is `active` for the store, **When** the Manager or Administrator activates the Pause Autonomous Execution control (optionally providing a reason up to 500 characters), **Then** the store's autonomous execution state immediately changes to `paused`, persists across reloads, and prevents new autonomous execution jobs from being claimed or scans from enqueuing new work.
4. **Given** autonomous execution is `paused` for the store, **When** the Manager or Administrator activates Resume Autonomous Execution (optionally providing a reason up to 500 characters), **Then** the state returns to `active` and queued eligible jobs can be processed again.
5. **Given** an Administrator in an organization with one or more stores, **When** they select a store in the dashboard store selector, **Then** the Store Overview and all store-scoped views (Monitoring, Tasks & Autonomous Execution, Approvals, Copilot store context, and Audit Log store filter) update to reflect the selected store.

---

### User Story 2 - Conversational AI Copilot & Chat Action Confirmation (Priority: P1)

A Store Manager or Administrator opens the Copilot workspace to ask operational questions (information retrieval), request KPI/trend explanations (analysis), ask for operational plans (planning), or request a state-changing action (chat-initiated action). They can create, switch between, and delete their own conversations. When the copilot proposes a state-changing action, the interface presents a clear Action Proposal card showing the impact summary, expiration time, and whether formal H-type approval is required; the initiating user can explicitly confirm or reject the proposal before any state mutation occurs.

**Why this priority**: Provides the primary natural-language interface to the store operations copilot while enforcing the human-in-the-loop confirmation boundary before any chat-initiated write.

**Independent Test**: Can be tested by starting a conversation, asking a read-only sales question (verifying evidence/tools used and zero proposals), requesting a state-changing action (verifying a pending proposal is shown without mutating store state), and confirming or rejecting the proposal.

**Acceptance Scenarios**:

1. **Given** an authenticated user in the Copilot workspace, **When** they send an information or analysis query, **Then** the assistant response displays the answer along with supporting evidence (tools used and computed KPIs) and creates no action proposal.
2. **Given** a user requests a state-changing operation in chat, **When** the copilot returns an Action Proposal in `pending_confirmation` status, **Then** the user sees the proposed action details, impact summary, and expiration countdown, and can confirm or reject it.
3. **Given** a `pending_confirmation` proposal created by Manager A, **When** another user (including an Administrator) views it, **Then** they cannot confirm it (confirm action is unavailable/denied), though an Administrator may reject/cancel it.
4. **Given** an ambiguous or interrupted execution proposal in `reconciliation_required` or `executing` state, **When** the user triggers reconciliation, **Then** the interface displays the verified outcome without blindly re-executing the write.

---

### User Story 3 - Human Approval Management (H-Type Approvals) (Priority: P1)

A Store Manager or Administrator opens the Approvals queue to review pending H-type approval requests (`AUT-12` purchase requisitions, `AUT-13` inter-warehouse transfers, and H-policy MCP tool actions) originating from either background autonomous execution or confirmed chat proposals. Each request displays the activity code, source channel, target details, supporting evidence/reason, and expiration time. The authorized user can formally approve (triggering governed execution and source-system verification) or reject (with a reason), and can filter historical decisions by approval and execution status.

**Why this priority**: Enforces the mandatory `H`-type human approval gate (`DASH-01` and Constitution Principle VII) so sensitive purchasing and inventory transfer commitments never execute without explicit human authorization.

**Independent Test**: Can be tested by reviewing a pending `AUT-12` or `AUT-13` approval request, approving it with a reason, and verifying that the approval status transitions to `approved`, execution proceeds with verification evidence, and rejecting another pending request prevents execution.

**Acceptance Scenarios**:

1. **Given** a pending `AUT-12` (purchase requisition) or `AUT-13` (warehouse transfer) approval request, **When** an authorized Manager (for their store) or Administrator (for their organization) approves it with a reason, **Then** the request transitions to `approved`, execution is initiated, and resulting verification evidence is displayed.
2. **Given** a pending approval request, **When** an authorized user rejects it with a reason, **Then** the request transitions to `rejected` and no purchase order, stock transfer, or external write is committed.
3. **Given** an already-decided or expired approval request, **When** a user attempts to approve or reject it again, **Then** the system prevents duplicate execution and clearly shows the current conflict/final state.

---

### User Story 4 - Operational Tasks, Autonomous Execution Jobs & Notifications (Priority: P2)

A Store Manager or Administrator inspects the Tasks & Autonomous Execution view to track operational tasks, customer complaints, service tickets, autonomous execution jobs (`AUT-11`, `AUT-12`, `AUT-13`, `AUT-22`, `AUT-30`), and simulated notifications/SLA escalations. They can trigger an on-demand autonomous execution scan (when not paused), filter jobs by status/activity/classification, inspect job verification evidence or failure summaries, and manually reconcile jobs in `reconciliation_required` state by confirming completion (subject to source-system verification) or marking failed with an operator note.

**Why this priority**: Delivers full operational transparency into autonomous background work, source-system verification evidence, and exception handling (`DASH-01`).

**Independent Test**: Can be tested by triggering an execution scan, inspecting job statuses and linked tasks/tickets/notifications, and reconciling a job in `reconciliation_required` state.

**Acceptance Scenarios**:

1. **Given** an active store, **When** a Manager or Administrator views the Tasks & Execution view, **Then** they see operational tasks (including overdue indicators and escalation levels), service tickets, simulated notifications, and autonomous execution jobs with their lifecycle statuses.
2. **Given** a job in `reconciliation_required` state, **When** the Manager or Administrator submits a reconciliation decision (`confirm_completed` or `mark_failed`) with an operator note, **Then** the system verifies source-system state (for `confirm_completed`) and updates the job status accordingly or reports a verification conflict.
3. **Given** autonomous execution is `paused`, **When** a user views the execution page or attempts to trigger a scan, **Then** the paused banner is clearly shown and the scan reports `skipped_paused` without enqueuing jobs.

---

### User Story 5 - Audit Log Viewing (Priority: P2)

An Administrator or Manager opens the Audit Logs view to inspect recorded system events—authentication attempts, authorization denials, monitoring runs, autonomous executions, H-type approvals, chat proposals, and MCP governance actions. Users can filter logs by event type (and store for Administrators) and paginate through chronological records. Managers see only store-policy-permitted events for their assigned store, while Administrators see all organization audit events.

**Why this priority**: Supports operational accountability and security observability (`DASH-01`, `SEC-05`) while respecting role-based visibility boundaries.

**Independent Test**: Can be tested by signing in as a Manager and verifying only store-permitted audit events appear, then signing in as an Administrator and verifying organization-wide and `admin_only` audit events appear.

**Acceptance Scenarios**:

1. **Given** an authenticated Manager, **When** they view Audit Logs, **Then** they see only audit events for their assigned store that are permitted by store policy, with no cross-store or admin-only records exposed.
2. **Given** an authenticated Administrator, **When** they view Audit Logs, **Then** they can view all organization audit events and filter by store and event type.

---

### User Story 6 - Administrator MCP Server & Tool Governance (Priority: P2)

An Administrator opens the MCP Governance view to register remote Streamable HTTP MCP servers, configure redacted authentication settings (encrypted secret or environment-variable reference, never exposing raw secrets), trigger configuration sync, validate server connectivity, discover tools, and review/approve/reject/activate/deactivate tools or override their read/write classification. Managers cannot access MCP governance mutations and can only view the active, healthy, approved tool catalog for their scope if needed.

**Why this priority**: Enables plug-and-play external tool onboarding while preserving default-deny security for write-capable tools (`INT-02`–`INT-05`).

**Independent Test**: Can be tested by signing in as an Administrator, registering a Streamable HTTP MCP server, validating connection, discovering tools, approving a write tool with role policy, activating it, and verifying that a Manager cannot access admin governance controls.

**Acceptance Scenarios**:

1. **Given** an Administrator on the MCP Governance page, **When** they register a new remote Streamable HTTP MCP server with credentials, **Then** the server appears with `pending` health status and redacted authentication summary (never displaying raw secrets).
2. **Given** a registered MCP server, **When** the Administrator validates connectivity and discovers tools, **Then** newly discovered write-capable tools default to unapproved/inactive (`write` effective classification) until explicitly approved and activated.
3. **Given** an Administrator changes a tool's effective classification after approval, **When** the change is saved, **Then** the tool reverts to `pending_approval` and `inactive` requiring re-approval.
4. **Given** a Manager user, **When** they navigate the dashboard, **Then** MCP server registration and tool approval/activation controls are hidden and any direct governance attempt is denied by the backend.

---

### User Story 7 - Administrator User Management (Priority: P3)

An Administrator opens the User Management view to list users in their organization, filter by store/role/active status, create new Manager accounts assigned to a store, update a Manager's name, store assignment, or active status, and immediately deactivate a Manager (revoking active sessions). Managers do not have access to user administration.

**Why this priority**: Allows Administrators to onboard and govern store managers without manual database intervention.

**Independent Test**: Can be tested by signing in as an Administrator, creating a new Manager account, editing their name/status, deactivating them, and verifying the deactivated Manager can no longer access the dashboard.

**Acceptance Scenarios**:

1. **Given** an Administrator on the User Management page, **When** they create a new Manager with email, full name, password, and store assignment, **Then** the new Manager appears in the user list and can sign in to the dashboard.
2. **Given** an active Manager account, **When** the Administrator deactivates the account, **Then** the Manager's active sessions are revoked and subsequent API requests are rejected.

---

### User Story 8 - Document Management Interface (Priority: P3)

A Manager or Administrator opens the Documents view from the dashboard navigation to see the placeholder / Coming Soon interface for organizational and store knowledge documents. The view clearly informs the user that PDF/DOCX document upload, indexing, and RAG retrieval will arrive in Feature 008 (`008-rag`), without exposing upload controls, document listings, ingestion status, or unimplemented Feature 008 dependencies.

**Why this priority**: Prepares the supervisor dashboard navigation and layout for document management while respecting the strict boundary that RAG ingestion belongs to Feature 008.

**Independent Test**: Can be tested by navigating to the Documents view as a Manager or Administrator and verifying the Coming Soon placeholder renders cleanly without errors or calls to unimplemented backend endpoints.

**Acceptance Scenarios**:

1. **Given** an authenticated Manager or Administrator, **When** they navigate to the Documents section, **Then** a clean Coming Soon placeholder page renders explaining that document upload, indexing, and RAG retrieval arrive in Feature 008, with zero network errors or hypothetical Feature 008 API calls.

---

### Edge Cases

- What happens when a user's session expires or is revoked by an Administrator while the dashboard is open? The application must handle authentication failures gracefully, attempt a single token refresh if applicable, and otherwise clear local session state and redirect to the Sign-In screen with a clear message.
- What happens when a Manager attempts to access an Administrator-only route or another store's data via URL manipulation? The UI must block unauthorized route navigation and, if an API call is made, surface the backend's authorization denial cleanly without exposing cross-scope data.
- What happens when an Administrator account has no default store assigned or manages multiple stores in their organization? The dashboard fetches the user's authorized stores via the additive `GET /api/v1/stores` endpoint (derived strictly from the authenticated principal's organization and role on the server), allowing the Administrator to select any store within their organization across Store Overview and all store-scoped views, while Managers see only their assigned store. If an organization has no active stores, the dashboard displays an informative empty state.
- What happens when an MCP server is unreachable, times out, or returns invalid tool schemas during discovery? The UI must display the sanitized health/validation error message without crashing or leaking connection secrets.
- What happens when an Action Proposal or H-Approval Request expires while the user is viewing it? Attempting to confirm/approve must surface the conflict/expiration state clearly and refresh the item status.
- What happens when a network error or backend service unavailability occurs on any dashboard panel? Each view must display a localized, recoverable error state with a retry option rather than a blank screen.

## Requirements *(mandatory)*

### Functional Requirements

- **FR-001**: System MUST provide a single web application serving both `Administrator` and `Manager` roles with authenticated sign-in, token refresh, and sign-out (current session or all sessions).
- **FR-002**: System MUST enforce role-based navigation and view visibility in the UI while relying on backend server-side RBAC and organization/store isolation as the authoritative security boundary.
- **FR-003**: System MUST provide a Store Overview screen displaying store operational summaries (sales vs. target, inventory/stock status, shift coverage, open monitoring findings, pending H-approvals, overdue tasks, and current monitoring and autonomous execution states), with Administrator store selection across the organization's stores and Manager access scoped to their assigned store.
- **FR-004**: System MUST provide a Conversational AI Copilot workspace supporting conversation creation, listing, history viewing, deletion, message submission, evidence/KPI display, and explicit confirmation/rejection/reconciliation of Action Proposals.
- **FR-005**: System MUST provide a Human Approval Management screen listing pending and historical H-type approval requests (`AUT-12`, `AUT-13`, and H-policy MCP actions) with supporting evidence, approve/reject actions requiring a reason, and execution verification status.
- **FR-006**: System MUST provide an Operational Tasks & Autonomous Execution screen displaying operational tasks, customer complaints/service tickets, autonomous execution jobs (`AUT-11`, `AUT-12`, `AUT-13`, `AUT-22`, and `AUT-30`), simulated notifications, on-demand scan triggers, and manual job reconciliation (`confirm_completed` / `mark_failed`).
- **FR-007**: System MUST provide a Proactive Monitoring Findings screen displaying findings (`MON-01`–`MON-05`), prioritized issues (`MON-10`), severity/evidence/recommendations, on-demand monitoring runs, and separate acknowledge, dismiss, and resolve actions (each accepting an optional note).
- **FR-008**: System MUST provide per-store Pause and Resume controls for autonomous execution (`DASH-02`)—and separately for proactive monitoring—accepting an optional reason (up to 500 characters for autonomous execution) and clearly reflecting `active` vs. `paused` status across the dashboard.
- **FR-009**: System MUST provide an Audit Log viewer with filtering (by event type, and by store for Administrators) and pagination, respecting Manager store-policy-permitted visibility vs. Administrator organization-wide visibility.
- **FR-010**: System MUST provide an Administrator-only MCP Server & Tool Governance screen supporting server registration (Streamable HTTP), editing, soft-deletion, config sync, connection validation, tool discovery, tool approval/rejection, classification override, and activation/deactivation without ever displaying raw secrets.
- **FR-011**: System MUST provide an Administrator-only User Management screen supporting listing users, creating Manager accounts assigned to a store, updating user details/store/status, and deactivating Managers.
- **FR-012**: System MUST provide a Documents page in the dashboard navigation displaying a Coming Soon placeholder explaining that document upload, indexing, and RAG retrieval arrive in Feature 008, without implementing upload, listing, ingestion, or indexing functionality or calling hypothetical Feature 008 endpoints.
- **FR-013**: System MUST treat all operational text, document names, ticket/product fields, and MCP tool metadata rendered in the UI as untrusted display content (no unsafe HTML/script injection).
- **FR-014**: System MUST NOT embed secrets, API keys, or credentials in the frontend bundle or client-side storage beyond standard short-lived session tokens.
- **FR-015**: System MUST provide an additive authenticated `GET /api/v1/stores` endpoint (preserving existing `GET /api/v1/stores/{store_id}` behavior) that derives tenant and store scope strictly from the authenticated principal on the server: Administrators receive only stores belonging to their organization, and Managers receive only the store(s) assigned to them, ignoring any frontend-supplied organization or arbitrary store scope. Automated tests MUST verify both organization isolation and Manager store isolation for this endpoint.

### Traceability & Scope Boundaries

- **Covered Requirements**:
  - `DASH-01`: Monitoring, tasks, approvals, and activity dashboard.
  - `DASH-02`: Pause/resume autonomous operations from the supervisor dashboard.
  - **Integrates with**: `PLAT-01`, `PLAT-03`, `COP-01`–`COP-04`, `INT-02`–`INT-05`, `MON-01`–`MON-05`, `AUT-11`, `AUT-12`, `AUT-13`, `AUT-22`, `AUT-30`, `SEC-01`–`SEC-05`.
- **Explicit Exclusions**:
  - RAG/document ingestion, chunking, embedding, and Weaviate indexing (`008-rag`).
  - Long-term manager/store memory management UI and retention engine (`009-memory`).
  - Push-to-talk STT/TTS voice interface (`010-voice`).
  - Docker/Kubernetes deployment packaging (`011-deployment`).
  - Excluded assignment activities (monitoring 02, 03, 04, 06, 08; execution 14–21 and 23–29).
  - Reimplementing any backend business logic already delivered in Features 001–006.

### Key Entities *(include if feature involves data)*

- **Authenticated User Session**: Represents the signed-in `Administrator` or `Manager` with role, organization scope, assigned store scope, and active session tokens.
- **Store Operational Context**: The currently selected store's identity, simulated clock time, monitoring state (`active`/`paused`), and autonomous execution state (`active`/`paused`).
- **Dashboard View State**: Client-side navigation, filter, pagination, and loading/error states synchronized with backend API resources (conversations, proposals, H-approvals, findings, tasks, execution jobs, audit logs, MCP servers/tools, and users).

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**: An authenticated Manager or Administrator can sign in and view the Store Overview with live operational data, monitoring status, and autonomous execution status in under 3 seconds under normal local/demo conditions.
- **SC-002**: 100% of H-type approval requests (`AUT-12`, `AUT-13`) and chat Action Proposals require explicit user action in the UI before any backend execution or commitment occurs.
- **SC-003**: Pausing autonomous execution from the dashboard immediately updates the displayed store state to `paused` and prevents subsequent scan triggers from enqueuing new execution jobs until explicitly resumed.
- **SC-004**: 100% of Administrator-only governance capabilities (user creation/deactivation, MCP server registration/tool approval) are inaccessible to Manager accounts both in UI navigation and via backend enforcement.
- **SC-005**: All 10 planned dashboard areas render without uncaught runtime errors, expose zero secrets or credentials in client code, and provide recoverable error states when backend requests fail.

## Assumptions

- The backend API from Features 001–006 (`/api/v1/...`) is the single source of truth for all business logic, persistence, RBAC, and validation.
- The initial demo environment operates with English-only UI text, 1 store, 2 warehouses, 20 SKUs, 7 employees, and 14 days of sales history, while the UI layout avoids hardcoding single-store assumptions where multi-store extensibility applies.
- Desktop and standard tablet/laptop viewports are the primary targets for the supervisor dashboard, with responsive layout support.
- Periodic polling or manual refresh (configurable during technical planning) is sufficient for keeping monitoring findings, execution jobs, and approval queues up to date without requiring WebSockets in Feature 007.

