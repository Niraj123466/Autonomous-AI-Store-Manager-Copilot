# Manager-Friendly UI Audit — Phase 1

**Date:** 2026-12-23  
**Scope:** Frontend language, labels, statuses, messages, and usability for non-technical supermarket managers  
**Backend / API / Schema Changes:** None (strictly presentational)

---

## 1. Consistent Business Terminology Glossary

| Technical / Developer Term | Preferred Manager-Friendly Term | Notes |
|---|---|---|
| Autonomous Execution | Automatic Task Handling | Consistent across Overview, Tasks, and modals |
| Proactive Monitoring | Automatic Store Monitoring | Consistent across Sidebar, Overview, and Monitoring |
| Monitoring Findings / Open Findings | Store Issues / Open Store Issues | Keeps monitoring findings distinct from maintenance tickets |
| Low Stock SKUs | Products Running Low | Plain retail term |
| Pending H-Approvals / H-Type Approval | Actions Awaiting Approval / Manager Approval | Explains who approves and why |
| Simulated Clock | Current Store Time | Shows store local date/time cleanly |
| Deterministic Ranking | Ordered by Urgency | Explains sorting without jargon |
| Prioritized Issue Queue (MON-10) | Top Issues to Review | Activity code removed from primary heading |
| Execution Job | Task Progress | Tab shows status of automated tasks |
| Operational Tasks | Store Tasks | Simpler, natural phrasing |
| Service Tickets | Maintenance & Issue Requests | Distinguishes tickets from monitoring findings |
| Action Proposal | Proposed Action | Clearer in Copilot chat cards |
| Trigger Scan | Check for New Tasks | Describes outcome of button click |
| Run Monitoring Scan | Check Store Now | Describes outcome of button click |
| Reconcile Outcome | Verify Outcome | Explains what happens after checking |
| `skipped_paused` | paused (no new tasks queued) | Plain-language explanation instead of raw code |
| `exec: not_started` / `exec: completed` | Not started / Completed | Human-readable badge text |
| Supervisor Console / Dashboard | Store Management Console | Supermarket-friendly framing |

---

## 2. Pages & Components Audited

1. **Shared Shell & Authentication**: `index.html`, `Sidebar.tsx`, `Header.tsx`, `LoginPage.tsx`, `StatusBadge.tsx`
2. **Store Overview**: `OverviewPage.tsx`
3. **AI Copilot**: `CopilotPage.tsx`
4. **Approvals**: `ApprovalsPage.tsx`
5. **Tasks & Execution**: `TasksExecutionPage.tsx`
6. **Monitoring**: `MonitoringPage.tsx`
7. **Activity Builder**: `ActivityBuilderPage.tsx`, `TriggerManagementPanel.tsx`
8. **Audit Logs**: `AuditLogsPage.tsx`
9. **MCP Governance & User Management (Admin)**: `McpGovernancePage.tsx`, `UserManagementPage.tsx`

---

## 3. Audit Findings

### 3.1 Shared Shell, Navigation & Login

| ID | Component | Existing Wording | Why It May Confuse Managers | Recommended Replacement | Presentational Only? | Priority | Status |
|---|---|---|---|---|---|---|---|
| SH-01 | `index.html` | `Autonomous AI Store Manager — Supervisor Dashboard` | "Supervisor Dashboard" sounds technical/corporate | `Store Manager — Store Management Console` | Yes | Low | Implemented |
| SH-02 | `Sidebar.tsx` | `Supervisor Console` | Unfamiliar framing for store managers | `Store Management` | Yes | Low | Implemented |
| SH-03 | `Sidebar.tsx` | `Tasks & Execution` | "Execution" is developer terminology | `Tasks & Progress` | Yes | High | Implemented |
| SH-04 | `Sidebar.tsx` | `Monitoring` | Slightly vague without context | `Store Monitoring` | Yes | Medium | Implemented |
| SH-05 | `Sidebar.tsx` | `Activity Builder` | Clear enough, though workflow jargon exists inside | Keep `Activity Builder` (clarify page subtitle) | Yes | Low | Deferred (no change needed) |
| SH-06 | `Sidebar.tsx` | `MCP Governance` | "MCP" is a technical protocol acronym | `Connected Systems (MCP)` (admin-only) | Yes | Low | Implemented |
| SH-07 | `LoginPage.tsx` | `Supervisor Dashboard Sign-In` | Same "Supervisor Dashboard" framing | `Store Manager Sign-In` | Yes | Low | Implemented |
| SH-08 | `StatusBadge.tsx` | Raw snake_case tokens (`pending_confirmation`, `reconciliation_required`, `awaiting_h_approval`, `not_started`, `exec: ...`) | Underscores and `exec:` prefixes look like database values | Keep `inferBadgeTone` compatible with raw values; format display text at call sites or via a helper | Yes | High | Implemented |

