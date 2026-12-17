# Frontend QA & E2E Testing — Bug Tracker

Living bug sheet recording defects discovered during hands-on frontend testing of the Autonomous AI Store Manager.

---

## Summary Table

| Bug ID | Severity | Component | Summary | Status |
|---|---|---|---|---|
| **BUG-001** | High | Backend / Copilot (`copilot_service.py`) | `TypeError: Object of type date is not JSON serializable` when saving `evidence_json` after calling `sim.hr.get_coverage_report` | Verified |
| **BUG-002** | Medium | Frontend / Copilot (`CopilotPage.tsx`) | Assistant response can appear above the user's query instead of after it (message ordering / timestamp tie) | Verified |
| **UX-001** | Enhancement | Frontend / Copilot (`CopilotPage.tsx`) | No optimistic user message or loading/thinking indicator while waiting for LLM response | Verified |
| **UX-002** | Enhancement | Frontend + Backend / Copilot | Responses are returned all at once instead of streaming (SSE / token streaming) | Deferred (Limitation) |
| **UX-003** | Enhancement | Frontend / Copilot (`CopilotPage.tsx`) | Assistant Markdown responses render as raw text (`whitespace-pre-wrap`) instead of formatted Markdown | Verified |
| **BUG-003** | Medium | Backend / Copilot (`copilot_tool_executor.py`) | Confirming `sim.aut_22.create_ticket` proposal enters `reconciliation_required` and reconciles to `failed` (`verified_not_committed`) | Verified |
| **BUG-004** | Medium | Frontend / Copilot (`CopilotPage.tsx`) | Action Proposal cards render in a separate block below all messages instead of inline under their originating turn | Verified |
| **BUG-005** | Low | Frontend / Copilot (`CopilotPage.tsx`) | Action Proposal card header renders blank after `Action Proposal:` (`prop.tool_name` missing/mismatched) | Verified |
| **BUG-006** | High | Backend / Copilot (`copilot_tool_executor.py`) | Confirming H-type `sim.aut_12.create_requisition` proposal crashes with `KeyError: 'sku_id'` in `prepare_h_action` | Verified |
| **BUG-007** | Low | Frontend / Audit Logs (`AuditLogsPage.tsx`) | `TIMESTAMP` column renders empty because UI reads `log.created_at` instead of `occurred_at` | Verified |
| **BUG-008** | Low | Backend / Audit Logs (`audit_service.py`) | `event_type` filter uses exact equality (`==`) so partial/prefix searches like `auto` return 0 results | Verified |
| **BUG-009** | Low | Frontend / Navigation (`Sidebar.tsx`, `App.tsx`, `DocumentsPage.tsx`) | Remove **Documents** (`/documents`) sidebar item and placeholder page while Feature 008 (RAG) is not implemented | Verified |
| **BUG-010** | High | Backend / Copilot (`copilot_tool_executor.py`) | `sim.aut_30.escalate_task` confirmation fails verification (`task.status != "escalated"`) while mutating `escalation_level` | Open |
| **BUG-011** | Medium | Backend / Copilot (`copilot_graph.py`) | Multi-intent query routes straight to `action` without executing read tools and guesses invalid supplier code `SUP-01` | Open |

---

## Detailed Bug Reports

### BUG-001 — `TypeError: Object of type date is not JSON serializable` in Copilot `evidence_json`
- **Discovered**: 2026-12-18 (Session 3, Step 3.2)
- **Severity**: High (HTTP `500` on valid user query)
- **Endpoint**: `POST /api/v1/copilot/conversations/{conversation_id}/messages`
- **Code Locations**:
  - `backend/src/app/services/copilot_service.py:431` (`self._conv_repo.add_message(...)`)
  - `backend/src/app/repositories/conversation_repository.py:92` (`db.flush()`)
  - `backend/src/app/services/copilot_tool_catalog.py` (`sim.hr.get_coverage_report` / `copilot_graph.py` evidence dict)
