# Tasks: Feature 009 — Manager & Store Memory

**Input**: Design documents from `/specs/009-memory/`  
**Prerequisites**: `plan.md`, `spec.md`, `research.md`, `data-model.md`, `contracts/memory-api.md`, `quickstart.md`

**Tests**: Included per `plan.md` and Constitution Principle X (unit, integration, RBAC/isolation, and regression tests).

**Organization**: Tasks are grouped by user story (`US1`–`US4`) to enable independent implementation and verification of each story.

## Format: `[ID] [P?] [Story] Description`

- **[P]**: Can run in parallel (different files, no dependencies on incomplete tasks)
- **[Story]**: User story label (`US1`, `US2`, `US3`, `US4`) — omitted for Setup, Foundational, and Polish phases
- All file paths are relative to the repository root

---

## Phase 1: Setup (Baseline Verification)

**Purpose**: Confirm baseline environment, migrations, and existing Feature 001/004 test suite pass before Feature 009 changes.

- [X] T001 Verify Alembic migration state (`0006_autonomous_execution` head) and baseline `pytest` pass for Feature 001/004 tests in `backend/`

---

## Phase 2: Foundational (Blocking Prerequisites)

**Purpose**: Core database schema, domain exceptions, schemas, repository, and router registration required before any user story.

**⚠️ CRITICAL**: No user story work can begin until this phase is complete.

- [X] T002 [P] Add `MemoryError`, `MemoryForbiddenError`, `MemoryNotFoundError`, and `MemoryValidationError` exceptions in `backend/src/app/adapters/exceptions.py`
- [X] T003 [P] Create `StoreMemory` ORM model with `StoreMemory.id`, `StoreMemory.organization_id`, `StoreMemory.store_id`, `StoreMemory.category`, `StoreMemory.title`, `StoreMemory.content`, `StoreMemory.is_active`, `StoreMemory.created_by_user_id`, `StoreMemory.updated_by_user_id`, `StoreMemory.created_at`, and `StoreMemory.updated_at` (including `fk_store_memories_org_store`, check constraints, and `ix_store_memories_org_store_active` per `specs/009-memory/data-model.md`) in `backend/src/app/models/store_memory.py`
- [X] T004 Export `StoreMemory` in `backend/src/app/models/__init__.py` (depends on T003)
- [X] T005 Create Alembic migration `0007_manager_store_memory` revising `0006_autonomous_execution` for `store_memories` table in `backend/alembic/versions/0007_manager_store_memory.py` (depends on T003)
- [X] T006 [P] Create Pydantic schemas `StoreMemoryCreate`, `StoreMemoryUpdate`, `StoreMemoryOut`, and `StoreMemoryListOut` enforcing field validation (`StoreMemory.category`, `StoreMemory.title`, `StoreMemory.content`, `StoreMemory.is_active` per `specs/009-memory/data-model.md`) in `backend/src/app/schemas/memory.py` and export in `backend/src/app/schemas/__init__.py`
- [X] T007 [P] Implement `StoreMemoryRepository` with scoped list, get-by-id, create, update, and delete operations in `backend/src/app/repositories/store_memory_repository.py` and export in `backend/src/app/repositories/__init__.py`
- [X] T008 Create `MemoryService` skeleton with input sanitization/validation helpers and `retrieve_copilot_memory_context` interface in `backend/src/app/services/memory_service.py` (depends on T002, T006, T007)
- [X] T009 Create `memory` API router and register it under `/api/v1` in `backend/src/app/api/v1/memory.py` and `backend/src/app/api/router.py` (depends on T008)

**Checkpoint**: Foundation ready — database migration, ORM model, repository, schemas, and router skeleton are in place.

---

## Phase 3: User Story 1 — Manager Saves and Uses Personal Preferences Across Conversations (Priority: P1) 🎯 MVP

**Goal**: Allow managers to save/read their own personal preferences via `/api/v1/memory/preferences` (reusing Feature 001 `User.preferences_json` without altering `/api/v1/users/...` behavior) and automatically inject only the requesting user's preferences into new Copilot conversations.

**Independent Test**: Save a preference for Manager A via `PATCH /api/v1/memory/preferences`, start a new conversation as Manager A, verify Copilot receives Manager A's preference in `memory_context`, and verify Manager B cannot see or receive Manager A's preference.

### Tests for User Story 1

