---

description: "Task list for Feature 007 — Supervisor Dashboard"
---

# Tasks: Supervisor Dashboard (`007-supervisor-dashboard`)

**Input**: Design documents from `/specs/007-supervisor-dashboard/`  
**Prerequisites**: `plan.md`, `spec.md`, `research.md`, `data-model.md`, `contracts/dashboard-api-and-ui.md`, `quickstart.md`

**Tests**: Included for the additive `GET /api/v1/stores` backend isolation contract (`pytest`) and frontend UI workflows (`vitest` + React Testing Library) as specified in `plan.md` and `spec.md` (`FR-015`).

**Organization**: Tasks are grouped by user story (`US1`–`US8`) so each story can be implemented and tested independently.

## Format: `[ID] [P?] [Story] Description`

- **[P]**: Can run in parallel (different files, no dependencies)
- **[Story]**: User story label (`US1`–`US8`) for user story phases only
- Exact file paths are included in every task

---

## Phase 1: Setup (Shared Infrastructure)

**Purpose**: Initialize the `frontend/` React + TypeScript + Vite workspace alongside `backend/`.

- [X] T001 Initialize `frontend/package.json` with React 19, TypeScript, Vite, `react-router-dom`, `@tanstack/react-query`, `lucide-react`, Tailwind CSS, and Vitest + React Testing Library dev dependencies
- [X] T002 [P] Configure strict TypeScript compiler options in `frontend/tsconfig.json` and `frontend/tsconfig.node.json`
- [X] T003 [P] Configure Vite dev server proxy (`/api`, `/health`, `/ready` -> `http://localhost:8000`) and Vitest `jsdom` environment in `frontend/vite.config.ts` and `frontend/tests/setup.ts`
- [X] T004 [P] Create entry HTML and base styles in `frontend/index.html` and `frontend/src/index.css`

---

## Phase 2: Foundational (Blocking Prerequisites)

**Purpose**: Additive `GET /api/v1/stores` backend endpoint with isolation tests, plus frontend API client, auth/store contexts, routing, and layout shell.

**⚠️ CRITICAL**: No user story implementation can begin until this phase is complete.

- [X] T005 Add `StoreListResponse` schema (`data-model.md` `StoreListResponse.items`) in `backend/src/app/schemas/store.py`
- [X] T006 Add `list_stores_for_context` repository query and service method deriving organization/store scope strictly from `AuthenticatedContext` in `backend/src/app/repositories/store_repository.py` and `backend/src/app/services/store_service.py`
- [X] T007 Add authenticated `GET /api/v1/stores` endpoint (preserving `GET /api/v1/stores/{store_id}`) in `backend/src/app/api/v1/stores.py`
- [X] T008 Add Pytest integration tests verifying organization isolation (Admin sees only own org stores) and Manager store isolation (Manager sees only assigned store) for `GET /api/v1/stores` in `backend/tests/integration/test_stores_list.py`
- [X] T009 [P] Define TypeScript API DTO interfaces mirroring Features 001–006 schemas and `ApiErrorEnvelope` in `frontend/src/types/api.ts`
- [X] T010 Implement HTTP API client with Bearer token injection, standard `ErrorResponse` parsing, and single-flight `POST /api/v1/auth/refresh` retry lock in `frontend/src/api/client.ts`
- [X] T011 [P] Implement auth and store API modules (`login`, `refresh`, `logout`, `me`, `listStores`) in `frontend/src/api/auth.ts` and `frontend/src/api/stores.ts`
- [X] T012 Implement `AuthContext` (`data-model.md` `AuthSessionState.accessToken`, `AuthSessionState.refreshToken`, `AuthSessionState.user`, `AuthSessionState.status`) in `frontend/src/context/AuthContext.tsx`
- [X] T013 Implement `StoreContext` (`data-model.md` `ActiveStoreContext.stores`, `ActiveStoreContext.activeStoreId`, `ActiveStoreContext.activeStore`) locking Managers to their assigned store and allowing Administrators to switch org stores in `frontend/src/context/StoreContext.tsx`
- [X] T014 [P] Create reusable common UI components (`StatusBadge`, `ErrorBanner`, `EmptyState`, `ConfirmModal`) rendering all untrusted operational text as escaped React text nodes in `frontend/src/components/common/`
- [X] T015 Create `LoginPage` (`POST /api/v1/auth/login`), role-gated route guards (`DashboardNavigationState`), `AppShell`, `Sidebar`, and `Header` (with Admin store selector and sign-out controls) in `frontend/src/pages/LoginPage.tsx`, `frontend/src/components/layout/AppShell.tsx`, `frontend/src/components/layout/Sidebar.tsx`, `frontend/src/components/layout/Header.tsx`, and `frontend/src/App.tsx`
- [X] T016 Add foundational auth & role-based route guard tests in `frontend/tests/auth-and-routing.test.tsx`