- **Steps to Reproduce**:
  1. Open **AI Copilot** (`/copilot`) and create/select a conversation.
  2. Send query: `"Show me today's shift coverage and which open issues I should prioritize first."`
- **Actual Result**:
  - Frontend receives `500 Internal Server Error` (`INTERNAL_SERVER_ERROR`: `"An unexpected internal error occurred."`).
  - Backend raises `TypeError: Object of type date is not JSON serializable` when `psycopg` serializes `evidence_json` for `JSONB`.
- **Expected Result**:
  - Assistant message and `evidence_json` should persist cleanly and return HTTP `200` with shift coverage details.
- **Root Cause**:
  - `sim.hr.get_coverage_report` (or KPI/evidence output) includes a raw Python `datetime.date` object inside the `evidence` dictionary, which `psycopg`'s default `json.dumps()` cannot serialize.
- **Files Changed**:
  - `backend/src/app/services/copilot_service.py` (`_normalize_json_value`)
- **Fix Implemented**:
  - Added recursive `_normalize_json_value` helper (converting `date`/`datetime` to `.isoformat()`, `Decimal`/`UUID` to `str`) and applied it to `evidence_json`, `validated_arguments_json`, and `verification_evidence_json` before JSONB persistence.
- **Regression Test**: `test_bug001_date_evidence_json_serializable_on_hr_coverage` in `backend/tests/integration/test_copilot_actions_and_h_approval.py` (**PASS**).
- **Status**: Verified

---

### BUG-002 — Copilot Assistant Response Shown Above User Query
- **Discovered**: 2026-12-18 (Session 4, Step 4.1)
- **Severity**: Medium (UI message ordering confusion)
- **Component**: `frontend/src/pages/CopilotPage.tsx` & `backend/src/app/repositories/conversation_repository.py`
- **Actual Result**: After sending a message, the assistant response can render above the user's query in the thread.
- **Expected Result**: User query appears first (right-aligned), followed immediately below by the assistant response (left-aligned).
- **Root Cause**: `ConversationRepository.list_messages` ordered only by `created_at DESC` without a role/id tie-breaker; `user_msg` and `assistant_msg` created in the same PostgreSQL transaction share `CURRENT_TIMESTAMP`, allowing `assistant` to sort before `user`.
- **Files Changed**:
  - `backend/src/app/repositories/conversation_repository.py`
  - `frontend/src/pages/CopilotPage.tsx`
- **Fix Implemented**: Added deterministic `(created_at, role, id)` tie-breaking in `ConversationRepository.list_messages` (ensuring `user` precedes `assistant` on equal `created_at`) and client-side deterministic sorting in `CopilotPage.tsx`.
- **Regression Tests**: `test_conversation_messages_ordered_user_before_assistant_on_equal_timestamp` (`backend/tests/integration/test_copilot_intents.py`) and `orders equal-timestamp messages user-before-assistant and renders proposals inline` (`frontend/tests/copilot-and-approvals.test.tsx`) — both **PASS**.
- **Status**: Verified

---

### UX-001 — Missing Loading / Thinking Indicator in Copilot Chat
- **Discovered**: 2026-12-18 (Session 4, Step 4.1)
- **Severity**: Enhancement
- **Component**: `frontend/src/pages/CopilotPage.tsx` (`sendMutation.isPending`)
- **Actual Result**: Only the **Send** button disables while waiting; the user's submitted message doesn't appear until the full request finishes, and there is no "Thinking..." indicator.
- **Files Changed**: `frontend/src/pages/CopilotPage.tsx`
- **Fix Implemented**: Added `pendingTurn` optimistic user message state, `"Copilot is thinking..."` status bubble (`Loader2` spinner), automatic scroll-to-bottom, deduplicated query invalidation on success, and input restoration + `ErrorBanner` on failure.
- **Regression Test**: `renders optimistic user message, thinking indicator, and safe Markdown (UX-001, UX-003)` in `frontend/tests/copilot-and-approvals.test.tsx` (**PASS**).
- **Status**: Verified

---

