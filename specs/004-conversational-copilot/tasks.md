---

description: "Actionable, dependency-ordered task list for Feature 004 — Conversational Copilot"
---

# Tasks: Conversational Copilot

**Input**: Design documents from `/specs/004-conversational-copilot/`  
**Prerequisites**: `plan.md`, `spec.md`, `research.md`, `data-model.md`, `contracts/copilot-api.md`, `quickstart.md`

**Tests**: Included per Constitution Principle X and user requirements (`pytest` unit, integration, API, LangGraph workflow, concurrency/idempotency, crash reconciliation, MCP governance, retention independence, and adversarial security tests using `MockLLMProvider` and `httpx.MockTransport`).

**Organization**: Tasks are grouped by Setup, Foundational prerequisites, and User Stories (`US1`–`US5` from `spec.md`) so each increment can be implemented and tested independently.

## Format: `[ID] [P?] [Story] Description`

- **[P]**: Can run in parallel (different files, no dependencies on incomplete tasks)
- **[Story]**: User story label (`[US1]`–`[US5]`) for user story phases only
- Exact file paths are relative to the repository root (`backend/...` or `docs/...`)

---

## Phase 1: Setup (Shared Configuration & Dependencies)

**Purpose**: Add Feature 004 runtime dependencies, typed configuration settings, and copilot exception types.

- [X] T001 Add `langgraph` and `google-genai` dependencies in `backend/pyproject.toml` and synchronize `backend/uv.lock` (using `uv` without introducing another package manager)
- [X] T002 [P] Add fallback/bootstrap copilot settings (`gemini_api_key`, `gemini_model`, `llm_timeout_seconds`, `conversation_retention_days`, `action_proposal_ttl_minutes`, `h_approval_ttl_minutes`) in `backend/src/app/core/config.py` (with `PolicyRecord` remaining authoritative for org/store-scoped TTLs) and document them in `backend/.env.example`
- [X] T003 [P] Add copilot exception hierarchy (`CopilotError`, `CopilotNotFoundError`, `CopilotForbiddenError`, `CopilotConflictError`, `CopilotValidationError`, `LLMProviderError`, `HApprovalConflictError`) and register FastAPI handlers in `backend/src/app/adapters/exceptions.py` and `backend/src/app/main.py`

---

## Phase 2: Foundational (Blocking Prerequisites)

**Purpose**: Additive database schema, ORM models, repositories, `LLMProvider` abstraction, `WMSAdapter` transfer-request extension, `MCPTransport.call_tool` extension, and Pydantic contracts required before user stories.

**⚠️ CRITICAL**: No user story work can begin until this phase is complete.