### 3.2 Store Overview (`OverviewPage.tsx`)

| ID | Component | Existing Wording | Why It May Confuse Managers | Recommended Replacement | Presentational Only? | Priority | Status |
|---|---|---|---|---|---|---|---|
| OV-01 | `OverviewPage.tsx` | `Operational Overview` | Slightly technical/formal | `Store Overview` | Yes | Medium | Implemented |
| OV-02 | `OverviewPage.tsx` | `Simulated Clock:` | Managers expect real store time, not "simulation" jargon | `Current Store Time:` | Yes | High | Implemented |
| OV-03 | `OverviewPage.tsx` | `Autonomous Execution` | Developer-style phrasing | `Automatic Task Handling` | Yes | High | Implemented |
| OV-04 | `OverviewPage.tsx` | `Pause Autonomous Execution` / `Resume Autonomous Execution` | Long, technical button labels | `Pause Automatic Handling` / `Resume Automatic Handling` | Yes | High | Implemented |
| OV-05 | `OverviewPage.tsx` | `Proactive Monitoring` | Technical buzzword | `Automatic Store Monitoring` | Yes | High | Implemented |
| OV-06 | `OverviewPage.tsx` | `Pause Monitoring` / `Resume Monitoring` | Acceptable; align with modal wording | Keep concise button labels, update modal title to `Automatic Store Monitoring` | Yes | Medium | Implemented |
| OV-07 | `OverviewPage.tsx` | `Low Stock SKUs` / `Tracked balances` | "SKU" and "tracked balances" are technical/warehouse jargon | `Products Running Low` / `Items needing restock` | Yes | High | Implemented |
| OV-08 | `OverviewPage.tsx` | `Open Findings` / `MON-01, 05, 07, 09, 10` | Internal activity codes mean nothing to managers | `Open Store Issues` / `Automatic store checks` | Yes | High | Implemented |
| OV-09 | `OverviewPage.tsx` | `Pending H-Approvals` | "H-Approvals" is an internal classification code | `Actions Awaiting Approval` | Yes | High | Implemented |
| OV-10 | `OverviewPage.tsx` | `Prioritized Issue Queue (MON-10)` | Exposes internal code `(MON-10)` | `Top Issues to Review` | Yes | High | Implemented |
| OV-11 | `OverviewPage.tsx` | `Deterministic ranking of open monitoring findings, overdue tasks, and service tickets.` | "Deterministic ranking" and "monitoring findings" are developer terms | `Ordered by urgency across open store issues, overdue tasks, and maintenance requests.` | Yes | High | Implemented |
| OV-12 | `OverviewPage.tsx` | `{item.activity_id ?? item.source_type} • Score {score}` | Exposes raw activity ID and unexplained numerical score | Show plain source type label (e.g., `Store Issue`, `Overdue Task`, `Maintenance Request`) and `Urgency: {score}` | Yes | High | Implemented |
| OV-13 | `OverviewPage.tsx` | Modal: `New background scans will be skipped while paused...` / `Background scans and eligible queued work will resume...` | "background scans" and "eligible queued work" sound like server jobs | `Automatic checks will pause for this store until resumed. You can add a reason below.` / `Automatic checks and waiting tasks will start again for this store.` | Yes | Medium | Implemented |

### 3.3 AI Copilot (`CopilotPage.tsx`)