### UX-002 — Copilot Response Streaming (SSE)
- **Discovered**: 2026-12-18 (Session 4, Step 4.1)
- **Severity**: Enhancement
- **Component**: `backend/src/app/api/v1/copilot.py`, `copilot_graph.py`, `frontend/src/pages/CopilotPage.tsx`
- **Actual Result**: `POST /api/v1/copilot/conversations/{id}/messages` blocks until the entire LangGraph + Gemini turn finishes and returns the full text at once.
- **Investigation & Limitation**:
  - `LLMProvider` (`base.py`), `GeminiLLMProvider` (`gemini.py`), `MockLLMProvider`, `CopilotGraph` (`self._graph.invoke`), and `CopilotService.submit_message` are all synchronous and persist `user_msg`, `ActionProposal`, `assistant_msg`, and `AuditLog` in a single SQLAlchemy `Session` transaction after tool-calling finishes.
  - Genuine token streaming requires refactoring the LLM adapter, LangGraph execution, and persistence/cancellation lifecycle to async/streaming; simulating streaming by chunking a completed response is explicitly avoided.
  - **Smallest Reliable Future Path**: Add `stream_text()` to `LLMProvider` (using `google-genai` `generate_content_stream`), expose an additive `POST /api/v1/copilot/conversations/{id}/messages/stream` SSE endpoint (consumed via `fetch` + `ReadableStream` so `Authorization: Bearer` headers work), and persist `assistant_msg` + `AuditLog` on stream completion while keeping `POST .../messages` unchanged.
- **Mitigation**: `UX-001` (optimistic user message + `"Copilot is thinking..."` indicator) provides immediate feedback while waiting for the response.
- **Status**: Deferred (Limitation)

---

### UX-003 — Raw Markdown Displayed Instead of Formatted Markdown
- **Discovered**: 2026-12-18 (Session 4, Step 4.1)
- **Severity**: Enhancement
- **Component**: `frontend/src/pages/CopilotPage.tsx` (line 194: `<p className="whitespace-pre-wrap">{msg.content}</p>`)
- **Actual Result**: Gemini's Markdown formatting (`**bold**`, `# headings`, `- bullets`) renders as raw plain text.
- **Files Changed**:
  - `frontend/src/components/common/SafeMarkdown.tsx`
  - `frontend/src/pages/CopilotPage.tsx`
- **Fix Implemented**: Implemented zero-dependency React-element `SafeMarkdown` component supporting headings, bold, italic, ordered/unordered lists, inline code, fenced code blocks, and safe `http://`/`https://` links without `dangerouslySetInnerHTML` (neutralizing `<script>` and `javascript:` links).
- **Regression Test**: `renders optimistic user message, thinking indicator, and safe Markdown (UX-001, UX-003)` in `frontend/tests/copilot-and-approvals.test.tsx` (**PASS**).
- **Status**: Verified

---

### BUG-003 — `sim.aut_22.create_ticket` Proposal Fails Verification (`reconciliation_required` → `failed`)
- **Discovered**: 2026-12-18 (Session 5, Step 5.2)
- **Severity**: Medium (A-type Copilot proposal fails to persist `ServiceTicket`)
- **Component**: `backend/src/app/services/copilot_tool_executor.py` (`sim.aut_22.create_ticket`) & `copilot_tool_catalog.py`
- **Steps to Reproduce**:
  1. In `/copilot`, send: `"Create a high-priority service ticket for a customer complaint about expired milk in Dairy."`
  2. Click **Confirm Action** on the `sim.aut_22.create_ticket` proposal.
  3. Click **Reconcile Outcome**.
- **Actual Result**:
  - Confirming transitions the proposal to `reconciliation_required`.
  - Clicking **Reconcile Outcome** transitions it to `failed` (`verified_not_committed`), meaning the `ServiceTicket` was not committed.
- **Expected Result**:
  - Confirming should persist the `ServiceTicket` and transition the proposal to `completed` / `executed`.
