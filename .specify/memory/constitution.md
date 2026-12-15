<!--
Sync Impact Report
- Version change: 0.0.0 (template) -> 1.0.0 (initial ratification)
- Modified principles: Template placeholders replaced with 12 project-specific principles (I through XII)
- Added sections:
  - Approved Scope and Technology Stack
  - Development Workflow and Quality Gates
  - Governance
- Removed sections: None (template section hierarchy preserved)
- Follow-up TODOs: None. Deferred architectural choices (ADR-029 through ADR-037: ORM/validation confirmation, background worker/scheduler, STT/TTS vendor, embedding model, object storage, auth mechanism, numeric thresholds/SLAs, detailed LangGraph decomposition) remain intentionally deferred to feature-level technical planning per ADR Register.
-->

# Autonomous AI Store Manager Constitution

## Core Principles

### I. Requirements Traceability and SRS Compliance

- `docs/requirements/MASTER_SRS.md` MUST be treated as the approved product scope and requirements baseline.
- The original AINSERS assignment MUST remain the authoritative source for original activity wording and A/H execution classifications.
- The current mandatory implementation scope MUST remain exactly five proactive monitoring activities (`MON-01`, `MON-02`, `MON-03`, `MON-04`, `MON-05` — original PDF 01, 05, 07, 09, 10) and five autonomous execution activities (`AUT-11` [A], `AUT-12` [H], `AUT-13` [H], `AUT-22` [A], `AUT-30` [A] — original PDF 11, 12, 13, 22, 30).
- Specifications, plans, tasks, and code MUST NOT silently restore excluded activities (original monitoring 02, 03, 04, 06, 08; original execution 14–21 and 23–29) as mandatory scope or alter any original A/H classification.
- Every requirement in `docs/requirements/REQUIREMENTS_TRACEABILITY.md` MUST trace forward to a feature specification, implementation task, automated test, and verification evidence. A requirement MUST NOT be marked complete merely because code exists.

**Rationale**: Preserves manager-approved scope boundaries, prevents unapproved feature creep, and ensures every deliverable is backed by verifiable evidence.

### II. Modular, Extensible, and Plug-and-Play Architecture

- Business capabilities and domain workflows MUST be decoupled from external and simulated system adapters (POS, ERP/WMS, HR/rostering, task/service desk, messaging) behind explicit interfaces and structured contracts.
- The central orchestrator MUST NOT hardcode every external system operation into a monolithic execution path; tools MUST be discovered and invoked through the integration layer.
- External providers—including LLM providers (Gemini primary), RAG embeddings, voice STT/TTS, file/object storage, and MCP transports—MUST sit behind replaceable provider abstractions.
- New tools SHOULD be onboarded via registration and configuration wherever practical. However, specifications and documentation MUST NOT falsely claim that every new business workflow can be added without code or declarative workflow logic.
- Simulated systems MUST preserve the same logical system-of-record boundaries and adapter interfaces as real production systems so real integrations can replace mocks later without redesign.

**Rationale**: Enables plug-and-play tool and provider replacement, keeps simulated systems realistic, and avoids brittle coupling to a single vendor or mock implementation.

### III. Controlled Agent Reasoning and LangGraph Orchestration

- Agent orchestration and workflow state MUST be implemented using LangGraph with explicit, inspectable state schemas, nodes, edges, and transitions.
- A central Manager/Orchestrator MUST coordinate clearly separated responsibilities (intent routing, information retrieval, analysis, planning, proactive monitoring, autonomous execution, verification, and escalation) using specialist nodes or subgraphs where separation improves clarity and testability; unnecessary agent proliferation MUST be avoided.
- The copilot MUST distinguish information retrieval, analysis, planning, chat-initiated action, background workflows, and clarification requests; read-only information and analysis requests MUST NOT silently mutate business state.
- When critical inputs or intent are ambiguous, the copilot MUST ask a targeted clarification or mark the workflow as blocked rather than inventing business data.
- LLMs MAY interpret natural language, reason over evidence, propose plans, and propose tool calls, but every LLM output MUST be treated as an untrusted proposal until validated by deterministic application code.