- [X] T004 Create `Conversation` and `ConversationMessage` ORM models citing `data-model.md#Conversation.organization_id`, `Conversation.store_id`, `Conversation.user_id`, `Conversation.title`, `Conversation.language`, `Conversation.status`, `Conversation.retention_expires_at`, `Conversation.deleted_at`, `ConversationMessage.conversation_id`, `ConversationMessage.organization_id`, `ConversationMessage.role`, `ConversationMessage.content`, `ConversationMessage.intent`, `ConversationMessage.evidence_json`, `ConversationMessage.action_proposal_id`, `ConversationMessage.idempotency_key` (with partial unique index `uq_conv_messages_conv_idem`) and composite FK `fk_conversations_org_store` in `backend/src/app/models/conversation.py`
- [X] T005 [P] Create `ActionProposal` ORM model citing `data-model.md#ActionProposal.conversation_id`, `ActionProposal.message_id`, `ActionProposal.organization_id`, `ActionProposal.store_id`, `ActionProposal.proposed_by_user_id`, `ActionProposal.tool_source`, `ActionProposal.tool_identifier`, `ActionProposal.mcp_tool_id`, `ActionProposal.validated_arguments_json`, `ActionProposal.impact_summary`, `ActionProposal.requires_h_approval`, `ActionProposal.h_approval_request_id`, `ActionProposal.idempotency_key` (with DB `UNIQUE` constraint), `ActionProposal.status` (excluding `'confirmed'`), `ActionProposal.decided_by_user_id`, `ActionProposal.decision_reason`, `ActionProposal.verification_evidence_json`, `ActionProposal.expires_at` and composite FK `fk_action_proposals_org_store` in `backend/src/app/models/action_proposal.py`
- [X] T006 [P] Create reusable `HApprovalRequest` ORM model citing `data-model.md#HApprovalRequest.organization_id`, `HApprovalRequest.store_id`, `HApprovalRequest.activity_code`, `HApprovalRequest.source_channel`, `HApprovalRequest.target_type`, `HApprovalRequest.target_id`, `HApprovalRequest.requested_by_user_id`, `HApprovalRequest.payload_json`, `HApprovalRequest.idempotency_key` (with DB `UNIQUE` constraint), `HApprovalRequest.approval_status`, `HApprovalRequest.execution_status`, `HApprovalRequest.decided_by_user_id`, `HApprovalRequest.decision_reason`, `HApprovalRequest.decision_evidence_json`, `HApprovalRequest.expires_at` in `backend/src/app/models/h_approval_request.py`
- [X] T007 [P] Add `TransferRequest` ORM model citing `data-model.md#TransferRequest.store_id`, `TransferRequest.transfer_ref`, `TransferRequest.from_warehouse_id`, `TransferRequest.to_warehouse_id`, `TransferRequest.sku_id`, `TransferRequest.requested_quantity`, `TransferRequest.reason`, `TransferRequest.requested_by_user_id`, `TransferRequest.status` and composite FKs to `warehouses`/`skus` in `backend/src/app/models/wms.py` (without altering historical Feature 002 models)
- [X] T008 Export `Conversation`, `ConversationMessage`, `ActionProposal`, `HApprovalRequest`, and `TransferRequest` in `backend/src/app/models/__init__.py`, create additive Alembic migration `backend/alembic/versions/0004_conversational_copilot.py`, and verify `alembic upgrade head` / constraints and clean downgrade (depends on T004–T007)
- [X] T009 [P] Implement `ConversationRepository` (scoped create, get by ID/org/user, list active, soft-delete, append message with turn-level `idempotency_key` deduplication, bounded history fetch, and `purge_expired` skipping conversations with active `pending_confirmation`/`awaiting_h_approval`/`executing`/`reconciliation_required` proposals) in `backend/src/app/repositories/conversation_repository.py` (depends on T004)
- [X] T010 [P] Implement `ActionProposalRepository` (create, get by ID/org, atomic claim `pending_confirmation` → `executing` and `pending_confirmation` → `awaiting_h_approval`, status transitions, expiry sweep, and reconciliation queries) in `backend/src/app/repositories/action_proposal_repository.py` (depends on T005)
- [X] T011 [P] Implement `HApprovalRepository` (create, get by ID/org, list scoped, atomic approval claim `pending` → `approved`, execution status updates) in `backend/src/app/repositories/h_approval_repository.py` (depends on T006)
- [X] T012 [P] Implement `LLMProvider` Protocol (`generate_structured`, `generate_with_tools`), `GeminiLLMProvider` (`google-genai`, bounded timeout & max 2 transient retries), and deterministic `MockLLMProvider` in `backend/src/app/adapters/llm/base.py`, `backend/src/app/adapters/llm/gemini.py`, `backend/src/app/adapters/llm/mock.py`, and `backend/src/app/adapters/llm/__init__.py`
- [X] T013 [P] Extend `WMSAdapter` Protocol and `SimulatedWMSAdapter` with `create_transfer_request`, `get_transfer_request`, `list_transfer_requests`, and `update_transfer_request_status` (ensuring pending `TransferRequest` never mutates `InventoryBalance` or `StockMovement`) in `backend/src/app/adapters/interfaces.py` and `backend/src/app/adapters/simulated/wms_adapter.py` (depends on T007)
- [X] T014 [P] Extend `MCPTransport` ABC with `call_tool` and `MCPToolCallResult` and implement JSON-RPC `tools/call` in `StreamableHttpMCPTransport` (bounded response cap, SSRF pinning, 0 automatic retries on write calls) in `backend/src/app/adapters/mcp/base.py` and `backend/src/app/adapters/mcp/streamable_http.py`
- [X] T015 [P] Create Pydantic v2 request/response schemas (`ConversationCreate`, `ConversationOut`, `ConversationDetailOut`, `MessageCreate`, `MessageTurnOut`, `ActionProposalOut`, `ProposalRejectRequest`, `ProposalReconcileResponse`, `HApprovalRequestOut`, `HApprovalDecisionRequest`, `HApprovalDecisionOut`) matching `contracts/copilot-api.md` in `backend/src/app/schemas/copilot.py`
- [X] T016 [P] Add unit and repository/DB-constraint tests for `LLMProvider` (`GeminiLLMProvider` error/timeout handling with mock client + `MockLLMProvider`), `StreamableHttpMCPTransport.call_tool` (`httpx.MockTransport`), `SimulatedWMSAdapter` pending `TransferRequest`, and model/repository uniqueness (`idempotency_key`), FK, and check constraints in `backend/tests/unit/test_llm_provider.py`, `backend/tests/unit/test_wms_transfer_requests.py`, and `backend/tests/unit/test_copilot_models_and_repos.py` (depends on T004–T014)

