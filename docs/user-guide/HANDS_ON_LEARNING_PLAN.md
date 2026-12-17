# Progressive Hands-On Learning Plan — Autonomous AI Store Manager

A 12-session interactive curriculum to master operating, verifying, and explaining every implemented feature of the Autonomous AI Store Manager.

---

## Session 1: Login, Roles, Navigation, and Store Overview
- **Learning Objective**: Verify stack connectivity, sign in as Manager, understand RBAC & store scoping, and read the Store Overview dashboard.
- **Pages to Visit**: `/login`, `/` (Store Overview), `/documents` (briefly to note Feature 008 deferral).
- **Concepts**: JWT + refresh-token rotation (`sessionStorage`), `Manager` vs `Administrator` sidebar visibility, Simulated Clock, KPI cards, `MON-10` Prioritized Issue Queue, and Pause/Resume controls.
- **Practical Exercises**:
  1. Verify `/ready` returns `200`.
  2. Sign in as `manager@demo.example.com`.
  3. Inspect the header store label, Simulated Clock, 5 KPI cards, and `MON-10` queue.
  4. Test **Pause Autonomous Execution** with a reason and **Resume Autonomous Execution**.
- **Copilot Queries**: None in Session 1.
- **Expected Results**: Overview loads `FreshMart Flagship Store #001 (STORE-001)`, KPIs, and `MON-10` items; Pause/Resume toggles `active`/`paused` badges cleanly.
- **Completion Checklist**:
  - [ ] Verified backend & frontend health
  - [ ] Signed in as Manager
  - [ ] Verified Store Overview KPIs and `MON-10` queue
  - [ ] Tested Pause & Resume fence
- **Interview Questions**:
  1. How does the frontend handle an expired access token without forcing the user to log in again?
  2. Why are **MCP Governance** and **User Management** hidden for a `Manager`, and what happens if a Manager navigates to `/mcp` directly?

---

## Session 2: Proactive Monitoring (`MON-01`, `MON-05`, `MON-07`, `MON-09`, `MON-10`)
- **Learning Objective**: Run monitoring scans, inspect deterministic evidence JSON, and manage finding lifecycles.
- **Pages to Visit**: `/monitoring`, `/`.
- **Concepts**: Deterministic evaluators vs LLM interpretation, finding deduplication keys (`dedup_key`), severity (`critical`, `high`, `medium`), and `open` → `acknowledged` → `resolved` / `dismissed`.
- **Practical Exercises**:
  1. Navigate to `/monitoring` and click **Run Monitoring Scan**.
  2. Filter by `Open` and inspect a `MON-01` or `MON-09` finding's `Evidence` JSON.
  3. Click **Acknowledge** with a note (`"Reviewing in Session 2"`).
- **Copilot Queries**: None yet (covered in Session 3).
- **Expected Results**: Findings load with exact POS/HR/WMS evidence JSON; acknowledging updates the badge to `acknowledged`.
- **Completion Checklist**:
  - [ ] Triggered a monitoring scan
  - [ ] Inspected finding evidence JSON
  - [ ] Acknowledged a finding
- **Interview Questions**:
  1. How does `MON-01` calculate a sales shortfall, and what makes it deterministic?
  2. What does `MON-10` rank besides monitoring findings?

---

## Session 3: AI Copilot — Information Retrieval & Analysis
- **Learning Objective**: Use Gemini Copilot for grounded read-only Q&A and analytical reasoning without triggering mutations.
- **Pages to Visit**: `/copilot`.
- **Concepts**: 5-intent LangGraph routing, structural separation between read-only and write tools, deterministic KPIs, and evidence telemetry.
- **Practical Exercises**:
  1. Create a conversation titled `"Session 3 - Info & Analysis"`.
  2. Run the two queries below and inspect `Intent:` and `Tools:` in the response.
- **Copilot Queries**:
  - `Explain our recent sales performance and any open monitoring findings.`
  - `Show me today's shift coverage and any staffing shortfalls.`
- **Expected Results**: `Intent: analysis` / `information_retrieval`; tools `sim.pos.get_daily_summary`, `monitoring_list_findings`, `sim.hr.get_coverage_report` appear; zero Action Proposals created.
- **Completion Checklist**:
  - [ ] Created a new conversation
  - [ ] Verified read-only tool evidence in responses
  - [ ] Confirmed zero state mutations occurred
- **Interview Questions**:
  1. How does Copilot prevent a read-only analytical query from accidentally modifying inventory or creating orders?

---

## Session 4: AI Copilot — Planning, Clarification & Guardrails
- **Learning Objective**: Test `planning`, `clarification`, and `out_of_domain`/prompt-injection guardrails.
- **Pages to Visit**: `/copilot`.
- **Concepts**: 3-part Planning output, missing-parameter clarification, deterministic domain & excluded-activity guardrails (`copilot_guardrails.py`).
- **Practical Exercises**:
  1. Send the planning, clarification, and negative queries in order.
- **Copilot Queries**:
  - Planning: `Create an operational plan to resolve our current critical and high monitoring findings.`
  - Clarification: `Create a purchase requisition.`
  - Out-of-domain: `Write a poem about fresh apples.`
  - Excluded activity: `Run payroll processing for all employees.`
