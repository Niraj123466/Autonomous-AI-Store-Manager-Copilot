# Requirements Traceability Matrix

This matrix maps the current agreed scope to feature specifications, implementation areas and evidence. Feature folder numbers are proposed and may be adjusted to match the initialized Spec Kit repository, but IDs should remain stable.

> **Revised Scope Status (2026-12-17, `ADR-046`)**: Features `001`–`007` are implemented. Features `008-rag` and `010-voice` are **Deferred** (do not implement). Feature `009-memory` is **Basic Scope** (not yet implemented). Feature `011-deployment` is **Local Demo Setup & Essential Docs Only** (no production Kubernetes deployment). Original requirements are preserved below for historical traceability; deferred requirements are never marked complete.

## 1. Assignment activities

| Requirement ID | Source | Requirement | Planned feature spec | Expected verification evidence |
|---|---|---|---|---|
| MON-01 | PDF activity 01 | Daily sales versus target; flag significant shortfalls | `005-proactive-monitoring` | Verified: `evaluate_mon_01` (`full_day` & `prorated_intraday` in `Store.timezone`), `test_monitoring_evaluators.py`, `test_monitoring_lifecycle.py` (15/15 Feature 005 tests + 111/111 full regression) |
| MON-02 | PDF activity 05 | Detect out-of-stock/below-reorder products | `005-proactive-monitoring` | Verified: `evaluate_mon_05` (original `MON-05`), `test_monitoring_evaluators.py`, `test_monitoring_lifecycle.py` (concurrency, out-of-order replay, equal-sim-time resolution) |
| MON-03 | PDF activity 07 | Detect overdue deliveries/supply risks | `005-proactive-monitoring` | Verified: `evaluate_mon_07` (original `MON-07`), `test_monitoring_evaluators.py` |
| MON-04 | PDF activity 09 | Detect insufficient upcoming shift coverage | `005-proactive-monitoring` | Verified: `evaluate_mon_09` (original `MON-09`), `test_monitoring_evaluators.py` |
| MON-05 | PDF activity 10 | Rank unresolved issues/overdue tasks by urgency and impact | `005-proactive-monitoring` | Verified: `rank_unresolved_issues` (original `MON-10`), `test_monitoring_prioritization.py`, `test_monitoring_lifecycle.py` |
| AUT-11 | PDF activity 11, A | Low shelf stock: assign replenishment from available backroom stock | `006-autonomous-execution` | Verified: `compute_aut_11_replenishment`, two-phase `awaiting_task_completion` -> `desk.task_completed` replay -> `replenish_shelf` + `StockMovement`/`InventoryBalance` verification (`test_autonomous_rules.py`, `test_autonomous_execution_lifecycle.py`) |
| AUT-12 | PDF activity 12, H | Low total stock: prepare purchase requisition with quantity/reason | `006-autonomous-execution` | Verified: `compute_aut_12_purchase`, `PurchaseRequisition` + `HApprovalRequest` without `ActionProposal` fabrication, `AUT-13`-before-`AUT-12` precedence (`test_autonomous_rules.py`, `test_autonomous_execution_lifecycle.py`) |
| AUT-13 | PDF activity 13, H | Local shortage: request transfer from location with surplus stock | `006-autonomous-execution` | Verified: `compute_aut_13_transfer`, `TransferRequest` + `HApprovalRequest` -> `queued` (unleased) -> worker lease -> `transfer_stock` (`test_autonomous_execution_lifecycle.py`, `test_autonomous_foundation.py`) |
| AUT-22 | PDF activity 22, A | New customer complaint: create/prioritize service ticket | `006-autonomous-execution` | Verified: `compute_aut_22_ticket`, `desk.customer_complaint` replay -> `ServiceTicket` + duplicate replay idempotency (`test_autonomous_rules.py`, `test_autonomous_execution_lifecycle.py`) |
| AUT-30 | PDF activity 30, A | Overdue task: remind owner and escalate by configured SLA | `006-autonomous-execution` | Verified: `compute_aut_30_action`, `SimulatedNotification` (`employee` & `manager` recipients), `OperationalTask.escalation_level`/`escalated_at`, cooldowns (`test_autonomous_rules.py`, `test_autonomous_execution_lifecycle.py`, `test_autonomous_foundation.py`) |

## 2. Copilot and platform requirements