**Checkpoint**: Foundation ready — user story implementation can now begin.

---

## Phase 3: User Story 1 - Informational & Analytical Queries Without Mutations (Priority: P1) 🎯 MVP

**Goal**: Authenticated Managers and Administrators can create/list/inspect/delete scoped English conversations, ask informational and analytical store questions (`COP-01`, `COP-02`, `COP-03`), receive deterministic KPI-backed answers with zero operational/business-state mutations, and enforce configurable 30-day conversation retention independent of `AuditLog`.

**Independent Test**: Authenticate as Manager, send informational ("yesterday's sales") and analytical ("7-day sales vs. target and average basket value") prompts, verify accurate deterministic numbers, multi-turn context continuity, zero operational/business-state mutations (while allowing expected conversation-message and audit persistence), and retention purge leaving `audit_logs` intact.

- [X] T017 [P] [US1] Implement `copilot_guardrails.py` (input length/control-byte validation, `<untrusted_data>` wrapping/sanitization, `SEC-01` supermarket/business domain check, and excluded-activity rejection) in `backend/src/app/services/copilot_guardrails.py`
- [X] T018 [P] [US1] Implement `copilot_kpis.py` (read-only on-demand deterministic Python calculations for `MON-01`–`MON-05` domains without introducing the proactive monitoring engine) in `backend/src/app/services/copilot_kpis.py`
- [X] T019 [US1] Implement `copilot_tool_catalog.py` building separated `read_tools` and `write_tools` catalogs from Feature 002 adapters (restricted to `MON-01`–`MON-05` read queries and `AUT-11`/`12`/`13`/`22`/`30` actions) and Feature 003 `MCPToolService.list_tools` (consuming only `approved`, `is_active=True`, `validation_status='valid'`, `healthy`, and org/store-scoped MCP tools) in `backend/src/app/services/copilot_tool_catalog.py`
- [X] T020 [US1] Implement `CopilotGraph` (`langgraph.graph.StateGraph` with ephemeral `CopilotState`, deterministic conditional graph routing from `guardrail_and_intent` to `retrieve_or_analyze` bound strictly to `read_tools`) in `backend/src/app/services/copilot_graph.py` (depends on T012, T017–T019)
- [X] T021 [US1] Implement `CopilotService` (conversation CRUD, `PolicyRecord`-authoritative TTL resolution with `Settings` fallback, request/turn-level `idempotency_key` deduplication, explicit CLI `purge-expired-conversations` command in `cli.py` respecting `ADR-031` without introducing a new scheduler, `store_policy_permitted`/`admin_only` audit logging) and `/api/v1/copilot/conversations*` routes in `backend/src/app/services/copilot_service.py`, `backend/src/app/cli.py`, `backend/src/app/api/v1/copilot.py`, and `backend/src/app/api/router.py` (depends on T009, T015, T020)
- [X] T022 [P] [US1] Add unit and integration tests for guardrails, deterministic KPIs, `information_retrieval` & `analysis` intents (asserting zero operational/business-state mutations in simulated POS/ERP/WMS/HR/TaskDesk tables while allowing expected `conversation_messages` and `audit_logs` persistence), multi-turn context, duplicate/concurrent chat turn `idempotency_key` handling, and conversation-retention purge (preserving active proposals/approvals and `audit_logs`) in `backend/tests/unit/test_copilot_guardrails.py`, `backend/tests/unit/test_copilot_kpis.py`, and `backend/tests/integration/test_copilot_intents.py` (depends on T017–T021)