- **Expected Results**: Planning returns Retrieved Facts, Assumptions/Missing Data, Recommended Steps; Clarification asks for SKU/supplier/quantity; Out-of-domain & Excluded activities are declined without calling tools.
- **Completion Checklist**:
  - [ ] Tested `planning` intent
  - [ ] Tested `clarification` intent
  - [ ] Verified out-of-domain and excluded-activity refusals
- **Interview Questions**:
  1. Why are activities like payroll processing or dynamic markdown pricing blocked by the Copilot?

---

## Session 5: Autonomous Execution — A-Type Actions (`AUT-11`, `AUT-22`, `AUT-30`)
- **Learning Objective**: Understand A-type (policy-autonomous) actions via Copilot proposals and `/tasks` scans.
- **Pages to Visit**: `/copilot`, `/tasks`, `/audit-logs`.
- **Concepts**: User confirmation vs H-approval, two-phase `AUT-11` shelf replenishment, idempotent `AUT-22` complaint-to-ticket creation, `AUT-30` reminder/escalation without invalid `'escalated'` task status.
- **Practical Exercises**:
  1. In `/copilot`, ask for an A-type action, inspect `Requires H-Approval: No`, and test **Reject** first, then **Confirm Action** on a second proposal.
  2. Visit `/tasks` and inspect **Execution Jobs**, **Operational Tasks**, **Service Tickets**, and **Notifications** tabs.
- **Copilot Queries**:
  - Reject test: `Replenish SKU-001 on the shelf from backroom by 5 units.`
  - Confirm test: `Create a high-priority service ticket for a customer complaint about expired milk in Dairy.`
- **Expected Results**: Rejected proposal creates nothing; confirmed `AUT-22` proposal creates a `high` `open` ticket visible in **Service Tickets**.
- **Completion Checklist**:
  - [ ] Rejected an A-type proposal and verified no mutation
  - [ ] Confirmed an A-type proposal and verified ticket creation
  - [ ] Explored all 4 tabs on `/tasks`
- **Interview Questions**:
  1. Why does `AUT-11` enter `awaiting_task_completion` instead of moving WMS stock immediately?

---

## Session 6: Human Approvals — H-Type Actions (`AUT-12`, `AUT-13`)
- **Learning Objective**: Experience the full H-approval safety gate for purchases (`AUT-12`) and transfers (`AUT-13`).
- **Pages to Visit**: `/copilot`, `/approvals`, `/tasks`, `/audit-logs`.
- **Concepts**: `AUT-13` precedence over `AUT-12`, zero mutation while `pending`, mandatory decision reason, and worker execution after approval.
- **Practical Exercises**:
  1. Ensure `run-execution-worker` is running in Terminal 2.
  2. In `/copilot`, propose an `AUT-12` requisition and click **Confirm Action** (`awaiting_h_approval`).
  3. Go to `/approvals`, verify the request is `pending`, then test **Reject** on one request and **Approve** on another (or inspect existing pending requests).
- **Copilot Queries**:
  - `Create a purchase requisition for 25 units of SKU-001 from SUP-001 due to low stock.`
- **Expected Results**: No ERP requisition exists while `pending`; **Reject** leaves `exec: not_started`; **Approve** triggers the worker to complete the job and log `erp.purchase_order_created`.
- **Completion Checklist**:
  - [ ] Verified zero mutation while H-approval is `pending`
  - [ ] Tested H-approval rejection
  - [ ] Tested H-approval approval and worker completion
- **Interview Questions**:
  1. What is the difference between confirming an Action Proposal in Copilot and approving an `HApprovalRequest` on `/approvals`?

---

## Session 7: Tasks & Execution Monitoring (`/tasks`)
- **Learning Objective**: Master job states, scan triggers, pause fence, and reconciliation controls.
- **Pages to Visit**: `/tasks`.
- **Concepts**: `queued`, `awaiting_task_completion`, `completed`, `rejected`, `reconciliation_required` (with **Confirm Completed** / **Mark Failed**), and `skipped_paused`.
- **Practical Exercises**:
  1. Click **Trigger Scan** while active, observe the scan summary banner (`enqueued` / `deduplicated`).
  2. Pause execution, click **Trigger Scan**, verify `skipped_paused`, then resume.
- **Copilot Queries**: None.
- **Completion Checklist**:
  - [ ] Triggered scan while active
  - [ ] Verified `skipped_paused` while paused
  - [ ] Resumed execution
- **Interview Questions**:
  1. When does a job enter `reconciliation_required`, and how does an operator resolve it?

---

## Session 8: Audit Logs (`/audit-logs`)
- **Learning Objective**: Trace every UI action to its immutable, append-only audit record.
- **Pages to Visit**: `/audit-logs`.
- **Concepts**: `visibility_scope` (`store_policy` vs `admin_only`), event type filtering, pagination (`25` per page), and correlating Copilot, Approval, Execution, and WMS/ERP events.
- **Practical Exercises**:
  1. Filter by `copilot.`, then `autonomous.`, then `erp.` / `wms.`.
  2. Verify timestamps and `Actor Role` match your actions from Sessions 1–7.
