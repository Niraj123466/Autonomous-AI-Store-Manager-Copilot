# Feature Specification: Manager & Store Memory

**Feature Branch**: `009-memory`  
**Created**: 2026-12-17  
**Status**: Draft  
**Input**: User description: "Feature 009 — Manager & Store Memory (Basic Memory Only) for the Autonomous AI Store Manager project."

## User Scenarios & Testing *(mandatory)*

### User Story 1 - Manager Saves and Uses Personal Preferences Across Conversations (Priority: P1)

A store manager saves personal working preferences (such as preferred response format, summary style, or focus areas) using their existing profile preferences. When the manager starts a new Copilot conversation, the Copilot automatically retrieves those personal preferences and tailors its responses accordingly—without ever exposing those preferences to other managers.

**Why this priority**: Personalizing Copilot interactions across separate conversations is the core value of manager memory and directly reuses existing preference capabilities.

**Independent Test**: Can be tested by saving a preference for Manager A, starting a brand-new conversation as Manager A, verifying the Copilot's response reflects the saved preference, and verifying Manager B cannot see or receive Manager A's preference.

**Acceptance Scenarios**:

1. **Given** Manager A has saved a personal preference (e.g., concise bulleted summaries), **When** Manager A starts a new conversation and asks an operational question, **Then** the Copilot incorporates Manager A's preference into its response context.
2. **Given** Manager A has saved personal preferences and Manager B is in the same store or organization, **When** Manager B views preferences or starts a conversation with the Copilot, **Then** Manager A's personal preferences are never exposed to or applied for Manager B.
3. **Given** Manager A updates or clears a personal preference, **When** Manager A sends a message in a subsequent conversation, **Then** the Copilot uses the updated preference (or no longer applies the cleared preference).

---

### User Story 2 - Store Memory Persistence and Copilot Retrieval (Priority: P1)

An authorized user records store-specific facts and operational notes (for example, delivery dock hours, local vendor constraints, or recurring store procedures). Later, when a manager of that store starts a new conversation and asks a relevant question, the Copilot retrieves the relevant store memory and uses it alongside live operational data to answer accurately.

**Why this priority**: Store-level memory allows operational knowledge to persist across conversations and across sessions without repeating context every time.

**Independent Test**: Can be tested by creating a store memory entry for Store 1, starting a new conversation in Store 1, asking a question related to that fact, and confirming the Copilot's response reflects the stored fact while Store 2 cannot access Store 1's memory.

**Acceptance Scenarios**:

1. **Given** a store memory fact is saved for Store 1 (e.g., "Dairy deliveries arrive at the rear dock before 06:00"), **When** a manager of Store 1 starts a new conversation and asks about dairy delivery scheduling, **Then** the Copilot retrieves that store memory and includes it in its response context.
2. **Given** Store 1 and Store 2 belong to the same or different organizations, **When** a manager of Store 2 starts a conversation or queries store memories, **Then** Store 1's memories are never retrieved or accessible to Store 2.
3. **Given** a store memory states a past note that conflicts with current live operational data (such as current stock count) or system policy, **When** the Copilot responds, **Then** live operational data and system policy take precedence over the stored memory.

---

### User Story 3 - Store Memory Management (View, Add, Update, Delete) (Priority: P2)

Authorized users can view, add, update, and delete store memory records for their permitted scope so store facts remain accurate and stale or incorrect notes can be corrected or removed.

**Why this priority**: Without basic lifecycle management, stored operational notes would become stale or uncorrectable over time.

**Independent Test**: Can be tested by creating a store memory record, listing and viewing it, updating its content, and deleting it, while verifying unauthorized roles or cross-tenant users are denied.

**Acceptance Scenarios**:

1. **Given** an authorized user for Store 1, **When** they add a new store memory with a category/key and content, **Then** the record is persisted and visible in Store 1's memory list.
2. **Given** an existing store memory record in Store 1, **When** an authorized user updates its content or active status, **Then** subsequent Copilot conversations reflect the updated record.
3. **Given** an existing store memory record in Store 1, **When** an authorized user deletes it, **Then** it is no longer returned in memory listings or retrieved by the Copilot.
4. **Given** a user from another organization or an unauthorized store, **When** they attempt to view, add, update, or delete Store 1's memories, **Then** the system denies the request and records an authorization denial event.

---

### User Story 4 - Preservation of Conversation History, Guardrails, and Approval Lifecycles (Priority: P2)

Integrating manager preferences and store memory into the Copilot keeps short-term conversation history separate from long-term memory and preserves all existing Copilot behaviors, including domain guardrails, prompt-injection isolation, read-only vs. write action separation, action confirmation proposals, and human approval workflows.

**Why this priority**: Memory must enhance responses without weakening safety boundaries, human-in-the-loop approvals, or existing conversation history behavior.

**Independent Test**: Can be tested by running existing Copilot conversation, action proposal, H-type approval, and guardrail scenarios with active manager and store memories present, verifying all existing behaviors remain intact.

**Acceptance Scenarios**:

1. **Given** a manager has active preferences and store memories, **When** they send an out-of-domain request, **Then** the Copilot still declines the request under domain guardrails.
2. **Given** a store memory or preference contains text attempting to override system instructions or trigger an unauthorized action, **When** the Copilot retrieves that memory, **Then** the memory is treated strictly as untrusted context data and cannot bypass system rules, action confirmation, or H-type approval requirements.
3. **Given** a manager requests a state-changing action in chat while memories are active, **When** the Copilot responds, **Then** it still produces an explicit confirmation proposal (and H-type approval where applicable) rather than executing changes silently.

---

### Edge Cases

- What happens when a user has no saved preferences and the store has no saved memories? The Copilot operates normally using conversation history and live operational tools without error.
- What happens when a store has many memory records? Retrieval bounds the number of injected memory items (and/or filters by simple keyword/recency matching) so response context remains focused and within safe size limits.
- What happens when a memory record is marked inactive or deleted? It is excluded from Copilot retrieval and standard active listings.
- What happens when a manager attempts to create or access memory for a different store or organization? The request is rejected with a forbidden error and audited.
- What happens when a user submits an empty, oversized, or malformed memory payload? The system rejects the request with a clear validation error.
- What happens when a conversation expires under Feature 004's configurable conversation retention policy? Conversation messages are subject to conversation retention, while long-term store memories (which persist until manually updated or deleted), manager preferences, and audit logs remain unaffected and governed independently.

## Requirements *(mandatory)*

### Functional Requirements

- **FR-001**: System MUST persist manager-specific preferences using the existing Feature 001 user preferences capability rather than duplicating preference storage, and MUST preserve Feature 001's existing preferences endpoints and behavior unchanged.
- **FR-002**: System MUST restrict personal preferences in Feature 009 memory APIs and Copilot retrieval so they are strictly owner-only—exposing and applying only the requesting user's own personal preferences and never exposing another manager's private preferences.
- **FR-003**: System MUST persist store-specific facts and operational notes (store memory) scoped to a single organization and store.
- **FR-004**: System MUST enforce strict organization and store-level isolation on all store memory operations and Copilot retrieval, denying any cross-organization or cross-store access.
- **FR-005**: System MUST enforce role-based authorization for store memory management: Managers MUST be permitted to view, add, update, and delete store memories only for their assigned store, while Administrators MUST be permitted to view, add, update, and delete store memories across any store within their organization.
- **FR-006**: System MUST provide operations to view (list/get), add, update, and delete permitted store memory records, with input validation rejecting empty or invalid payloads.
- **FR-007**: System MUST integrate retrieval of the authenticated user's own personal preferences and the active store's relevant memories into the Copilot turn workflow.
- **FR-008**: System MUST retrieve store memories using basic, deterministic matching (such as keyword/recency filtering without vector embeddings or semantic search) and include retrieved memories as context when generating Copilot responses.
- **FR-009**: System MUST keep short-term conversation history separate from long-term manager preferences and store memory, without automatically extracting memories from conversation transcripts.
- **FR-010**: System MUST treat retrieved manager preferences and store memories as untrusted data isolated from system instructions so injected text cannot override system policies, domain guardrails, live source-of-truth data, or authorization checks.
- **FR-011**: System MUST preserve all existing Feature 004 Copilot workflows without unnecessary modification, including read-only vs. write separation, action confirmation proposals, and H-type approval lifecycles.
- **FR-012**: System MUST persist store memory records indefinitely until manually updated or deleted, reuse Feature 004's existing configurable conversation retention for conversation history, and keep audit retention strictly separate so expiring conversations or deleted memories never delete audit records.
- **FR-013**: System MUST record audit events for store memory mutations and denied cross-scope or unauthorized memory access attempts.