**Checkpoint**: User Story 1 (MVP) is independently functional and testable.

---

## Phase 4: User Story 2 - Operational Planning & Clarification (Priority: P1)

**Goal**: Copilot handles `planning` (structured steps, dependencies, A/H approval notes with zero execution) and `clarification` (targeted question when SKU/warehouse/quantity/intent is ambiguous, or clear missing-data reporting) (`COP-02`, Constitution Principle III).

**Independent Test**: Send a planning prompt and an ambiguous prompt ("Reorder milk"); verify structured plan with zero mutations and targeted clarification without invented SKU/quantities.

- [X] T023 [US2] Extend `CopilotGraph` deterministic conditional routing with `plan_node` (bound strictly to `read_tools`, zero writes) and `clarify_or_decline_node` (targeted clarification & out-of-domain/excluded-activity refusal) in `backend/src/app/services/copilot_graph.py` (depends on T020)
- [X] T024 [P] [US2] Add integration tests for `planning`, `clarification`, missing-data handling, and zero operational/business-state mutations in `backend/tests/integration/test_copilot_intents.py` (depends on T023)

**Checkpoint**: User Stories 1 and 2 work independently.

---

## Phase 5: User Story 3 - Chat-Initiated Actions, Confirmation, Reusable `HApprovalService` & Crash Reconciliation (Priority: P2)

**Goal**: Chat-initiated state changes (`AUT-11` [A], `AUT-12` [H], `AUT-13` [H], `AUT-22` [A], `AUT-30` [A]) pause in `pending_confirmation` (`ActionProposal`), enforce owner-only `/confirm` and org-Admin `/reject`, separate chat confirmation from formal `HApprovalRequest` via reusable `HApprovalService`, verify source-system outcomes, and support idempotent `/reconcile` recovery (`COP-04`, `ADR-042`–`ADR-045`).

**Independent Test**: Propose `AUT-22` [A], `AUT-12` [H], and `AUT-13` [H] via chat; verify `pending_confirmation` (0 writes); test owner confirm, non-owner/cross-store `403`, concurrent confirm idempotency, H-approval `/approvals/{id}/approve` & `/reject`, and simulated post-commit crash `/reconcile`.