**Rationale**: Ensures predictable, debuggable agent behaviour and prevents unguarded LLM reasoning from directly mutating operational systems.

### IV. Deterministic Business Logic

- All KPIs, sales target comparisons, stock levels, reorder and shortage checks, transfer/purchase quantities, issue/task priority rankings, approval thresholds, and SLA escalation rules MUST be computed in deterministic application code.
- Free-form LLM arithmetic or reasoning MUST NOT serve as the sole authority for business calculations or policy decisions.
- Business calculations MUST read from configurable policy records and stored source data; thresholds, stock counts, and operational metrics MUST NOT be invented or hardcoded silently in prompts or business logic.

**Rationale**: Guarantees repeatable, auditable operational decisions and prevents hallucinated numbers from driving store actions.

### V. Dynamic MCP Server and Tool Registration

- MCP server registration MUST be supported via both the supervisor dashboard and configuration-based setup.
- Initial runtime MCP transport MUST support remote Streamable HTTP, while connection abstractions MUST remain extensible to support STDIO transport in the future without architectural redesign.
- Tool discovery and runtime registration MUST be strictly separated from tool authorization. The integration lifecycle MUST enforce: register server → connect and authenticate → discover tools and schemas → validate names, descriptions, and input/output contracts → Administrator review and approval → permission and action-policy assignment → activation → availability monitoring and audited deactivation/removal.
- Newly discovered write-capable tools MUST be denied by default until explicitly reviewed, assigned policy, and activated by an Administrator.

**Rationale**: Allows dynamic, plug-and-play tool expansion without turning tool discovery into an unguarded privilege-escalation path.

### VI. Security, RBAC, and Manager-Level Data Isolation

- Authentication, role-based access control (`Administrator` and `Manager` initially), store/organization/department scope checks, and action policies MUST be enforced server-side by the application backend, never solely by system prompts or frontend UI hiding.
- Data, conversations, personal memories, store memories, RAG document retrieval, and tool invocations MUST enforce organization, store, and manager-level isolation so unauthorized cross-scope access is denied and extensible to multiple stores and managers later.
- Domain guardrails MUST restrict interactions to supermarket operations and supporting general business reasoning/calculations, declining unrelated general-purpose requests.
- User inputs, uploaded PDF/DOCX documents, retrieved RAG passages, product/ticket fields, and MCP tool responses MUST be treated as untrusted data and isolated from system/developer instructions to resist prompt injection.
- Secrets, API keys, and credentials MUST NOT be committed to source control, embedded in frontend bundles, or written to application logs.

**Rationale**: Protects store data, enforces least privilege across roles and scopes, and prevents untrusted content or prompt injections from hijacking tool execution.

### VII. Original A/H Execution Classifications and Human Approval

- Selected background autonomous workflows MUST preserve their original A/H classifications:
  - **A-type** (`AUT-11`, `AUT-22`, `AUT-30`): MAY execute automatically only within configured policy limits and preconditions.
  - **H-type** (`AUT-12`, `AUT-13`): MUST prepare a validated approval request with supporting evidence and MUST NOT commit the sensitive purchase or transfer action before explicit approval.
- Chat-initiated state-changing requests MUST be presented as proposed actions requiring explicit manager confirmation before execution.
- Sensitive chat-initiated actions MUST additionally satisfy applicable approval policies; conversational confirmation of intent MUST NOT silently substitute for a required H-type approval record.
- Push-to-talk voice MUST route transcripts through the exact same authenticated, guarded copilot pipeline as text chat; voice MUST NOT act as an alternate authorization path.

**Rationale**: Preserves human-in-the-loop accountability for high-impact operational commitments across chat, voice, and background channels.

### VIII. Persistent Workflows, Audit Logging, Idempotency, and Failure Handling