- [X] T010 [P] [US1] Add unit tests for owner-only preference extraction and bounding in `backend/tests/unit/test_memory_service.py`
- [X] T011 [P] [US1] Add integration tests for `GET`/`PATCH /api/v1/memory/preferences` owner-only isolation and Feature 001 `/users/.../preferences` preservation in `backend/tests/integration/test_memory_api_and_rbac.py`

### Implementation for User Story 1

- [X] T012 [US1] Implement `get_own_preferences` and `update_own_preferences` in `backend/src/app/services/memory_service.py` reusing `User.preferences_json`
- [X] T013 [US1] Implement `GET /api/v1/memory/preferences` and `PATCH /api/v1/memory/preferences` (strictly owner-only using `PreferencesResponse` and `UpdatePreferencesRequest`) in `backend/src/app/api/v1/memory.py` (depends on T012)
- [X] T014 [US1] Extend `CopilotState` and `CopilotGraph.run_turn` with optional `memory_context: dict[str, Any] | None = None` and inject wrapped `<untrusted_data source="memory_context">` in `backend/src/app/services/copilot_graph.py`
- [X] T015 [US1] Update `CopilotService.submit_message` to retrieve owner-only manager preferences via `MemoryService` and pass `memory_context` to `CopilotGraph.run_turn` in `backend/src/app/services/copilot_service.py` (depends on T012, T014)

**Checkpoint**: User Story 1 (MVP) is complete and independently testable — manager preferences persist across conversations and remain strictly private to the owner.

---

## Phase 4: User Story 2 — Store Memory Persistence and Copilot Retrieval (Priority: P1)

**Goal**: Enable deterministic keyword/recency retrieval of active, store-scoped operational facts from `store_memories` and inject them into Copilot responses with strict `(organization_id, store_id)` isolation.

**Independent Test**: Persist a `StoreMemory` record for Store 1, start a new Copilot conversation for Store 1, verify the relevant fact is retrieved and reflected in the Copilot response, and verify Store 2 never receives Store 1's memories.

### Tests for User Story 2

- [X] T016 [P] [US2] Add unit tests for deterministic keyword-overlap + recency scoring, `limit=5` / `MAX_MEMORY_CONTEXT_CHARS=4000` bounding, and inactive-record exclusion in `backend/tests/unit/test_memory_service.py`
- [X] T017 [P] [US2] Add integration tests for cross-conversation StoreMemory recall and cross-store/cross-org retrieval isolation in `backend/tests/integration/test_copilot_memory_integration.py`

### Implementation for User Story 2

- [X] T018 [US2] Implement deterministic keyword-overlap + recency retrieval for active `StoreMemory` records in `MemoryService.retrieve_copilot_memory_context` in `backend/src/app/services/memory_service.py`
- [X] T019 [US2] Ensure `CopilotService.submit_message` passes `store_id=conv.store_id` when retrieving `memory_context` so Copilot receives both owner preferences and active store memories in `backend/src/app/services/copilot_service.py` (depends on T018)

**Checkpoint**: User Stories 1 and 2 work together — Copilot retrieves both manager preferences and relevant store facts across conversations.

---

## Phase 5: User Story 3 — Store Memory Management (View, Add, Update, Delete) (Priority: P2)

**Goal**: Provide `/api/v1/memory/stores` endpoints to view, add, update, and delete store memory records with Manager (assigned store) and Administrator (organization stores) RBAC, strict tenant isolation, validation, and audit logging.

**Independent Test**: Create, list, get, update, and delete a store memory record as a Manager for their assigned store and as an Administrator across organization stores; verify cross-store/cross-org attempts return `403`/`404` and write `authz.denied` audit logs.

### Tests for User Story 3

- [X] T020 [P] [US3] Add integration tests for `GET`/`POST /api/v1/memory/stores` and `GET`/`PATCH`/`DELETE /api/v1/memory/stores/{memory_id}`, RBAC (Manager assigned store vs. Admin org stores), validation errors, and `AuditLog` persistence after deletion in `backend/tests/integration/test_memory_api_and_rbac.py`

### Implementation for User Story 3

- [X] T021 [US3] Implement `list_store_memories`, `get_store_memory`, `create_store_memory`, `update_store_memory`, and `delete_store_memory` with RBAC scope checks and `AuditLog` recording (`store_memory.created`, `store_memory.updated`, `store_memory.deleted`, `authz.denied`) in `backend/src/app/services/memory_service.py`
- [X] T022 [US3] Implement `GET /api/v1/memory/stores`, `POST /api/v1/memory/stores`, `GET /api/v1/memory/stores/{memory_id}`, `PATCH /api/v1/memory/stores/{memory_id}`, and `DELETE /api/v1/memory/stores/{memory_id}` in `backend/src/app/api/v1/memory.py` (depends on T021)