- [X] T025 [US3] Extend `CopilotGraph` deterministic conditional routing with `propose_action_node` (validates write capability & parameters against `write_tools` + preconditions, computes `requires_h_approval`, returns structured proposal without executing writes) in `backend/src/app/services/copilot_graph.py` (depends on T020)
- [X] T026 [US3] Implement `CopilotToolExecutor` (server-side revalidation of catalog, RBAC/scope, schema, and preconditions; execution of `AUT-11`/`22`/`30`, preparation of `AUT-12` `PurchaseRequisition` with `status='pending'` and `AUT-13` `TransferRequest` with `status='pending'`, source-system verification, and `idempotency_key` reconciliation) in `backend/src/app/services/copilot_tool_executor.py` (depends on T013, T019)
- [X] T027 [US3] Implement reusable `HApprovalService` outside LangGraph (`PolicyRecord`-authoritative TTL with `Settings` fallback; persist `approval_status='approved'` decision in PostgreSQL and commit **before** beginning execution; keep `approval_status` and `execution_status` independent; never hold a DB transaction open during remote MCP execution; support recovery when approval succeeds but execution did not start/complete without requiring re-approval; `AUT-12` & `AUT-13` execution + verification, `reject`/`cancel`, expiry) in `backend/src/app/services/h_approval_service.py` (depends on T011, T013, T026)
- [X] T028 [US3] Extend `CopilotService` and `api/v1/copilot.py` with read-only `GET /proposals/{id}`, `GET /approvals`, `GET /approvals/{id}` (never mutating state) and `POST`-only `POST /proposals/{id}/confirm`, `POST /proposals/{id}/reject`, `POST /proposals/{id}/reconcile`, `POST /approvals/{id}/approve`, `POST /approvals/{id}/reject` aligned with `contracts/copilot-api.md` (enforcing owner-only proposal confirmation `FR-017` and atomic claims) in `backend/src/app/services/copilot_service.py` and `backend/src/app/api/v1/copilot.py` (depends on T010, T025–T027)
- [X] T029 [P] [US3] Add integration tests for `AUT-11`/`22`/`30` A-type confirmation, `AUT-12`/`13` H-type `awaiting_h_approval` → formal `HApprovalRequest` lifecycle (no premature PO/StockMovement), unauthorized approver (`403`), approval rejection, cancellation, expiry (`409`), concurrent duplicate confirmation & concurrent duplicate approval idempotency (ensuring retries never create multiple proposals), and recovery when approval succeeded before execution completed (without re-approval) + crash `/reconcile` in `backend/tests/integration/test_copilot_actions_and_h_approval.py` (depends on T028)

**Checkpoint**: User Stories 1, 2, and 3 work independently.

---

## Phase 6: User Story 4 - Governed MCP Tool Discovery & Invocation (Priority: P2)

**Goal**: Copilot consumes only `approved`, `is_active=True`, `validation_status='valid'`, `healthy` MCP tools within scope and executes them exclusively via Feature 003's `MCPTransport.call_tool` with server-side revalidation and safe timeout/failure handling (`INT-01`, `INT-03`–`INT-05`).

**Independent Test**: Register mock Streamable HTTP MCP server with one approved/active read tool, one `pending_approval`/inactive write tool, and one cross-store tool; verify only authorized healthy tools execute and unapproved/unhealthy/cross-store calls are blocked and audited.

- [X] T030 [US4] Wire Feature 003 `MCPTransport.call_tool` execution, `jsonschema` argument revalidation, `effective_classification` policy enforcement, response size capping, and `0`-retry write reconciliation into `backend/src/app/services/copilot_tool_executor.py` and `backend/src/app/services/h_approval_service.py` (depends on T014, T026, T027)
- [X] T031 [P] [US4] Add integration tests for approved active healthy MCP read/write execution, blocked `pending_approval`/inactive/rejected/cross-store MCP tools, and unreachable/timeout MCP failure handling (`reconciliation_required` on ambiguous writes) in `backend/tests/integration/test_copilot_mcp_boundary.py` (depends on T030)

**Checkpoint**: Feature 003 MCP governance boundary is end-to-end verified.

---

## Phase 7: User Story 5 - Domain Guardrails, Prompt-Injection Defense & Crash/LLM Failure Resilience (Priority: P1)

**Goal**: Enforce `SEC-01` domain boundaries, `SEC-02` prompt-injection resilience across user prompts, simulated record fields, and MCP tool metadata/outputs, graceful LLM failure handling, and full tenant isolation (`SEC-03`–`SEC-05`).

**Independent Test**: Run adversarial test suite covering out-of-domain queries, valid business math, direct & indirect prompt injections (complaint text + MCP metadata/responses), LLM timeout/malformed JSON, cross-store access, and `admin_only` vs `store_policy_permitted` audit visibility.