| ID | Component | Existing Wording | Why It May Confuse Managers | Recommended Replacement | Presentational Only? | Priority | Status |
|---|---|---|---|---|---|---|---|
| CP-01 | `CopilotPage.tsx` | `Ask the AI Store Operations Copilot about sales, inventory, shifts, or propose store actions.` | Slightly verbose | `Ask your Store Assistant about sales, stock levels, staff shifts, or request a store action.` | Yes | Medium | Implemented |
| CP-02 | `CopilotPage.tsx` | `Action Proposal: {toolLabel}` | Shows internal tool identifier like `wms.create_transfer` prominently | `Proposed Action: {friendly label}` (show raw tool identifier in small secondary text / expandable technical details) | Yes | High | Implemented |
| CP-03 | `CopilotPage.tsx` | `Requires H-Approval: Yes/No` | "H-Approval" is internal jargon | `Needs Manager Approval: Yes/No` | Yes | High | Implemented |
| CP-04 | `CopilotPage.tsx` | `Expires: {iso_timestamp}` | Raw ISO timestamp is hard to read | Format date/time cleanly with `toLocaleString()` fallback | Yes | Medium | Implemented |
| CP-05 | `CopilotPage.tsx` | `Reconcile Outcome` | Accounting/engineering verb | `Verify Outcome` | Yes | High | Implemented |
| CP-06 | `CopilotPage.tsx` | `Copilot is thinking...` | Friendly enough; keep consistent | Keep `Assistant is thinking...` or `Copilot is thinking...` | Yes | Low | Deferred (acceptable) |
| CP-07 | `CopilotPage.tsx` | Expandable `Details` shows raw `Intent:` and `Tools:` | Already collapsed in `<details>` (good pattern!) | Keep collapsed; relabel summary to `Technical details` | Yes | Low | Remaining (Phase 2) |

### 3.4 Approvals (`ApprovalsPage.tsx`)

| ID | Component | Existing Wording | Why It May Confuse Managers | Recommended Replacement | Presentational Only? | Priority | Status |
|---|---|---|---|---|---|---|---|
| AP-01 | `ApprovalsPage.tsx` | `Human Approval Management` | Sounds robotic ("Human Approval") | `Approvals` | Yes | High | Implemented |
| AP-02 | `ApprovalsPage.tsx` | `Review and decide H-type approvals (AUT-12, AUT-13, and H-policy MCP actions).` | Exposes internal codes and policy jargon | `Review and approve or reject actions that need a manager's decision before proceeding.` | Yes | High | Implemented |
| AP-03 | `ApprovalsPage.tsx` | `{req.activity_code}` and `exec: {req.execution_status}` | Prominent internal code and `exec:` prefix | Show readable action type (`Purchase Request`, `Stock Transfer`, etc. fallback to code) and readable status (`Execution: Not started`) | Yes | High | Implemented |
| AP-04 | `ApprovalsPage.tsx` | Raw JSON `<pre>{JSON.stringify(req.payload_json)}</pre>` | Unformatted JSON dumps are intimidating for managers | Wrap raw JSON inside a collapsible `<details>` labeled `Technical details` and show a clean summary when possible | Yes | High | Implemented |
| AP-05 | `ApprovalsPage.tsx` | `Channel: {req.source_channel}` | Raw snake_case channel | Friendly label (e.g., `Automatic Handling`, `AI Copilot`) + formatted timestamp | Yes | Medium | Implemented |
| AP-06 | `ApprovalsPage.tsx` | `There are no H-type approval requests matching the current filter.` | Uses "H-type" jargon | `There are no actions awaiting approval for the selected filter.` | Yes | High | Implemented |
| AP-07 | `ApprovalsPage.tsx` | Modal: `Approve H-Type Request` / `Reject H-Type Request` | "H-Type" jargon | `Approve Action` / `Reject Action` | Yes | High | Implemented |
| AP-08 | `ApprovalsPage.tsx` | Modal: `Approving will commit the governed operation and verify source-system state.` | Heavy developer language | `Approving will carry out this action and confirm that the store system is updated.` | Yes | High | Implemented |
| AP-09 | `ApprovalsPage.tsx` | Modal: `Rejecting will cancel the pending purchase, transfer, or tool request.` | "tool request" is technical | `Rejecting will cancel this pending request. No changes will be made.` | Yes | Medium | Implemented |