**Checkpoint**: Backend `GET /api/v1/stores` passes isolation tests; frontend builds, authenticates, resolves active store, and enforces role-based route navigation.

---

## Phase 3: User Story 1 - Store Operational Overview, Monitoring Findings & Pause/Resume Control (Priority: P1) 🎯 MVP

**Goal**: Deliver the Store Overview operational summary, Proactive Monitoring findings (`MON-01`–`MON-05`), `MON-10` prioritized issue queue, and per-store Pause/Resume controls (`DASH-02`) for autonomous execution and monitoring.

**Independent Test**: Sign in as Manager or Administrator, inspect Store Overview KPIs and monitoring findings, acknowledge/dismiss/resolve a finding, pause autonomous execution with an optional reason, verify paused state persists and blocks scans, and resume execution.

### Tests for User Story 1

- [X] T017 [P] [US1] Write UI workflow tests for Store Overview, Admin store switching, monitoring findings (`acknowledge`/`dismiss`/`resolve`), and autonomous execution pause/resume (`DASH-02`) in `frontend/tests/overview-and-pause.test.tsx`

### Implementation for User Story 1

- [X] T018 [P] [US1] Implement monitoring API client (`getMonitoringState`, `listRuns`, `triggerRun`, `pauseMonitoring`, `resumeMonitoring`, `listFindings`, `getFinding`, `acknowledgeFinding`, `dismissFinding`, `resolveFinding`, `getPriorities`) in `frontend/src/api/monitoring.ts`
- [X] T019 [P] [US1] Implement store operational summary & execution state API helpers (`getDailySummary`, `getInventory`, `getShiftCoverage`, `getSimClock`, `getExecutionState`, `pauseExecution`, `resumeExecution`) in `frontend/src/api/stores.ts` and `frontend/src/api/executions.ts`
- [X] T020 [US1] Build `OverviewPage` displaying store KPIs (sales vs. target, inventory alerts, shift coverage, open findings, pending approvals, overdue tasks), simulated clock, and per-store monitoring & autonomous execution pause/resume controls (optional `reason` max 500 chars) in `frontend/src/pages/OverviewPage.tsx`
- [X] T021 [US1] Build `MonitoringPage` displaying `MON-01`–`MON-05` findings with filters, evidence/recommendation detail drawer, `MON-10` prioritized queue, on-demand run trigger, and separate `acknowledge`, `dismiss`, and `resolve` actions (optional `note`) in `frontend/src/pages/MonitoringPage.tsx`

**Checkpoint**: User Story 1 (MVP) is complete and independently testable via `overview-and-pause.test.tsx`.

---

## Phase 4: User Story 2 - Conversational AI Copilot & Chat Action Confirmation (Priority: P1)

**Goal**: Provide the Conversational AI Copilot workspace with conversation CRUD, evidence/KPI display, and explicit Action Proposal confirmation/rejection/reconciliation respecting `ADR-042` ownership rules.

**Independent Test**: Create a conversation, send a read-only query (verify evidence and zero proposals), request a state-changing action (verify `pending_confirmation` card), and confirm/reject/reconcile.

### Tests for User Story 2

- [X] T022 [P] [US2] Write UI workflow tests for Copilot conversations, evidence rendering, proposal ownership (`proposed_by_user_id`), and confirm/reject/reconcile flows in `frontend/tests/copilot-and-approvals.test.tsx`

### Implementation for User Story 2

- [X] T023 [P] [US2] Implement copilot API client (`listConversations`, `createConversation`, `getConversation`, `deleteConversation`, `sendMessage`, `confirmProposal`, `rejectProposal`, `reconcileProposal`) in `frontend/src/api/copilot.ts`
- [X] T024 [US2] Build `CopilotPage` with conversation sidebar, message thread, tool/KPI evidence cards, and Action Proposal confirmation/rejection/reconciliation controls in `frontend/src/pages/CopilotPage.tsx`

**Checkpoint**: User Story 2 is complete and independently testable.

---

## Phase 5: User Story 3 - Human Approval Management (H-Type Approvals) (Priority: P1)

