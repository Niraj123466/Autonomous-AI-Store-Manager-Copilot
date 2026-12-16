# Implementation Plan: Manager & Store Memory

**Branch**: `009-memory` | **Date**: 2026-12-17 | **Spec**: [spec.md](file:///Users/nirajvaijinathmore/Desktop/autonomous-store-manager/specs/009-memory/spec.md)

**Input**: Feature specification from `/specs/009-memory/spec.md`

## Summary

Implement **Feature 009 — Manager & Store Memory (Basic Scope)** by:
1. Reusing Feature 001's `User.preferences_json` and `PreferencesResponse`/`UpdatePreferencesRequest` schemas via strictly owner-only `/api/v1/memory/preferences` endpoints (preserving Feature 001's `/users/...` endpoints unchanged).
2. Adding a PostgreSQL `store_memories` table (via Alembic migration `0007_manager_store_memory.py`) with strict `(organization_id, store_id)` composite foreign-key isolation and CRUD endpoints under `/api/v1/memory/stores` enforcing Manager (assigned store) and Administrator (organization stores) RBAC.
3. Extending Feature 004's `CopilotService` and `CopilotGraph` with deterministic keyword/recency retrieval of manager preferences and store memories, wrapped in `<untrusted_data source="memory_context">` so short-term conversation history remains separate and existing guardrails, action confirmation proposals, and H-type approvals are preserved.

## Technical Context

**Language/Version**: Python 3.11+  
**Primary Dependencies**: FastAPI, SQLAlchemy 2.0, Alembic, Pydantic v2, LangGraph  
**Storage**: PostgreSQL (reusing `users.preferences_json`; adding `store_memories` table)  
**Testing**: `pytest` (unit + integration), `ruff`, `mypy --strict`  
**Target Platform**: Linux / macOS local demo backend service  
**Project Type**: Web application (backend API + LangGraph orchestration; no new frontend UI required)  
**Performance Goals**: Memory retrieval < 50ms per Copilot turn under demo data volumes  
**Constraints**: Basic scope only—no Weaviate, no embeddings, no vector search, no automatic memory extraction, no automatic store-memory expiration/TTL; preserve Features 001–008 behavior  
**Scale/Scope**: Single-org / multi-store capable demo environment; bounded retrieval (`<= 5` store memories, `<= 4000` chars)

## Constitution Check

*GATE: Must pass before Phase 0 research. Re-check after Phase 1 design.*

- **I. Requirements Traceability & SRS Compliance**: Covers `MEM-01`, `MEM-02`, `MEM-03`, `MEM-04` (basic scope per `ADR-046`). Excluded monitoring/execution activities and deferred features (`008-rag`, `010-voice`) remain untouched. **PASS**
- **II. Modular, Extensible Architecture**: Memory persistence sits in `StoreMemoryRepository` + `MemoryService`; thin FastAPI routes in `api/v1/memory.py`. **PASS**
- **III. Controlled Agent Reasoning & LangGraph Orchestration**: `CopilotState` gains explicit `memory_context` field; deterministic retrieval happens before LLM generation; read/write tool separation and clarification/decline paths remain intact. **PASS**
- **IV. Deterministic Business Logic**: Memory retrieval uses deterministic SQL filtering + keyword/recency scoring; memory never overrides live source-of-truth KPIs or policy records. **PASS**
- **V. Dynamic MCP Server & Tool Registration**: Unaffected. **PASS**
- **VI. Security, RBAC, and Manager-Level Data Isolation**:
  - Manager preferences are strictly owner-only in Feature 009 APIs and Copilot retrieval.
  - Store memories enforce server-side `(organization_id, store_id)` isolation and Manager/Administrator RBAC, auditing denials.
  - Retrieved memory is wrapped in `<untrusted_data>` and scanned by `detect_prompt_injection_signals`. **PASS**