**Checkpoint**: User Story 3 is complete — authorized Managers and Administrators can manage store memories end-to-end with full auditability and isolation.

---

## Phase 6: User Story 4 — Preservation of Conversation History, Guardrails, and Approval Lifecycles (Priority: P2)

**Goal**: Guarantee that long-term memory remains separate from `ConversationMessage` history, retrieved memory is treated as untrusted data (prompt-injection resistant), and all existing Feature 004 guardrails, action confirmation proposals, and H-type approval lifecycles remain intact.

**Independent Test**: Run Copilot turns with active memories containing prompt-injection text, out-of-domain prompts, and state-changing action requests; verify injection signals are audited, domain guardrails hold, and `ActionProposal` / `HApprovalRequest` flows behave identically to Feature 004.

### Tests for User Story 4

- [X] T023 [P] [US4] Add integration tests verifying conversation history separation, prompt-injection isolation in retrieved memories, domain guardrail preservation, and `ActionProposal` / `HApprovalRequest` preservation with active memories in `backend/tests/integration/test_copilot_memory_integration.py`

### Implementation for User Story 4

- [X] T024 [US4] Scan retrieved `memory_context` with `detect_prompt_injection_signals` and enforce explicit untrusted-data system instruction boundaries in `backend/src/app/services/copilot_graph.py`
- [X] T025 [US4] Verify `CopilotService.submit_message` does not persist injected `memory_context` into `ConversationMessage` rows and preserves `ActionProposal` / `HApprovalRequest` creation in `backend/src/app/services/copilot_service.py`

**Checkpoint**: All 4 user stories are complete, isolated, and verified against security and regression requirements.

---

## Phase 7: Polish & Cross-Cutting Concerns

**Purpose**: Final documentation, linting, type checking, migration verification, and full regression suite execution.

- [X] T026 [P] Update `docs/requirements/REQUIREMENTS_TRACEABILITY.md` (`MEM-01`–`MEM-04` verification evidence) after tests pass
- [X] T027 Run `alembic upgrade head`, full `backend/.venv/bin/pytest -q`, `backend/.venv/bin/ruff check src tests`, and `backend/.venv/bin/mypy src` per `specs/009-memory/quickstart.md`

---

## Dependencies & Execution Order

### Phase Dependencies

- **Setup (Phase 1)**: No dependencies — start immediately.
- **Foundational (Phase 2)**: Depends on Phase 1 — **BLOCKS** all user stories (`US1`–`US4`).
- **User Stories (Phases 3–6)**:
  - **US1 (Phase 3)**: Depends on Phase 2.
  - **US2 (Phase 4)**: Depends on Phase 2 and `CopilotGraph`/`CopilotService` hooks from US1 (T014, T015).
  - **US3 (Phase 5)**: Depends on Phase 2 (can run in parallel with US1/US2 after Phase 2).
  - **US4 (Phase 6)**: Depends on US1 and US2 memory injection hooks (T014, T015, T018, T019).
- **Polish (Phase 7)**: Depends on Phases 3–6 completion.

### Parallel Opportunities

- **Phase 2**: `T002` (exceptions), `T003` (ORM model), `T006` (schemas), and `T007` (repository) can run in parallel.
- **Phase 3 (US1)**: `T010` and `T011` (tests) can run in parallel before `T012`–`T015`.
- **Phase 4 (US2)**: `T016` and `T017` (tests) can run in parallel; US3 (`T020`–`T022`) can also be developed in parallel with US2.
- **Phase 7**: `T026` can run before final `T027` verification.

---

## Implementation Strategy

### MVP First (User Story 1 Only)

1. Complete Phase 1 (Setup) and Phase 2 (Foundational).
2. Complete Phase 3 (User Story 1 — owner-only manager preferences + Copilot injection).
3. Validate US1 independently via `test_memory_service.py` and `test_memory_api_and_rbac.py`.

### Incremental Delivery

1. Setup + Foundational → `store_memories` table + service/router skeleton ready.
2. Add US1 → Manager preferences work across Copilot conversations (MVP).
3. Add US2 → Store memory retrieval works across Copilot conversations.
4. Add US3 → Store memory CRUD + RBAC + audit logs complete.
5. Add US4 → Prompt-injection isolation & Feature 004 regression guarantees verified.
6. Polish → Traceability updated and full `pytest` / `ruff` / `mypy` pass.