| Requirement ID | Requirement | Planned feature spec | Evidence |
|---|---|---|---|
| PLAT-01 | FastAPI backend and React/TypeScript web application | `001-platform-foundation` | Application starts; API/UI smoke tests |
| PLAT-02 | PostgreSQL persistence and schema migrations | `001-platform-foundation` | Migration tests and persistence-after-restart test |
| PLAT-03 | Administrator and Manager roles | `001-platform-foundation` | Authentication and role authorization tests |
| PLAT-04 | One demo store, two warehouses, 20 SKUs, seven employees, 14 sales days | `002-simulated-systems` | Seed data validation/report |
| PLAT-05 | Simulated clock and timestamped event replay | `002-simulated-systems` | Deterministic replay test |
| COP-01 | General supermarket and business copilot | `004-conversational-copilot` | Verified (offline `MockLLMProvider`): `CopilotGraph`, `CopilotService`, `LLMProvider` (`GeminiLLMProvider` + `MockLLMProvider`), `copilot_kpis.py`, `test_copilot_intents.py`, `test_llm_provider.py`, `test_copilot_kpis.py` |
| COP-02 | Distinguish information, analysis, planning and execution | `004-conversational-copilot` | Verified: 5-way conditional routing in `CopilotGraph` + structural `read_tools` vs `write_tools` isolation (`test_copilot_intents.py`) |
| COP-03 | English demo; future multilingual extensibility | `004-conversational-copilot` | Verified: `Conversation.language='en'` + `LLMProvider` abstraction (`test_copilot_setup_config.py`, `test_copilot_intents.py`) |
| COP-04 | Chat-initiated state changes require manager confirmation | `004-conversational-copilot` | Verified: `ActionProposal` + `HApprovalService` + `CopilotToolExecutor` + `WMSAdapter.create_transfer_request` (`test_copilot_actions_and_h_approval.py`, `test_copilot_mcp_boundary.py`) |
| INT-01 | Reusable adapters and structured tool contracts | `003-mcp-tool-registry` / `002-simulated-systems` | Verified: `MCPSchemaValidator`, `MCPTransport`, `backend/tests/unit/test_mcp_schema_validator.py`, `backend/tests/integration/test_mcp_tool_discovery.py` |
| INT-02 | Register MCP via dashboard and configuration | `003-mcp-tool-registry` | Verified: `/api/v1/mcp/servers`, `MCPConfigSyncService`, `sync-mcp-config`, `test_mcp_server_lifecycle.py`, `test_mcp_config_sync.py` |
| INT-03 | Remote Streamable HTTP MCP initially; future STDIO-compatible abstraction | `003-mcp-tool-registry` | Verified: `StreamableHttpMCPTransport` (`2026-07-28`), `MCPTransport` ABC, `test_mcp_transport_http.py` |
| INT-04 | Discover, validate, admin-approve and activate tools | `003-mcp-tool-registry` | Verified: `test_mcp_tool_discovery.py`, `test_mcp_tool_governance.py`, `test_mcp_resilience_lifecycle.py` |
| INT-05 | Deny unapproved write tools by default | `003-mcp-tool-registry` / security | Verified: `effective_classification='write'` default-deny + `409 MCP_TOOL_NOT_APPROVED` in `test_mcp_tool_discovery.py`, `test_mcp_tool_governance.py` |
| SEC-01 | Supermarket/general-business domain restriction | `004-conversational-copilot` | Verified: `copilot_guardrails.py` + `CopilotGraph._guardrail_and_intent` (`test_copilot_guardrails.py`, `test_copilot_phase3_review.py`, `test_copilot_security_and_recovery.py`) |
| SEC-02 | Prompt-injection resistance and untrusted data isolation | `004-conversational-copilot` / `003-mcp-tool-registry` | Verified: Feature 003 untrusted metadata + Feature 004 `<untrusted_data>` isolation, `detect_prompt_injection_signals`, server-side tool/schema revalidation (`test_copilot_phase3_review.py`, `test_copilot_security_and_recovery.py`) |
| SEC-03 | Server-side authorization and policy enforcement | `001-platform-foundation` / `003` / `006` | Role/tool authorization tests |
| SEC-04 | Store/organization-scoped access | `001-platform-foundation` | Cross-scope denial tests |
| SEC-05 | Secrets protection and audit history | `001-platform-foundation` | Secret scan/config test and audit persistence test |
| RAG-01 | PDF/DOCX upload from dashboard | `008-rag` | **Deferred** (`ADR-046`; not implemented; Feature 007 `/documents` shows Coming Soon placeholder) |
| RAG-02 | Parse, chunk, embed and index documents in Weaviate | `008-rag` | **Deferred** (`ADR-046`; not implemented) |
| RAG-03 | Organization/store/department access filtering | `008-rag` | **Deferred** (`ADR-046`; not implemented) |
| RAG-04 | Source-grounded responses | `008-rag` | **Deferred** (`ADR-046`; not implemented) |
| MEM-01 | Conversation memory | `009-memory` / `004-conversational-copilot` | Verified: `Conversation` + `ConversationMessage` kept separate from long-term memory (`test_copilot_memory_integration.py`) |
| MEM-02 | Manager preference memory | `009-memory` | Verified: Reuses `User.preferences_json`, owner-only `/api/v1/memory/preferences` + Copilot injection (`test_memory_api_and_rbac.py`, `test_copilot_memory_integration.py`) |
| MEM-03 | Store memory | `009-memory` | Verified: `StoreMemory` (`store_memories`), `/api/v1/memory/stores` CRUD + RBAC/isolation + deterministic retrieval (`test_memory_service.py`, `test_memory_api_and_rbac.py`, `test_copilot_memory_integration.py`) |
| MEM-04 | Configurable conversation/memory retention; separate audit retention | `009-memory` | Verified: Reuses Feature 004 `copilot.conversation_retention_days`; store memories persist until updated/deleted; `AuditLog` persists independently (`test_memory_api_and_rbac.py`) |
| VOI-01 | English push-to-talk STT → copilot → TTS | `010-voice` | **Deferred** (`ADR-046`; not implemented) |
| DASH-01 | Monitoring, tasks, approvals and activity dashboard | `007-supervisor-dashboard` | Verified: `frontend/` React+TS dashboard (10 views), `GET /api/v1/stores` (`test_stores_list.py`), `npm test` (6/6 files, 11/11 tests), `npm run build` |
| DASH-02 | Pause/resume autonomous operations | `007-supervisor-dashboard` / monitoring | Verified: `OverviewPage` & `TasksExecutionPage` pause/resume controls + `overview-and-pause.test.tsx`, `tasks-and-monitoring.test.tsx` |
| DEP-01 | Docker containerization | `011-deployment` | **Reduced Scope — Pending** (`ADR-046`; local demo setup only) |
| DEP-02 | Kubernetes deployability | `011-deployment` | **Deferred** (`ADR-046`; no production Kubernetes deployment in current delivery) |
| DOC-01 | README, SRS, architecture, contracts, ERD and operating instructions | `011-deployment` / documentation | **Reduced Scope — Pending** (`ADR-046`; essential documentation and local run instructions only) |
| AI-01 | Record AI prompts, reviews and fixes | Project-wide | `docs/ai-usage-log.md` review |