### 3.5 Tasks & Execution (`TasksExecutionPage.tsx`)

| ID | Component | Existing Wording | Why It May Confuse Managers | Recommended Replacement | Presentational Only? | Priority | Status |
|---|---|---|---|---|---|---|---|
| TE-01 | `TasksExecutionPage.tsx` | `Tasks & Autonomous Execution` | Developer phrasing | `Tasks & Progress` | Yes | High | Implemented |
| TE-02 | `TasksExecutionPage.tsx` | `Track AUT-11, AUT-12, AUT-13, AUT-22, and AUT-30 jobs, operational tasks, tickets, and notifications.` | Lists 5 internal activity codes | `Track automated tasks, store tasks, maintenance requests, and alerts.` | Yes | High | Implemented |
| TE-03 | `TasksExecutionPage.tsx` | `Execution: active/paused` | Ambiguous noun | `Automatic handling: Active/Paused` | Yes | Medium | Implemented |
| TE-04 | `TasksExecutionPage.tsx` | `Trigger Scan` | Technical action name; unclear what it does | `Check for New Tasks` | Yes | High | Implemented |
| TE-05 | `TasksExecutionPage.tsx` | `Autonomous execution is paused for this store... New scans will return skipped_paused.` | Exposes internal status enum `skipped_paused` | `Automatic task handling is paused for this store... New checks will be skipped until resumed.` | Yes | High | Implemented |
| TE-06 | `TasksExecutionPage.tsx` | Scan message: `Scan {status}: {n} enqueued, {m} deduplicated.` | "enqueued" and "deduplicated" are backend queue terms | `Check complete: {n} new task(s) added ({m} already in progress).` | Yes | High | Implemented |
| TE-07 | `TasksExecutionPage.tsx` | Tabs: `Execution Jobs`, `Operational Tasks`, `Service Tickets`, `Notifications` | Mixes technical and business terms | `Task Progress`, `Store Tasks`, `Maintenance & Issue Requests`, `Alerts` | Yes | High | Implemented |
| TE-08 | `TasksExecutionPage.tsx` | Job card: `{job.activity_code} ({job.classification})` | Unexplained code + single letter `(A)` / `(H)` | Keep readable description (e.g., `Task Follow-up (Automatic)`), move raw ID/evidence JSON inside `<details>` | Yes | High | Implemented |
| TE-09 | `TasksExecutionPage.tsx` | `reconciliation_required` buttons: `Confirm Completed` / `Mark Failed` + modal `Submit Reconciliation` | "Reconciliation" is unclear | Keep `Confirm Completed` / `Mark Failed`, change modal title/button to `Confirm Task Outcome` / `Save Outcome` | Yes | High | Implemented |
| TE-10 | `TasksExecutionPage.tsx` | `No simulated notifications sent yet.` | Exposes "simulated" | `No store alerts sent yet.` | Yes | Medium | Implemented |
| TE-11 | `TasksExecutionPage.tsx` | `escalation_cooldown_active` raw error codes | Raw snake_case error code shown directly | Leave backend string intact if unknown, format common known values or label nicely | Yes | Medium | Remaining (Phase 2) |

### 3.6 Monitoring (`MonitoringPage.tsx`)