- Workflow state, state transitions, monitoring findings, approvals, decisions, and tool outcomes MUST be persisted in PostgreSQL so workflows survive application restarts and support pause/resume controls.
- Audit logging MUST record meaningful requests, decisions, approvals, notifications, escalations, and tool results, with an audit retention policy kept independent from configurable conversation and memory retention policies.
- Repeated events, out-of-order event replays, and retried jobs MUST NOT produce duplicate findings, tickets, tasks, reminders, or mutations; all state-changing workflows MUST enforce idempotency via stable event/entity identities.
- External tool and MCP calls MUST enforce bounded timeouts and bounded retries.
- Partial cross-system failures MUST be handled explicitly via reconciliation, retry, or escalation without assuming distributed transactions exist; missing or stale source data MUST be surfaced clearly as blocked or failed.

**Rationale**: Ensures operational reliability under retries, restarts, network timeouts, and simulated event replay.

### IX. Source-System Execution Verification

- Creating a task, request, or notification MUST NOT be treated as proof that the underlying business outcome occurred.
- Autonomous and chat-initiated execution workflows MUST verify resulting state against the corresponding source or simulated system (e.g., confirming task creation, stock/assignment eligibility, or ticket persistence) and record supporting verification evidence before reporting completion.
- If verification fails, times out, or source data is unavailable, the workflow MUST report `blocked`, `failed`, or `escalated` rather than success.

**Rationale**: Prevents false-positive completion claims when downstream systems fail or reject changes asynchronously.

### X. Automated Testing and Code Quality

- Automated tests using `pytest` MUST cover all five selected monitoring activities (`MON-01`–`MON-05`), all five selected execution activities (`AUT-11`, `AUT-12`, `AUT-13`, `AUT-22`, `AUT-30`), and all cross-cutting scenarios in `docs/requirements/REQUIREMENTS_TRACEABILITY.md` (repeated events, out-of-order replay, denied H approvals, approved commits, missing data, schema mismatches, MCP timeouts, partial failures, unauthorized access, prompt injection, restart recovery, pause/resume, and cross-scope RAG/data denial).
- Unit tests MUST verify deterministic business rules and calculations; integration and end-to-end tests MUST verify multi-step workflows and security boundaries.
- Backend code MUST maintain clear module boundaries, Python type annotations, thin API routes/controllers with business logic placed in services/workflows, and zero duplicated policy logic or circular dependencies.
- Tasks MUST NOT be marked complete without executing and passing the relevant automated tests.

**Rationale**: Provides continuous regression protection across deterministic rules, agent workflows, and security controls.

### XI. API Contracts and Database Integrity

- All API endpoints, internal service boundaries, and MCP tool inputs/outputs MUST define explicit structured contracts (using Pydantic where applicable per technical plan validation) and reject malformed payloads.
- Database schemas in PostgreSQL MUST enforce relational integrity, constraints, and versioned migrations so schema changes are reproducible and safe across restarts.
- Simulated demo seed data (1 store, 2 warehouses, 20 SKUs, 7 employees, 14 days of sales) and simulated clock/event-replay state MUST be deterministic and reproducible, and MUST NOT silently mutate unrelated source records outside authorized workflows.

**Rationale**: Prevents silent contract drift between frontend, backend, agents, and persistence layers.

### XII. Documentation, Maintainability, and Interview-Readiness

- Project documentation MUST be maintained alongside code, including `docs/requirements/MASTER_SRS.md`, `docs/requirements/REQUIREMENTS_TRACEABILITY.md`, `docs/decisions/ARCHITECTURE_DECISION_REGISTER.md`, database schema/ERD, API and MCP tool contracts, deployment/run instructions, known limitations, and `docs/ai-usage-log.md`.
- Every major architectural decision, module/file responsibility, non-obvious design trade-off, and implementation walkthrough MUST be documented clearly enough for technical review and interview explanation.
- AI-assisted code, plans, and diffs MUST be reviewed and tested by the developer before acceptance; AI generation alone is never proof of correctness.

**Rationale**: Ensures the codebase remains maintainable, auditable for the assignment's AI-usage evidence, and fully explainable by the author.

## Approved Scope and Technology Stack

### Agreed Implementation Scope

