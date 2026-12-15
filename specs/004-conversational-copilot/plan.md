# Implementation Plan: Conversational Copilot

**Branch**: `004-conversational-copilot` | **Date**: 2026-12-17 | **Spec**: [spec.md](file:///Users/nirajvaijinathmore/Desktop/autonomous-store-manager/specs/004-conversational-copilot/spec.md)  
**Input**: Feature specification from `/specs/004-conversational-copilot/spec.md`

---

## Summary

Feature 004 implements a secure, extensible, English-language **Conversational Copilot** for supermarket/store managers using **LangGraph** (`StateGraph`) behind a replaceable **`LLMProvider`** abstraction (initially Google **Gemini** via `google-genai`, with a deterministic `MockLLMProvider` for offline testing). Every user turn passes through domain guardrails (`SEC-01`), structural untrusted-data isolation (`SEC-02`), and 5-way intent routing (`information_retrieval`, `analysis`, `planning`, `action`, `clarification`), where read-only/planning nodes are structurally separated from write tools and all KPI calculations run deterministically in Python. The copilot reuses Feature 002 simulated adapters (`AUT-11`, `AUT-12`, `AUT-13`, `AUT-22`, `AUT-30` preserving exact A/H classifications) and Feature 003's governed MCP catalog (`MCPToolService` + extended `MCPTransport.call_tool`). Chat-initiated state changes persist an `ActionProposal` (`pending_confirmation`, 15m TTL) with atomic claim, idempotency, source-system verification, crash reconciliation, configurable conversation retention (30d default, independent of `AuditLog`), and strict Feature 001 RBAC/tenant isolation.

---

## Technical Context

**Language/Version**: Python 3.11+ (`mypy --strict`, `ruff` line-length 100)  
**Primary Dependencies**: FastAPI, SQLAlchemy 2.0, Alembic, Pydantic v2, `pydantic-settings`, `psycopg[binary]`, `httpx`, `jsonschema`, **`langgraph`**, **`google-genai`**  
**Storage**: PostgreSQL 16 (`conversations`, `conversation_messages`, `action_proposals`, `h_approval_requests`, `transfer_requests`, plus existing Feature 001–003 tables; single-turn LangGraph state is ephemeral—no checkpoint tables)  
**Testing**: `pytest` with `MockLLMProvider` and `httpx.MockTransport` for deterministic offline unit, integration, and adversarial security suites  
**Target Platform**: Linux/macOS backend service (Docker + Kubernetes ready)  
**Project Type**: Backend web service (`backend/`)  
**Performance Goals**: Bounded LLM call timeout (`30s` default, max 2 transient retries); bounded MCP `call_tool` timeouts per server config; max 5 tool-call iterations per turn  
**Constraints**: Zero silent writes on read-only/planning turns; zero H-type commits on chat confirmation alone; zero plaintext secrets in DB/logs/API/audit; zero excluded assignment activities exposed  
**Scale/Scope**: Multi-org, multi-store extensible; demo scope 1 org, 1 store, 2 warehouses, 20 SKUs, 7 employees, 14 days of sales

---

## Constitution Check

*GATE: Passed pre-research and re-verified post-Phase 1 design.*

| Principle | Compliance Verification |
|---|---|
| **I. Requirements Traceability & SRS** | Maps `COP-01`–`COP-04`, `SEC-01`, `SEC-02`, plus reused `INT-01`, `INT-03`–`INT-05`, `SEC-03`–`SEC-05`. Preserves exact 5+5 activity scope and A/H classifications; excluded activities (`02–04,06,08` & `14–21,23–29`) remain out of scope. |
| **II. Modular, Extensible Architecture** | `LLMProvider` Protocol decouples orchestration from Gemini; reuses Feature 002 `POSAdapter`/`ERPAdapter`/`WMSAdapter`/`HRAdapter`/`TaskServiceDeskAdapter` and Feature 003 `MCPTransport` (`call_tool`). |
| **III. Controlled Agent Reasoning** | Central `CopilotGraph` (`langgraph.graph.StateGraph`) with explicit `CopilotState`, 6 typed nodes, structural separation of `read_tools` vs. `write_tools`, targeted clarification, and LLM outputs treated as untrusted proposals. |
| **IV. Deterministic Business Logic** | `kpi_calculator.py` computes all sales-vs-target, basket value, stock/reorder, staffing coverage, and task-ranking math in Python using `PolicyRecord` and DB data. |
| **V. Dynamic MCP Server & Tool Registration** | Consumes only `approved`, `is_active=True`, `validation_status='valid'`, `healthy` MCP tools via `MCPToolService.list_tools`; executes only via `MCPTransport.call_tool` with schema revalidation. |
| **VI. Security, RBAC, & Isolation** | Enforces `AuthenticatedContext`, owner-only confirmation (`FR-017`), store/org isolation, `SEC-01` domain guardrail, and `<untrusted_data>` isolation + server-side validation (`SEC-02`). |
| **VII. A/H & Human Approval** | `ActionProposal` confirmation gate (`COP-04`) plus separate reusable `HApprovalRequest` / `HApprovalService` (`AUT-12` `PurchaseRequisition` in `pending`; `AUT-13` `TransferRequest` in `pending` without mutating inventory until formal approval; `ADR-006`). |
| **VIII. Persistent Workflows, Audit, Failure Handling** | PostgreSQL persistence (`conversations`, `conversation_messages`, `action_proposals`), independent `AuditLog` retention, atomic claim + `idempotency_key`, crash reconciliation, bounded timeouts/retries. |
| **IX. Source-System Verification** | Every confirmed `ActionProposal` verifies resulting state in the target adapter/system before recording `completed` + `verification_evidence_json`. |
| **X. Automated Testing & Code Quality** | Offline `pytest` unit + integration + adversarial prompt-injection + crash-recovery suites, `mypy --strict`, `ruff`. |
| **XI. API Contracts & DB Integrity** | Versioned `/api/v1/copilot/*` Pydantic contracts, Alembic migration `0004_conversational_copilot.py`, composite tenant FKs, check constraints. |
| **XII. Documentation & Interview-Readiness** | `research.md`, `data-model.md`, `contracts/copilot-api.md`, `quickstart.md`, and ADR updates (`ADR-037`, `ADR-042`–`ADR-044`). |

---

## Project Structure

### Documentation (this feature)

```text
specs/004-conversational-copilot/
├── spec.md
├── checklists/requirements.md
├── plan.md
├── research.md
├── data-model.md
├── quickstart.md
└── contracts/
    └── copilot-api.md
```

### Source Code (`backend/`)

```text
backend/
├── pyproject.toml                                    # Add langgraph, google-genai
├── alembic/versions/
│   └── 0004_conversational_copilot.py                # Additive migration: conversations, conversation_messages,
│                                                     # action_proposals, h_approval_requests, transfer_requests
├── src/app/
│   ├── core/
│   │   └── config.py                                 # Add gemini_api_key, gemini_model, llm_timeout_seconds,
│   │                                                 # conversation_retention_days, action_proposal_ttl_minutes
│   ├── adapters/
│   │   ├── llm/
│   │   │   ├── __init__.py
│   │   │   ├── base.py                               # LLMProvider Protocol, LLMMessage, LLMToolCall, LLMResult
│   │   │   ├── gemini.py                             # GeminiLLMProvider (google-genai)
│   │   │   └── mock.py                               # Deterministic MockLLMProvider for tests
│   │   ├── mcp/
│   │   │   ├── base.py                               # Extend MCPTransport with call_tool + MCPToolCallResult
│   │   │   └── streamable_http.py                    # Implement StreamableHttpMCPTransport.call_tool
│   │   ├── interfaces.py                             # Extend WMSAdapter with create/get/list/update transfer_request
│   │   └── simulated/wms_adapter.py                  # Implement TransferRequest ops on SimulatedWMSAdapter
│   ├── models/
│   │   ├── conversation.py                           # Conversation & ConversationMessage ORM models
│   │   ├── action_proposal.py                        # ActionProposal ORM model
│   │   ├── h_approval_request.py                     # Reusable HApprovalRequest ORM model
│   │   └── wms.py                                    # Add TransferRequest ORM model
│   ├── repositories/
│   │   ├── conversation_repository.py                # Scoped conversation/message CRUD & retention purge
│   │   ├── action_proposal_repository.py             # Proposal CRUD, atomic claim, reconciliation queries
│   │   └── h_approval_repository.py                  # Reusable HApprovalRequest CRUD & atomic claim
│   ├── schemas/
│   │   └── copilot.py                                # Pydantic v2 request/response, H-approval & reconcile schemas
│   ├── services/
│   │   ├── copilot_guardrails.py                     # Untrusted data wrapping/sanitization & domain checks
│   │   ├── copilot_kpis.py                           # Deterministic KPI & business calculation helpers
│   │   ├── copilot_tool_catalog.py                   # Unified read/write tool catalog (002 adapters + 003 MCP)
│   │   ├── copilot_tool_executor.py                  # Server-side revalidation, execution & source verification
│   │   ├── copilot_graph.py                          # LangGraph StateGraph (ephemeral CopilotState + 6 nodes)
│   │   ├── h_approval_service.py                     # Reusable formal H-type approval & execution service
│   │   └── copilot_service.py                        # Turn orchestration, proposal confirm/reject/reconcile, audit
│   └── api/
│       ├── router.py                                 # Register copilot_router
│       └── v1/
│           └── copilot.py                            # /api/v1/copilot/* & /api/v1/copilot/approvals/* routes
└── tests/
    ├── unit/
    │   ├── test_llm_provider.py
    │   ├── test_copilot_guardrails.py
    │   └── test_copilot_kpis.py
    └── integration/
        ├── test_copilot_intents.py
        ├── test_copilot_actions_and_h_approval.py
        ├── test_copilot_mcp_boundary.py
        └── test_copilot_security_and_recovery.py
```

---

## Architecture Decisions to Record in ADR Register

During implementation/documentation updates, record the following confirmed Feature 004 decisions in `docs/decisions/ARCHITECTURE_DECISION_REGISTER.md`:
- **ADR-037 (Update)**: Concrete 6-node `CopilotGraph` (`StateGraph`) decomposition with structural `read_tools` vs. `write_tools` separation.
- **ADR-042**: `ActionProposal` ownership (initiating user confirms; org Admin may view/reject) and `15m` configurable TTL.
- **ADR-043**: Ephemeral single-turn LangGraph state vs. PostgreSQL persistence for `conversations`, `conversation_messages`, and `action_proposals`, plus two-phase atomic claim and crash reconciliation.
- **ADR-044**: `30d` configurable conversation retention + manual user delete, strictly decoupled from append-only `audit_logs`.
- **ADR-045**: Reusable `HApprovalRequest` / `HApprovalService` boundary (decoupled from LangGraph), WMS `TransferRequest` ownership, and authorized Manager/Administrator approval policy.