| ID | Component | Existing Wording | Why It May Confuse Managers | Recommended Replacement | Presentational Only? | Priority | Status |
|---|---|---|---|---|---|---|---|
| MN-01 | `MonitoringPage.tsx` | `Proactive Monitoring` | Technical buzzword | `Automatic Store Monitoring` | Yes | High | Implemented |
| MN-02 | `MonitoringPage.tsx` | `Findings for MON-01, 05, 07, 09, and 10 with evidence and lifecycle actions.` | Exposes internal codes and "lifecycle actions" | `Review store issues detected automatically and mark them as acknowledged, resolved, or dismissed.` | Yes | High | Implemented |
| MN-03 | `MonitoringPage.tsx` | `Run Monitoring Scan` | Slightly technical | `Check Store Now` | Yes | High | Implemented |
| MN-04 | `MonitoringPage.tsx` | `Evidence` raw JSON block | Intimidating JSON for store managers | Put raw JSON inside a collapsible `<details>` labeled `Technical details` (or `View supporting details`) | Yes | High | Implemented |
| MN-05 | `MonitoringPage.tsx` | `No findings` / `No monitoring findings match the selected filter.` | Consistent with Store Issues terminology | `No store issues` / `No store issues match the selected filter.` | Yes | Medium | Implemented |
| MN-06 | `MonitoringPage.tsx` | `Select a finding to inspect evidence and take action.` | Minor jargon | `Select an issue to review details and take action.` | Yes | Medium | Implemented |
| MN-07 | `MonitoringPage.tsx` | Prominent `{finding.activity_id}` badge on cards & detail pane | Internal code shown first | Move `activity_id` to subtle secondary metadata or `Technical details` | Yes | High | Implemented |

### 3.7 Activity Builder (`ActivityBuilderPage.tsx` & `TriggerManagementPanel.tsx`)

| ID | Component | Existing Wording | Why It May Confuse Managers | Recommended Replacement | Presentational Only? | Priority | Status |
|---|---|---|---|---|---|---|---|
| AB-01 | `ActivityBuilderPage.tsx` | `Compose, validate, and publish store workflows from approved capabilities.` | "Compose" and "capabilities" are dev terms | `Create, check, and activate automated store routines from approved actions.` | Yes | Medium | Implemented |
| AB-02 | `ActivityBuilderPage.tsx` | `Natural-Language Activity Builder` | Technical AI terminology | `Describe a Routine in Plain English` | Yes | Medium | Implemented |
| AB-03 | `ActivityBuilderPage.tsx` | `Capabilities` palette / `capability_source` / `risk:` | Dev terminology | `Available Actions` (keep search & `Add` button accessible); show readable tags | Yes | High | Implemented |
| AB-04 | `ActivityBuilderPage.tsx` | `Key:` input (e.g., `custom_store_workflow`) | Internal identifier without explanation | `Routine ID:` (keep `aria-label="Key:"` or update test) | Yes | Medium | Remaining (Phase 2 — careful with test selectors) |
| AB-05 | `ActivityBuilderPage.tsx` | `Condition Expression` / `1 == 1` | Coding syntax exposed | Keep functional input, add helper text like `Only run the next step when this condition is true.` | Yes | Low | Remaining (Phase 2) |
| AB-06 | `ActivityBuilderPage.tsx` | `Fail Fast` / `Continue on Error` / `Fallback Step` | Slightly technical | Add concise readable labels: `Stop on error`, `Continue on error`, `Switch to backup step` | Yes | Low | Implemented |
| AB-07 | `TriggerManagementPanel.tsx` | `Activity Definition ID` (UUID input) | Managers cannot know raw database UUIDs | Add clear helper text (`Internal ID — ask an Administrator if unsure`) | Yes | High | Remaining (Phase 2 — needs backend dropdown endpoint for full fix) |
| AB-08 | `TriggerManagementPanel.tsx` | `Cron Expression` (`0 6 * * *`) & `Clock Mode` (`Simulated` / `Wall UTC`) | Cron syntax & clock mode jargon | Add plain-language helper hint (e.g., `e.g., 0 6 * * * runs daily at 06:00`) and label options clearly | Yes | Medium | Partially implemented (Clock Mode relabeled; Cron helper remaining) |
| AB-09 | `TriggerManagementPanel.tsx` | `Event Filter (JSON)` | Requires manual JSON editing | Add subtle note (`Optional JSON filter for advanced users`) | Yes | Low | Implemented |

### 3.8 Audit Logs (`AuditLogsPage.tsx`)