- **Root Cause**:
  - `copilot_tool_catalog.py` exposed `parameters_schema={"type": "object"}` with no properties, so LLM-drafted arguments (e.g., `summary` instead of `title`, or uppercase `HIGH`) could raise `KeyError`/`ValueError` in `execute_non_h_action`, triggering `except Exception` -> `reconciliation_required`; additionally `reconcile_proposal` did not handle `sim.aut_22.create_ticket`.
- **Files Changed**:
  - `backend/src/app/services/copilot_tool_catalog.py`
  - `backend/src/app/services/copilot_tool_executor.py`
  - `backend/src/app/services/copilot_service.py`
- **Fix Implemented**:
  - Documented `sim.aut_22.create_ticket` properties, added `validate_and_normalize_proposal_args` (normalizing `title`/`summary`, lowercase `priority`, `assigned_queue`, `sla_hours`), and added `sim.aut_22.create_ticket` `ServiceTicket` verification to `reconcile_proposal`.
- **Regression Test**: `test_bug003_aut22_create_ticket_normalizes_summary_and_reconciles` in `backend/tests/integration/test_copilot_actions_and_h_approval.py` (**PASS**).
- **Status**: Verified

---

### BUG-004 — Action Proposal Cards Rendered Below All Messages Instead of Inline
- **Discovered**: 2026-12-18 (Session 5)
- **Severity**: Medium (Confusing chat timeline)
- **Component**: `frontend/src/pages/CopilotPage.tsx` (lines 180–280)
- **Actual Result**: All `messages` are rendered first, and all `proposals` are rendered in a separate list at the bottom of the thread, placing older proposals below newer user queries.
- **Root Cause**: `CopilotPage.tsx` rendered all `messages` first and all `proposals` in a separate loop at the bottom instead of linking `msg.action_proposal_id`.
- **Files Changed**: `frontend/src/pages/CopilotPage.tsx`
- **Fix Implemented**: Mapped `proposals` by ID and rendered each linked `ActionProposal` card inline immediately beneath its originating assistant message (`msg.action_proposal_id`), with any unlinked fallback proposals sorted by `created_at` at the end.
- **Regression Test**: `orders equal-timestamp messages user-before-assistant and renders proposals inline` in `frontend/tests/copilot-and-approvals.test.tsx` (**PASS**).
- **Status**: Verified

---

### BUG-005 — Blank Tool Name in Action Proposal Card Header
- **Discovered**: 2026-12-18 (Session 5)
- **Severity**: Low (Missing label in UI)
- **Component**: `frontend/src/pages/CopilotPage.tsx` (line 225: `Action Proposal: {prop.tool_name}`)
- **Actual Result**: Card header displays `Action Proposal:` with nothing after the colon.
- **Expected Result**: Should display the tool identifier (e.g., `Action Proposal: sim.aut_11.replenish_shelf`).
- **Root Cause**: Backend `ActionProposalOut` exposes `tool_identifier` (and `ConversationMessageOut` exposes `evidence_json`), whereas `frontend/src/types/api.ts` and `CopilotPage.tsx` read `prop.tool_name` (`undefined`).
- **Files Changed**:
  - `frontend/src/types/api.ts`
  - `frontend/src/pages/CopilotPage.tsx`
- **Fix Implemented**: Aligned `ActionProposalOut` (`tool_identifier`) and `ConversationMessageOut` (`evidence_json`) in `types/api.ts` and rendered `prop.tool_identifier ?? prop.tool_name ?? "Action"` in `CopilotPage.tsx`.
- **Regression Tests**: `hides Confirm Action when viewing another user's pending proposal` and `orders equal-timestamp messages user-before-assistant and renders proposals inline` in `frontend/tests/copilot-and-approvals.test.tsx` (**PASS**).
- **Status**: Verified

---