- [X] T032 [US5] Harden `copilot_guardrails.py` and `copilot_service.py` for indirect prompt-injection sanitization in retrieved DB records and MCP tool descriptions/results, LLM failure/malformed-output fallback, and `store_policy_permitted` vs `admin_only` audit event emission in `backend/src/app/services/copilot_guardrails.py` and `backend/src/app/services/copilot_service.py` (depends on T017, T021, T030)
- [X] T033 [P] [US5] Add integration and adversarial security tests for `SEC-01` domain guardrails, `SEC-02` prompt injection (user input, simulated complaint/SKU text, mock MCP tool descriptions/outputs), LLM outage/malformed output, excluded-activity refusal, cross-store/cross-org denial, and audit visibility scopes in `backend/tests/integration/test_copilot_security_and_recovery.py` (depends on T032)

**Checkpoint**: All 5 user stories and security/reliability boundaries are verified.

---

## Phase 8: Polish, Verification & Traceability

**Purpose**: Final documentation, traceability updates, and full quality-gate verification.

- [X] T034 [P] Update `docs/requirements/REQUIREMENTS_TRACEABILITY.md`, `docs/learning/codebase-walkthrough.md`, and `docs/ai-usage-log.md` with Feature 004 implementation and test evidence
- [X] T035 Run full Feature 004 `pytest` suite, `ruff check src tests`, and `mypy src` in `backend/` per `specs/004-conversational-copilot/quickstart.md` (depends on T022, T024, T029, T031, T033, T034)

---

## Dependencies & Execution Order

### Phase Dependencies

- **Setup (Phase 1)**: No dependencies — start immediately.
- **Foundational (Phase 2)**: Depends on Phase 1 — **BLOCKS** all user stories (`US1`–`US5`).
- **User Story 1 (Phase 3, P1 🎯 MVP)**: Depends on Phase 2.
- **User Story 2 (Phase 4, P1)**: Depends on Phase 3 (`T020` `CopilotGraph` base).
- **User Story 3 (Phase 5, P2)**: Depends on Phase 3 (`T019`, `T020`, `T021`) and Phase 2 (`T010`, `T011`, `T013`).
- **User Story 4 (Phase 6, P2)**: Depends on Phase 2 (`T014`) and Phase 5 (`T026`, `T027`).
- **User Story 5 (Phase 7, P1)**: Depends on Phase 3 (`T017`, `T021`) and Phase 6 (`T030`).
- **Polish (Phase 8)**: Depends on all user stories complete.

### Parallel Opportunities

- **Phase 1**: `T002` and `T003` can run in parallel after/alongside `T001`.
- **Phase 2**: `T004`, `T005`, `T006`, `T007`, `T012`, `T014`, `T015` can run in parallel; `T009`, `T010`, `T011`, `T013` run in parallel once their respective models are created; `T008` consolidates models into migration `0004_conversational_copilot.py`.
- **Phase 3**: `T017` (`copilot_guardrails.py`), `T018` (`copilot_kpis.py`), and `T019` (`copilot_tool_catalog.py`) can run in parallel before `T020` (`copilot_graph.py`).
- **Phase 5**: `T025` and `T026` can run in parallel before `T027`/`T028`.

---

## Implementation Strategy

1. **MVP First (Phases 1–3)**: Deliver Foundation + `US1` (`information_retrieval` & `analysis` with deterministic KPIs, zero writes, and retention independence) and verify with `test_copilot_intents.py`.
2. **Planning & Clarification (Phase 4)**: Add `US2` (`plan_node`, `clarify_or_decline_node`).
3. **Controlled Mutations & H-Approval (Phase 5)**: Add `US3` (`ActionProposal`, `HApprovalService`, `AUT-11`/`12`/`13`/`22`/`30`, and `/reconcile`).
4. **Governed MCP & Security Hardening (Phases 6–7)**: Wire `MCPTransport.call_tool` (`US4`) and complete adversarial prompt-injection + tenant-isolation verification (`US5`).
5. **Final Gate (Phase 8)**: Update traceability/walkthrough docs and pass `pytest`, `ruff`, and `mypy --strict`.