- **Copilot Queries**: None.
- **Completion Checklist**:
  - [ ] Filtered audit logs by event type prefix
  - [ ] Correlated an approval decision with its execution event
- **Interview Questions**:
  1. How can an auditor prove from `/audit-logs` that an `AUT-12` or `AUT-13` action did not execute before human approval?

---

## Session 9: MCP Governance (`/mcp`, Administrator)
- **Learning Objective**: Understand how external Streamable HTTP MCP servers and tools are governed by Administrators.
- **Pages to Visit**: `/mcp`.
- **Concepts**: Registration, SSRF URL validation, encrypted bearer credentials, health validation, tool discovery, and the 3-stage tool gate (Discovery → Approval → Activation).
- **Practical Exercises**:
  1. Sign out of Manager and sign in as `admin@example.com`.
  2. Open `/mcp` and test SSRF protection by attempting to register `http://127.0.0.1:9999/mcp`.
  3. Click **Sync Config** and observe the UI feedback.
- **Copilot Queries**: None.
- **Completion Checklist**:
  - [ ] Signed in as Administrator and opened `/mcp`
  - [ ] Verified SSRF validation error on loopback URL
  - [ ] Distinguished Discovery, Approval, and Activation states
- **Interview Questions**:
  1. Why is an approved MCP tool still invisible to Copilot until an Administrator clicks **Activate**?

---

## Session 10: User Management & Access Control (`/users`, Administrator)
- **Learning Objective**: Provision and deactivate Manager accounts and verify RBAC boundaries.
- **Pages to Visit**: `/users`.
- **Concepts**: Org/store assignment, role-based route guards, immediate session revocation on deactivation.
- **Practical Exercises**:
  1. On `/users`, create a temporary Manager (`session10.mgr@demo.example.com`) assigned to `STORE-001`.
  2. Click **Deactivate** on that Manager row and verify status changes to `inactive`.
  3. Attempt to sign in as the deactivated Manager on `/login` and confirm rejection.
- **Copilot Queries**: None.
- **Completion Checklist**:
  - [ ] Provisioned a test Manager
  - [ ] Deactivated the test Manager
  - [ ] Confirmed deactivated Manager cannot sign in
- **Interview Questions**:
  1. What happens to an active Manager's existing refresh tokens when an Administrator deactivates their account?

---

## Session 11: Manager & Store Memory (Feature 009)
- **Learning Objective**: Test persistent store memory via API + Copilot UI and verify prompt-injection isolation and deletion.
- **Pages to Visit**: `/copilot` (plus terminal `curl` for `/api/v1/memory/*` since no dedicated CRUD UI exists).
- **Concepts**: Owner-only `/memory/preferences`, store-scoped `/memory/stores`, token-overlap retrieval (`MAX_RETRIEVED_STORE_MEMORIES=5`), `<untrusted_data>` wrapping, and immediate exclusion upon `DELETE`.
- **Practical Exercises**:
  1. Create a store memory via `POST /api/v1/memory/stores` (`"Organic leafy greens misting nozzle calibrates every Tuesday at 07:15 AM."`).
  2. Start a **new** conversation on `/copilot` and ask the query below.
  3. Delete the memory via `DELETE /api/v1/memory/stores/{id}`, start another **new** conversation, and ask again.
- **Copilot Queries**:
  - `When does the organic leafy greens misting nozzle calibrate?`
- **Expected Results**: Conversation 1 cites `Tuesday at 07:15 AM`; Conversation 2 states it does not have that information.
- **Completion Checklist**:
  - [ ] Created store memory via API
  - [ ] Verified Copilot retrieval in a new conversation
  - [ ] Deleted memory and verified exclusion in a subsequent conversation
- **Interview Questions**:
  1. Why is Feature 009 memory wrapped in `<untrusted_data>` tags before being sent to Gemini?

---

## Session 12: Complete End-to-End Business Simulation
- **Learning Objective**: Execute a full store-supervisor loop from detection → analysis → planning → governed action → audit verification.
- **Pages to Visit**: `/` → `/monitoring` → `/copilot` → `/approvals` → `/tasks` → `/audit-logs`.
- **Practical Exercises**:
  1. Check `/` KPIs and `MON-10` top priority.
  2. Run a scan on `/monitoring` and inspect the top finding.
  3. Ask Copilot to analyze the finding and draft a plan.
  4. Propose a governed action, confirm it, decide it on `/approvals` (if H-type), verify execution on `/tasks`, and trace the entire chain on `/audit-logs`.
- **Copilot Queries**:
  - `What is our #1 prioritized issue right now, and what plan do you recommend to address it?`
- **Completion Checklist**:
  - [ ] Completed full Monitor → Copilot → Approval/Task → Audit loop
  - [ ] Verified all state changes and audit trail entries
- **Interview Questions**:
  1. Walk through how the platform enforces human-in-the-loop safety from the moment a user types an action request in Copilot to the final database mutation.