### BUG-006 — `KeyError: 'sku_id'` When Confirming H-Type `sim.aut_12.create_requisition` Proposal
- **Discovered**: 2026-12-18 (Session 6, Step 6.1)
- **Severity**: High (HTTP `500` on `POST /api/v1/copilot/proposals/{id}/confirm`)
- **Component**: `backend/src/app/services/copilot_tool_executor.py` (line 246: `prepare_h_action`) & `copilot_graph.py` / `copilot_tool_catalog.py`
- **Steps to Reproduce**:
  1. In `/copilot`, send: `"Create a purchase requisition for 25 units of SKU-001 from SUP-001 due to low stock."`
  2. Click **Confirm Action** on the resulting proposal.
- **Actual Result**:
  - HTTP `500` (`INTERNAL_SERVER_ERROR`) with `KeyError: 'sku_id'` at `copilot_tool_executor.py:246`.
  - No `ErrorBanner` was visibly surfaced to the user in that moment.
- **Root Cause**:
  - `sim.aut_12.create_requisition` had no `properties` in `parameters_schema`, so Gemini drafted human-readable codes (`sku_code`, `supplier_code`, `quantity`) instead of UUIDs, and `prepare_h_action` accessed `args["sku_id"]` directly, raising `KeyError`.
- **Files Changed**:
  - `backend/src/app/services/copilot_tool_catalog.py`
  - `backend/src/app/services/copilot_graph.py`
  - `backend/src/app/services/copilot_tool_executor.py`
  - `backend/src/app/services/copilot_service.py`
- **Fix Implemented**:
  - Documented write-tool `properties` in `copilot_tool_catalog.py` and `copilot_graph.py`, added store-scoped SKU/Supplier/Warehouse code-to-UUID resolution and validation in `validate_and_normalize_proposal_args`, converted invalid/unresolvable drafts into clarification responses in `submit_message`, and guarded `prepare_h_action` in `confirm_proposal`.
- **Regression Test**: `test_bug006_aut12_resolves_sku_and_supplier_codes_and_blocks_invalid` in `backend/tests/integration/test_copilot_actions_and_h_approval.py` (**PASS**).
- **Status**: Verified

---

### BUG-007 — Empty `TIMESTAMP` Column on Audit Logs Page
- **Discovered**: 2026-12-18 (Session 8, Step 8.1)
- **Severity**: Low (Missing timestamp display in table)
- **Component**: `frontend/src/pages/AuditLogsPage.tsx` (line 100: `{log.created_at}`) & `frontend/src/types/api.ts`
- **Actual Result**: The `TIMESTAMP` column in the Audit Logs table is blank for every row.
- **Expected Result**: Should display the audit event's timestamp.
- **Root Cause**: The backend `AuditLog` model/schema uses `occurred_at`, whereas `AuditLogsPage.tsx` reads `log.created_at` (`undefined`).
- **Files Changed**:
  - `frontend/src/types/api.ts` (`AuditLogOut.occurred_at`)
  - `frontend/src/pages/AuditLogsPage.tsx`
- **Fix Implemented**: Updated `AuditLogOut` to use `occurred_at` and formatted `log.occurred_at ?? log.created_at` with `Date.toLocaleString()` in `AuditLogsPage.tsx`.
- **Regression Test**: Updated `renders Audit Logs for Manager and User Management for Administrator` in `frontend/tests/admin-governance.test.tsx` to assert non-empty formatted timestamp cell (**PASS**).
- **Status**: Verified

---