### Requirements Traceability & Scope Boundaries

- **Covered Traceability IDs**:
  - `MEM-01` (Conversation memory): Preserved from Feature 004 and kept distinct from long-term memory.
  - `MEM-02` (Manager preference memory): Reuses Feature 001 user preferences (preserving existing Feature 001 endpoints) and integrates owner-only preference retrieval into Copilot context.
  - `MEM-03` (Store memory): Basic persistence, management, tenant isolation, and deterministic retrieval in Copilot.
  - `MEM-04` (Configurable retention; separate audit retention): Reuses Feature 004's configurable conversation retention while keeping audit retention separate; store memory persists until manually updated or deleted (automatic store-memory expiration/TTL deferred).
- **Explicitly Deferred (Out of Scope for Feature 009)**:
  - Automatic memory extraction from conversations.
  - Automatic store-memory expiration and configurable store-memory TTL.
  - Vector embeddings or vector database (Weaviate) integration.
  - Semantic memory search or advanced relevance ranking.
  - Complex memory summarization.
  - Advanced memory management UI.
  - Voice integration (`010-voice`) and RAG document knowledge (`008-rag`).
  - Excluded assignment activities (monitoring 02, 03, 04, 06, 08; autonomous execution 14–21, 23–29) remain out of scope.

### Key Entities *(include if feature involves data)*

- **Manager Preferences** *(existing)*: Per-user key-value preference profile owned by an individual user, isolated per user, and used to personalize Copilot responses.
- **Store Memory**: A persistent, store-scoped operational fact or note belonging to one organization and one store that persists until manually updated or deleted. Key attributes include identifier, organization scope, store scope, category or topic label, content/note text, active/status flag, creator/updater attribution, and creation/update timestamps.
- **Conversation & Conversation Message** *(existing)*: Short-term multi-turn chat history owned by a user within an organization and store, kept separate from long-term Store Memory and Manager Preferences.

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**: A manager can save a personal preference or store memory fact, start a new conversation, and observe the Copilot reflecting that saved information in its response in 100% of verified test scenarios.
- **SC-002**: 100% of cross-organization, cross-store, and cross-manager unauthorized memory access attempts are blocked and audited.
- **SC-003**: Existing Copilot workflows—including domain guardrails, prompt-injection isolation, action confirmation proposals, and H-type approval lifecycles—continue to pass 100% of existing regression tests with memory integration enabled.
- **SC-004**: Retrieving and injecting manager preferences and store memories adds negligible overhead to a Copilot turn (under 50 milliseconds for memory lookup under normal demo data volumes).
- **SC-005**: Audit records remain intact when conversation history or store memory records expire or are deleted.

## Assumptions

- The existing authentication, organization/store scoping, and user preference mechanisms from Feature 001 are already operational and will be reused.
- The existing conversational Copilot workflow and conversation history persistence from Feature 004 are already operational and will be extended without breaking existing contracts.
- Basic memory retrieval uses deterministic filtering (e.g., store scope, active status, recency, and simple keyword matching) rather than vector similarity or LLM-based extraction.
- No new frontend UI screens are required for Feature 009; memory management is exposed through backend service/API capabilities and consumed by the Copilot.