- **VII. Original A/H Execution Classifications & Human Approval**: Chat-initiated action proposals and H-type approval lifecycles remain completely unchanged. **PASS**
- **VIII. Persistent Workflows, Audit Logging, Idempotency, Failure Handling**: Store memory CRUD records `AuditLog` events; audit retention remains independent of conversation retention and store memory deletion. **PASS**
- **IX. Source-System Execution Verification**: Unaffected. **PASS**
- **X. Automated Testing & Code Quality**: Unit tests (`test_memory_service.py`) + integration/RBAC/regression tests (`test_memory_api_and_rbac.py`, `test_copilot_memory_integration.py`) + full `pytest`, `ruff`, `mypy`. **PASS**
- **XI. API Contracts & Database Integrity**: Strict Pydantic request/response models, PostgreSQL composite FK + check constraints, versioned Alembic migration `0007_manager_store_memory.py`. **PASS**
- **XII. Documentation, Maintainability, Interview-Readiness**: `research.md`, `data-model.md`, `contracts/memory-api.md`, `quickstart.md` produced; `REQUIREMENTS_TRACEABILITY.md` to be updated upon verified implementation. **PASS**

*Post-Design Re-Check*: All Phase 1 artifacts (`data-model.md`, `contracts/memory-api.md`, `quickstart.md`) satisfy Principles I–XII with zero violations.

## Project Structure

### Documentation (this feature)

```text
specs/009-memory/
├── plan.md                        # This file (/speckit-plan output)
├── research.md                    # Phase 0 research & decisions
├── data-model.md                  # Phase 1 entity & constraint definitions
├── quickstart.md                  # Phase 1 validation & demo runbook
├── contracts/
│   └── memory-api.md              # Phase 1 REST & Copilot integration contracts
└── checklists/
    └── requirements.md            # Spec quality checklist
```

### Source Code (repository root)

```text
backend/
├── alembic/versions/
│   └── 0007_manager_store_memory.py           # New migration for store_memories table
├── src/app/
│   ├── adapters/
│   │   └── exceptions.py                      # Add MemoryError / MemoryForbiddenError / MemoryNotFoundError / MemoryValidationError (or reuse Copilot/Domain pattern)
│   ├── api/
│   │   ├── router.py                          # Register memory_router under /api/v1
│   │   └── v1/
│   │       └── memory.py                      # /api/v1/memory/preferences & /api/v1/memory/stores routes
│   ├── models/
│   │   ├── __init__.py                        # Export StoreMemory
│   │   └── store_memory.py                    # StoreMemory ORM model
│   ├── repositories/
│   │   ├── __init__.py                        # Export StoreMemoryRepository
│   │   └── store_memory_repository.py         # Scoped PostgreSQL queries for store_memories
│   ├── schemas/
│   │   ├── __init__.py                        # Export memory schemas
│   │   └── memory.py                          # StoreMemoryCreate, StoreMemoryUpdate, StoreMemoryOut, StoreMemoryListOut
│   └── services/
│       ├── memory_service.py                  # RBAC, validation, auditing, deterministic retrieval
│       ├── copilot_graph.py                   # Optional memory_context in CopilotState + untrusted_data injection
│       └── copilot_service.py                 # Retrieve memory_context & pass to CopilotGraph.run_turn
└── tests/
    ├── unit/
    │   └── test_memory_service.py             # Deterministic keyword/recency scoring, bounding, sanitization
    └── integration/
        ├── test_memory_api_and_rbac.py        # Preferences owner-only, store memory CRUD, tenant isolation, audit persistence
        └── test_copilot_memory_integration.py # Cross-conversation memory recall, injection isolation, action/H-approval preservation
```

**Structure Decision**: Backend-only extension of the existing `backend/src/app` layered architecture (`models` → `repositories` → `services` → `api/v1`) and `backend/tests/{unit,integration}`, preserving all existing Feature 001–008 modules and frontend dashboard code without modification.

## Complexity Tracking

No Constitution Check violations. No complexity exceptions required.