### BUG-008 — Audit Logs `event_type` Filter Requires Exact Match (Partial Search Fails)
- **Discovered**: 2026-12-18 (Session 8)
- **Severity**: Low (Poor search UX)
- **Component**: `backend/src/app/services/audit_service.py` (line 102: `AuditLog.event_type == event_type`)
- **Actual Result**: Typing a partial prefix like `auto` or `copilot.` into `Filter event type...` returns `No audit events`.
- **Expected Result**: Partial/prefix searches (e.g., `auto` → `autonomous.*`) should match.
- **Root Cause**: `audit_service.list_events` filtered `AuditLog.event_type == event_type` (exact match).
- **Files Changed**: `backend/src/app/services/audit_service.py`
- **Fix Implemented**: Escaped LIKE wildcards (`\`, `%`, `_`) and switched to case-insensitive partial match `AuditLog.event_type.ilike(f"%{escaped}%", escape="\\")`.
- **Regression Test**: Added partial & case-insensitive `event_type` assertions to `test_audit_log_role_visibility_and_cross_store_denial` in `backend/tests/integration/test_audit_logs.py` (**PASS**).
- **Status**: Verified

---

### BUG-009 — Remove Unimplemented **Documents** Sidebar Item & Placeholder Page
- **Discovered**: 2026-12-18 (Post-Session 12 Review)
- **Severity**: Low (Dead/placeholder navigation item)
- **Component**:
  - `frontend/src/components/layout/Sidebar.tsx` (`{ to: "/documents", label: "Documents", ... }`)
  - `frontend/src/App.tsx` (`/documents` route)
  - `frontend/src/pages/DocumentsPage.tsx`
- **Actual Result**: The left sidebar displays **Documents** (`/documents`), which renders a `"Coming Soon — Feature 008"` placeholder because RAG is not implemented.
- **Root Cause**: Deferred Feature 008 placeholder (`DocumentsPage.tsx`, `/documents` route, and Sidebar nav item) was exposed in navigation.
- **Files Changed**:
  - `frontend/src/components/layout/Sidebar.tsx` (removed `Documents` nav item and `FileText` import)
  - `frontend/src/App.tsx` (removed `DocumentsPage` import and `/documents` route)
  - Deleted `frontend/src/pages/DocumentsPage.tsx` and `frontend/tests/documents-placeholder.test.tsx`
- **Test Result**: `npm test` (5 files, 11/11 tests passed), `npx tsc --noEmit` (0 errors), `npm run build` (0 errors).
- **Status**: Verified

---

### BUG-010 — `sim.aut_30.escalate_task` Fails Verification in Copilot (`task.status != "escalated"`)
- **Discovered**: 2026-12-18 (Conversational Copilot QA, Phase 4)
- **Severity**: High (AUT-30 fails when confirmed via Copilot chat)
- **Code Locations**:
  - `backend/src/app/services/copilot_tool_executor.py:196` (`if task is None or task.status != "escalated":`)
  - `backend/src/app/models/task_desk.py:34` (`status IN ('open', 'in_progress', 'completed', 'cancelled')`)
  - `backend/src/app/adapters/simulated/task_desk_adapter.py:161-163`
- **Steps to Reproduce**:
  1. In `/copilot`, send: `"Escalate overdue task ea32d3c1-cf42-48ea-b207-8fc9604a5451."`
  2. Click **Confirm Action** on `sim.aut_30.escalate_task`.
- **Actual Result**: Proposal transitions to `failed` with `"Verification failed: Task escalation not persisted."`, even though `update_task(..., escalate=True)` already incremented `OperationalTask.escalation_level` (`1 -> 2`).
- **Expected Result**: Verification should check `escalation_level` / `escalated_at` (matching `OperationalTask` constraints and Feature 006 `AUT-30` behavior) rather than `task.status == "escalated"`.
- **Status**: Open

---

### BUG-011 — Multi-Intent Query Skips Read Context and Guesses Invalid Supplier Code
- **Discovered**: 2026-12-18 (Conversational Copilot QA, Phase 5)
- **Severity**: Medium (Incomplete multi-intent handling)
- **Code Locations**: `backend/src/app/services/copilot_graph.py` (`_guardrail_and_intent`, `_propose_action_node`)
- **Steps to Reproduce**:
  1. In `/copilot`, send: `"Show me the main stock issues and help me address the most urgent one."`
- **Actual Result**: Routes directly to `action` intent, skips listing the main stock issues, and Gemini guesses `"SUP-01"` (instead of `"SUP-001"` or asking for clarification), returning `"I need a bit more detail before I can prepare that action: Supplier code 'SUP-01' not found in store."`
- **Expected Result**: Surface the requested stock issues via read tools and either ask for clarification on the action parameters or propose the action using valid store context.
- **Status**: Open