**Goal**: Provide the Human Approval Management queue for `AUT-12`, `AUT-13`, and H-policy MCP tool approvals with required decision reasons and execution verification status.

**Independent Test**: Review pending H-type approval requests, approve with a reason (verifying execution status), and reject another request (verifying no execution).

### Tests for User Story 3

- [X] T025 [P] [US3] Add H-type approval queue, approve/reject reason validation, and conflict-handling tests to `frontend/tests/copilot-and-approvals.test.tsx`

### Implementation for User Story 3

- [X] T026 [P] [US3] Add H-approval API functions (`listApprovals`, `getApproval`, `approveRequest`, `rejectRequest`) to `frontend/src/api/copilot.ts`
- [X] T027 [US3] Build `ApprovalsPage` with status/activity filters, evidence inspection, approve/reject modal requiring a `reason`, and verification status display in `frontend/src/pages/ApprovalsPage.tsx`

**Checkpoint**: All P1 user stories (`US1`, `US2`, `US3`) are complete and independently testable.

---

## Phase 6: User Story 4 - Operational Tasks, Autonomous Execution Jobs & Notifications (Priority: P2)

**Goal**: Provide visibility into operational tasks, customer complaints, service tickets, autonomous execution jobs (`AUT-11`, `AUT-12`, `AUT-13`, `AUT-22`, `AUT-30`), simulated notifications, scan triggers, and manual job reconciliation.

**Independent Test**: View tasks/tickets/jobs/notifications, trigger a scan (observing `skipped_paused` when paused), and reconcile a `reconciliation_required` job.

### Tests for User Story 4

- [X] T028 [P] [US4] Write UI workflow tests for Tasks & Autonomous Execution (`AUT-11`, `AUT-12`, `AUT-13`, `AUT-22`, `AUT-30`), scan triggers, and job reconciliation in `frontend/tests/tasks-and-monitoring.test.tsx`

### Implementation for User Story 4

- [X] T029 [P] [US4] Add task/desk and execution job API functions (`listTasks`, `listTickets`, `listComplaints`, `listJobs`, `getJob`, `triggerExecutionScan`, `reconcileJob`, `listNotifications`) to `frontend/src/api/executions.ts`
- [X] T030 [US4] Build `TasksExecutionPage` with tabbed views for Operational Tasks, Complaints & Service Tickets, Autonomous Execution Jobs (`AUT-11`, `AUT-12`, `AUT-13`, `AUT-22`, `AUT-30`), Simulated Notifications, and manual reconciliation modal in `frontend/src/pages/TasksExecutionPage.tsx`

**Checkpoint**: User Story 4 is complete and independently testable.

---

## Phase 7: User Story 5 - Audit Log Viewing (Priority: P2)

**Goal**: Provide chronological, filterable, paginated Audit Log viewing respecting Manager store-policy-permitted visibility vs. Administrator organization-wide visibility.

**Independent Test**: View Audit Logs as Manager (store-scoped) and as Administrator (org-wide with store/event filters).

### Implementation for User Story 5

- [X] T031 [P] [US5] Implement audit log API client (`listAuditLogs` with `store_id`, `event_type`, `limit`, `offset`) in `frontend/src/api/audit.ts`
- [X] T032 [US5] Build `AuditLogsPage` with event type filter, Admin store filter, pagination, and expandable event details in `frontend/src/pages/AuditLogsPage.tsx`
- [X] T033 [US5] Add Audit Log role-scoping and pagination tests to `frontend/tests/admin-governance.test.tsx`

**Checkpoint**: User Story 5 is complete and independently testable.

---

## Phase 8: User Story 6 - Administrator MCP Server & Tool Governance (Priority: P2)

**Goal**: Provide Administrator-only MCP server registration (Streamable HTTP), redacted auth summary display, config sync, connectivity validation, tool discovery, and tool approval/classification/activation controls.

**Independent Test**: Sign in as Administrator, register a server, validate connectivity, discover tools, approve/activate a tool, and verify Managers cannot access governance controls.

### Tests for User Story 6

- [X] T034 [P] [US6] Add MCP Server & Tool Governance workflow tests (redacted `auth_summary`, default-deny write tools, classification re-approval) to `frontend/tests/admin-governance.test.tsx`

### Implementation for User Story 6

- [X] T035 [P] [US6] Implement MCP registry API client (`listServers`, `createServer`, `updateServer`, `deleteServer`, `validateServer`, `discoverTools`, `syncConfig`, `listTools`, `approveTool`, `rejectTool`, `overrideClassification`, `activateTool`, `deactivateTool`) in `frontend/src/api/mcp.ts`
- [X] T036 [US6] Build `McpGovernancePage` with server list/registration/edit/soft-delete forms, config sync button, validation/discovery actions, and tool governance controls in `frontend/src/pages/McpGovernancePage.tsx`

