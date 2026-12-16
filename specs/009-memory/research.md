# Research & Technical Decisions: Feature 009 — Manager & Store Memory

**Feature**: `009-memory` | **Date**: 2026-12-17

## 1. Reusing Feature 001 Manager Preferences

- **Decision**: Reuse `User.preferences_json` (JSONB column on `users`) and the existing `PreferencesResponse` / `UpdatePreferencesRequest` Pydantic schemas from `app.schemas.preferences`. Expose strictly owner-only `/api/v1/memory/preferences` (`GET` and `PATCH`) endpoints for the memory API surface while leaving Feature 001's `/api/v1/users/me/preferences` and `/api/v1/users/{user_id}/preferences` completely untouched.
- **Rationale**: Avoids duplicating preference storage or breaking Feature 001's existing RBAC tests (`users.py`), while guaranteeing that Feature 009's memory endpoints and Copilot retrieval only ever read/write the authenticated caller's own preferences (`ctx.user.preferences_json`).
- **Alternatives Considered**:
  - Creating a separate `manager_memories` table: Rejected because Feature 009 is explicitly scoped to basic memory and requires reusing Feature 001 preferences infrastructure without duplication.
  - Modifying Feature 001's `GET /api/v1/users/{user_id}/preferences`: Rejected to preserve Feature 001 backward compatibility.

## 2. Store Memory Persistence & Schema Design

- **Decision**: Add a single PostgreSQL table `store_memories` via Alembic migration `0007_manager_store_memory.py` (revising `0006_autonomous_execution`), with composite foreign key `fk_store_memories_org_store` referencing `stores(organization_id, id)` (`ON DELETE RESTRICT`).
- **Rationale**: Matches the exact multi-tenant integrity pattern used in `conversations`, `policy_records`, and `monitoring_findings` (`organization_id` + `store_id` composite FK guarantees a store memory cannot reference a store from another organization).
- **Alternatives Considered**:
  - Storing store memories inside `PolicyRecord`: Rejected because `PolicyRecord` is a singleton key-value configuration table (`uq_policy_records_scope_key`) meant for deterministic business policies, whereas store memories are multiple operational notes/facts with titles, categories, active flags, and creator/updater attribution.

## 3. Deterministic Retrieval Without Vector Search

- **Decision**: Implement deterministic keyword-overlap + recency ranking in `MemoryService` using SQLAlchemy queries filtered by `(organization_id, store_id, is_active=True)`, ordered by keyword match score against `(title, category, content)` and `updated_at DESC`, capped at `limit=5` records and `MAX_MEMORY_CONTEXT_CHARS=4000`.
- **Rationale**: Explicitly satisfies the basic memory constraint (no Weaviate, no embeddings, no semantic search), keeps lookup latency well under 50ms on demo data volumes, and produces deterministic, testable results.
- **Alternatives Considered**:
  - PostgreSQL `pg_trgm` or full-text `tsvector` GIN index: Unnecessary complexity for demo scale (tens of notes per store); simple Python token overlap over store-scoped active records is portable, transparent, and easy to unit test.

## 4. LangGraph Copilot Integration & Prompt-Injection Isolation

- **Decision**: Extend `CopilotState` and `CopilotGraph.run_turn(...)` with an optional `memory_context: dict[str, Any] | None = None` parameter (defaulting to `None` / `{}`). In `CopilotService.submit_message`, load `memory_context` via `MemoryService.retrieve_copilot_memory_context(...)` and pass it into `graph.run_turn(...)`. Inside `CopilotGraph`, wrap `memory_context` with `wrap_untrusted_data(..., source="memory_context")` and scan it with `detect_prompt_injection_signals(...)`.
- **Rationale**: Keeps `CopilotGraph.run_turn(...)` backward-compatible with all existing Feature 004 unit/integration tests, keeps short-term `history` separate from long-term `memory_context`, and enforces Constitution Principle VI (`SEC-02`) by isolating memory as untrusted data so it can never override system instructions, live tool data, or A/H approval lifecycles.
- **Alternatives Considered**:
  - Injecting memory into `ConversationMessage` history: Rejected because conversation history and long-term memory must remain strictly separate (`MEM-01` vs. `MEM-02`/`MEM-03`).
  - Exposing memory as an LLM-callable MCP/read tool: Rejected for basic scope because deterministic pre-turn retrieval guarantees preferences and relevant store facts are always available without extra LLM tool-call round trips.

## 5. Retention & Audit Separation

- **Decision**: `store_memories` records persist indefinitely until manually updated or deleted (hard delete or `is_active=False` toggle on update; `DELETE` removes the row while preserving `AuditLog` entries). Feature 004's `copilot.conversation_retention_days` remains unchanged, and `AuditLog` remains independent.
- **Rationale**: Matches `Q3: C` and `MEM-04` basic scope requirements, ensuring store operational facts do not unexpectedly expire while keeping audit history intact.