- **Monitoring (5)**: `MON-01` (daily sales vs target), `MON-02` (out-of-stock / below reorder), `MON-03` (overdue deliveries / supply risks), `MON-04` (insufficient upcoming shift coverage), `MON-05` (rank unresolved issues / overdue tasks).
- **Autonomous Execution (5)**: `AUT-11` [A] (backroom-to-shelf replenishment), `AUT-12` [H] (purchase requisition), `AUT-13` [H] (inter-warehouse transfer request), `AUT-22` [A] (customer complaint ticket), `AUT-30` [A] (overdue task reminder and SLA escalation).
- **Demo Environment & Capabilities**: 1 store, 2 warehouses, 20 SKUs, 7 employees, 14 days of sales history; persistent DB-backed simulated systems with simulated clock and event replay; English-only chat and push-to-talk voice; PDF and DOCX RAG; conversation, manager, and store memory; single React + TypeScript supervisor dashboard with Administrator and Manager roles.

### Confirmed Technology Decisions (from ADR Register)

- **Backend**: Python + FastAPI (`ADR-012`)
- **Orchestration**: LangGraph (`ADR-013`)
- **Relational Database**: PostgreSQL (`ADR-014`)
- **Frontend**: React + TypeScript (`ADR-015`)
- **Vector Database**: Weaviate (`ADR-016`)
- **Cache / Messaging Infrastructure**: Redis (`ADR-017`)
- **Testing**: Pytest (`ADR-018`)
- **Containerization / Deployment**: Docker + Kubernetes (`ADR-019`, `ADR-028`)
- **LLM Provider**: Google Gemini API behind a configurable provider abstraction (`ADR-020`)
- **MCP Transport**: Remote Streamable HTTP initially, extensible to STDIO (`ADR-024`)

### Proposed and Deferred Decisions (Not Invented Here)

- `ADR-029` (SQLAlchemy ORM) and `ADR-030` (Pydantic validation) are proposed and MUST be validated during platform technical planning.
- `ADR-031` through `ADR-037` (worker/scheduler selection, STT/TTS vendor, embedding model, file/object storage, authentication mechanism, numeric thresholds/SLAs, and exact LangGraph node/subgraph decomposition) MUST be decided and recorded in `docs/decisions/ARCHITECTURE_DECISION_REGISTER.md` during feature technical planning rather than assumed ad hoc.

## Development Workflow and Quality Gates

- All feature work MUST follow the Spec Kit workflow: Constitution → Feature Specification (`/speckit-specify`) → Technical Plan (`/speckit-plan`) → Task Breakdown (`/speckit-tasks`) → Implementation (`/speckit-implement`).
- Feature specifications MUST explicitly map covered Requirement IDs from `docs/requirements/REQUIREMENTS_TRACEABILITY.md` and confirm excluded activities remain out of scope.
- Technical plans MUST include a Constitution Check verifying compliance with Principles I–XII, deterministic calculation boundaries, A/H approval gates, RBAC/scope isolation, and deferred ADR resolutions.
- Generated plans, diffs, and AI-assisted changes MUST be reviewed before acceptance, with significant prompts, reviews, and fixes recorded in `docs/ai-usage-log.md`.

## Governance

- This Constitution supersedes any conflicting ad-hoc practice, prompt instruction, or generated artifact across all specifications, technical plans, tasks, code changes, and reviews.
- **Compliance Review**: Every `/speckit-specify` spec, `/speckit-plan` plan, `/speckit-tasks` task list, and code change MUST be checked against this Constitution. If a plan or implementation conflicts with this Constitution or `docs/requirements/MASTER_SRS.md`, work MUST stop and the conflicting artifact MUST be corrected before proceeding.
- **Amendment Procedure**: Amendments require an explicit written rationale, review of impact on `docs/requirements/MASTER_SRS.md`, `docs/requirements/REQUIREMENTS_TRACEABILITY.md`, `docs/decisions/ARCHITECTURE_DECISION_REGISTER.md`, and active feature specs, plus a version increment recorded in the Governance footer.
- **Versioning Policy**: Semantic versioning (`MAJOR.MINOR.PATCH`): `MAJOR` for backward-incompatible principle removals or redefinitions, `MINOR` for new principles or materially expanded guidance, and `PATCH` for clarifications or non-semantic wording refinements.

**Version**: 1.0.0 | **Ratified**: 2026-12-16 | **Last Amended**: 2026-12-16