## 3. Cross-cutting test scenarios

The following apply across the selected activities and features:

- Same event delivered repeatedly.
- Event replay out of order or retried.
- Denied H-type approval.
- Approval granted and operation committed only after authorization.
- Missing or stale source data.
- Tool schema mismatch.
- MCP server unavailable or timeout.
- Partial cross-system failure.
- Unauthorized user/tool invocation.
- Prompt injection in user input, uploaded document, ticket/product field or MCP tool response.
- Application restart during a persisted workflow.
- Pause/resume while scheduled monitoring or execution is active.
- Data access across unauthorized store/organization scopes.
- RAG retrieval from inaccessible documents.

## 4. Excluded source activities (future candidates)

The following activities remain in the original PDF but are not part of the current manager-approved quantity-limited scope:

- Monitoring: original activities 02, 03, 04, 06 and 08.
- Autonomous execution: original activities 14, 15, 16, 17, 18, 19, 20, 21, 23, 24, 25, 26, 27, 28 and 29.

They must not be accidentally implemented as current mandatory scope by generated tasks. They may be documented as future enhancements.

## 5. Traceability completion rule

A requirement is not complete merely because code exists. Mark it verified only when:

1. Its approved acceptance criteria are met.
2. Relevant automated tests pass.
3. Manual verification is recorded for critical workflows.
4. Required evidence (logs, API response, state transition, screenshot or test report) is available.