| ID | Component | Existing Wording | Why It May Confuse Managers | Recommended Replacement | Presentational Only? | Priority | Status |
|---|---|---|---|---|---|---|---|
| AL-01 | `AuditLogsPage.tsx` | `Organization-wide audit trail across all events and stores.` / `Store-policy-permitted audit events for your assigned store.` | "Store-policy-permitted" is bureaucratic jargon | `Record of all system and user activity across your stores.` / `Record of recent activity for your store.` | Yes | High | Implemented |
| AL-02 | `AuditLogsPage.tsx` | Table headers: `Event Type`, `Actor Role`, `Scope` | Technical schema column names | `Activity`, `Performed By`, `Access` (keeping raw event type searchable/visible) | Yes | Medium | Implemented |
| AL-03 | `AuditLogsPage.tsx` | Raw `event_type` values (`auth.login_success`) | Developer event keys | Keep original value visible for Admin/traceability (and tested), format subtitle or keep readable | Yes | Low | Remaining (Phase 2 — optional friendly mapping while retaining code) |
| AL-04 | `AuditLogsPage.tsx` | Raw `visibility_scope` (`store_policy_permitted`) | Internal enum string | Map `store_policy_permitted` → `Store access`, `admin_only` → `Admin only` (fallback to raw value) | Yes | Medium | Implemented |

### 3.9 MCP Governance & User Management (Admin-Only)

| ID | Component | Existing Wording | Why It May Confuse Managers | Recommended Replacement | Presentational Only? | Priority | Status |
|---|---|---|---|---|---|---|---|
| AD-01 | `McpGovernancePage.tsx` | `Register Streamable HTTP MCP servers, discover tools, and govern approvals/activation.` | Very dense technical copy even for admins | `Connect external MCP servers, review available actions, and control which ones are approved for store use.` | Yes | Low | Implemented |
| AD-02 | `McpGovernancePage.tsx` | `Sync Config` | Concise, slightly vague | Keep `Sync Config` (tested) with tooltip/context in page subtitle | Yes | Low | Deferred (admin-only & clear enough) |
| AD-03 | `UserManagementPage.tsx` | `Provision Manager accounts and manage active organization users.` | "Provision" is IT jargon | `Add new store manager accounts and manage who has access.` | Yes | Medium | Implemented |
| AD-04 | `UserManagementPage.tsx` | `No organization users returned.` | Developer phrasing ("returned") | `No user accounts found.` | Yes | Low | Implemented |

---

## 4. Remaining Issues Not Solvable by Frontend Language Changes Alone

These items should be addressed in a later phase (Phase 2) if prioritized:

1. **Human-readable Activity Builder Trigger selection (`TriggerManagementPanel.tsx`)**: Replacing the free-text `Activity Definition ID` UUID input with a searchable dropdown requires a backend endpoint listing available activity definitions.
2. **Human-readable Proposal / Approval summaries (`ApprovalsPage.tsx`, `CopilotPage.tsx`)**: Backend payloads currently send generic `target_type`, `target_id`, and `payload_json`. Adding structured human-readable summary fields on the backend would allow replacing collapsible JSON details completely.
3. **Human-readable Execution error codes (`TasksExecutionPage.tsx`)**: Error summaries like `escalation_cooldown_active` originate directly from the backend job processor.
4. **Friendly Cron Schedule Picker (`TriggerManagementPanel.tsx`)**: Replacing raw cron syntax with day/time controls is a small feature enhancement (out of scope for Phase 1 language-only improvements).
5. **Friendly Event Type Mapping (`AuditLogsPage.tsx`)**: Full plain-English mapping of all audit event types with expandable raw event details.

---

## 5. Verification Results (Phase 1B)

- **Frontend Tests (`npm --prefix frontend test`)**: Passed — 8/8 test files, 29/29 tests passing.
- **Production Build (`npm --prefix frontend run build`)**: Passed — `tsc -b && vite build` succeeded cleanly with 0 errors (`dist/assets/index-B9YTqhdK.js`, 431.07 kB).
- **Functional Scope**: No backend logic, database schema, API contract, enum, internal activity ID, or approval lifecycle changes were made.
- **Git**: No commits or pushes performed.