**Checkpoint**: User Story 6 is complete and independently testable.

---

## Phase 9: User Story 7 - Administrator User Management (Priority: P3)

**Goal**: Provide Administrator-only user listing, Manager account creation, profile/store/status updates, and immediate deactivation.

**Independent Test**: Sign in as Administrator, create a Manager assigned to a store, update their details, and deactivate them.

### Implementation for User Story 7

- [X] T037 [P] [US7] Implement admin user management API client (`listUsers`, `createManager`, `updateUser`, `deactivateUser`) in `frontend/src/api/adminUsers.ts`
- [X] T038 [US7] Build `UserManagementPage` with store/role/status filters, Manager creation modal, edit modal, and deactivation confirmation in `frontend/src/pages/UserManagementPage.tsx`
- [X] T039 [US7] Add User Management CRUD and deactivation tests to `frontend/tests/admin-governance.test.tsx`

**Checkpoint**: User Story 7 is complete and independently testable.

---

## Phase 10: User Story 8 - Document Management Interface (Priority: P3)

**Goal**: Provide the `/documents` Coming Soon placeholder page explaining that document upload, indexing, and RAG retrieval arrive in Feature 008 (`008-rag`), with zero Feature 008 API calls.

**Independent Test**: Navigate to `/documents` as Manager or Administrator and verify the Coming Soon placeholder renders cleanly with zero network requests.

### Implementation for User Story 8

- [X] T040 [P] [US8] Build `DocumentsPage` Coming Soon placeholder for Feature 008 (`008-rag`) in `frontend/src/pages/DocumentsPage.tsx`
- [X] T041 [P] [US8] Write test verifying `DocumentsPage` renders cleanly for both roles with zero unimplemented API calls in `frontend/tests/documents-placeholder.test.tsx`

**Checkpoint**: All 8 user stories (`US1`–`US8`) are complete and independently testable.

---

## Phase 11: Polish & Cross-Cutting Concerns

**Purpose**: End-to-end verification, security/bundle checks, and documentation updates.

- [X] T042 Run full backend `pytest` suite (including `backend/tests/integration/test_stores_list.py`) and verify zero regressions across Features 001–006
- [X] T043 Run full frontend `npm test` (Vitest) and `npm run build` (TypeScript strict check + production bundle) in `frontend/` and verify zero secrets or `dangerouslySetInnerHTML` usage
- [X] T044 Validate `specs/007-supervisor-dashboard/quickstart.md` scenarios against running backend + frontend and update `docs/requirements/REQUIREMENTS_TRACEABILITY.md` and `docs/ai-usage-log.md` with verified evidence

---

## Dependencies & Execution Order

### Phase Dependencies

- **Setup (Phase 1)**: Starts immediately.
- **Foundational (Phase 2)**: Depends on Phase 1; blocks all user stories (`US1`–`US8`).
- **User Stories (Phases 3–10)**: Depend on Phase 2 completion.
  - **P1 Stories (`US1`, `US2`, `US3`)**: Can proceed in parallel after Phase 2, or sequentially `US1 -> US2 -> US3`.
  - **P2 Stories (`US4`, `US5`, `US6`)**: Can proceed in parallel after Phase 2.
  - **P3 Stories (`US7`, `US8`)**: Can proceed in parallel after Phase 2.
- **Polish (Phase 11)**: Depends on completion of Phases 3–10.

### Parallel Opportunities

- Phase 1: `T002`, `T003`, `T004` can run in parallel after `T001`.
- Phase 2: `T009`, `T011`, `T014` can run in parallel with backend `T005`–`T008`.
- Once Phase 2 is done, all API client modules (`T018`, `T019`, `T023`, `T026`, `T029`, `T031`, `T035`, `T037`) and independent story tests can be developed in parallel.

### Implementation Strategy

1. **MVP First**: Complete Phase 1 + Phase 2 + Phase 3 (`US1`: Store Overview, Monitoring Findings, Pause/Resume `DASH-02`) and validate independently.
2. **Core Operations**: Complete `US2` (Copilot) and `US3` (H-Approvals) to deliver the full P1 human-in-the-loop supervisor workflow.
3. **Full Governance & Polish**: Complete `US4`–`US8` and run Phase 11 verification gates.

