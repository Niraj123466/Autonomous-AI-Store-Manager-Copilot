# Software Requirements Specification (SRS)
## Autonomous AI Store Manager / Supermarket Operations Copilot

**Document status:** Baseline SRS updated with Revised Scope (2026-12-17)  
**Source baseline:** AINSERS / Talent Assessment — *Build an Autonomous Store Manager* (two-page assignment) plus manager-approved 5+5 activity clarifications and project-owner revised delivery scope (2026-12-17; see Section 21 & `ADR-046`).  
**Implementation approach:** Spec-Driven Development using GitHub Spec Kit in Google Antigravity IDE.

---

## 1. Purpose

This document defines the agreed product scope, functional requirements, constraints and acceptance expectations for the Autonomous AI Store Manager. It is the master requirements baseline from which feature-level Spec Kit specifications, technical plans, tasks and tests will be produced.

The copilot is an AI-powered operational coordination layer over existing supermarket systems. It is not a replacement POS, ERP, HR, warehouse or task-management application. For this assignment, those systems will be simulated using persistent database-backed implementations.

## 2. Product vision and objectives

The product is a general-purpose supermarket operations copilot that gives authorized managers a natural-language interface for store and business information, analysis, planning and controlled action. It must also proactively monitor store operations and execute permitted workflows in the background without waiting for a chat prompt.

The system should:

1. Retrieve operational and business information from connected systems.
2. Analyse data and explain findings with supporting evidence.
3. Prepare operational plans and recommendations.
4. Execute authorized operational actions through registered tools.
5. Proactively monitor scheduled and event-driven signals.
6. Track task/workflow progress, verify outcomes and escalate exceptions.
7. Retrieve company knowledge from approved documents.
8. Retain conversation context and permitted manager/store memories.
9. Support text chat and push-to-talk voice in English for the demo.
10. Be modular, configurable, containerized and deployable to Kubernetes.

## 3. Scope

### 3.1 In-scope for the current assignment

- **Implemented baseline (Features 001–007)**:
  - Five proactive monitoring activities (`MON-01`–`MON-05`) and five autonomous execution activities (`AUT-11`, `AUT-12`, `AUT-13`, `AUT-22`, `AUT-30`) preserving original A/H classifications.
  - One store, two warehouses, twenty SKUs, seven employees and fourteen days of sales data.
  - Database-backed simulated POS, ERP/purchasing, inventory/WMS, HR/rostering, task/service desk, customer service and messaging capabilities, plus event replay and simulated clock.
  - Central manager/orchestrator (LangGraph) coordinating information, analysis, planning and action request handling with Gemini provider abstraction.
  - Dynamic tool registry and administrator-controlled remote MCP server registration using Streamable HTTP.
  - Domain guardrails, prompt-injection defences, authentication, authorization and approval enforcement.
  - Single React + TypeScript supervisor dashboard (`007-supervisor-dashboard`), chat, approval handling, audit logs, MCP governance, user management, pause/resume controls, and a Coming Soon Documents placeholder.
- **Reduced-scope remaining work (Features 009 & 011)**:
  - Feature 009 (`009-memory`): Basic conversation, manager, and store memory implementation only.
  - Feature 011 (`011-deployment`): Local demo setup and essential documentation only (no production Kubernetes deployment).

### 3.2 Out of scope / Deferred from current delivery (retained for future architecture)

- The remaining five monitoring activities and fifteen execution activities not selected for this implementation.
- Real connections to production supermarket POS/ERP/HR/CRM systems; simulated systems are required for the assignment.
- **Feature 008 — RAG & Document Knowledge (`RAG-01`–`RAG-04`)**: Deferred; do not implement in the current delivery (dashboard `/documents` displays a Coming Soon placeholder).
- **Feature 010 — Voice Interaction (`VOI-01`)**: Deferred; English push-to-talk STT/TTS and real-time voice are not implemented in the current delivery.
- **Production Kubernetes deployment (`DEP-02`)**: Deferred; local demo setup only.
- Non-English user interaction, MCP STDIO transport, additional document formats beyond PDF/DOCX, and multiple live stores/organizations in the demo.

### 3.3 Product boundary

The copilot orchestrates existing business systems and accesses them through reusable adapters, REST interfaces or MCP tools. It must not rebuild the systems of record. Simulated adapters must preserve the same conceptual boundary so real systems can replace mock implementations later.

## 4. Users and roles

### 4.1 Administrator

The Administrator can:
- Manage manager accounts and system users.
- Register, configure, review, approve, activate, deactivate and remove MCP server/tool integrations.
- Configure global policies, thresholds and action permissions.
- Manage organization-wide documents and knowledge sources.
- Access authorized operational data and system activity.
- Review audit events and system health.

### 4.2 Manager

The Manager can:
- Interact with the copilot through chat and push-to-talk voice.
- Retrieve and analyse authorized store/business data.
- Request plans and recommendations.
- Initiate chat actions, subject to confirmation and policy enforcement.
- Review and decide approval requests within their authority.
- View findings, tasks, workflows, audit information allowed by policy and operational summaries.
- Upload/manage store-scoped documents where authorized.
- Pause and resume autonomous operations within permitted scope.
- View and manage their own personal memory.

### 4.3 Demo user configuration

The demonstration uses one store and one manager. An Administrator role must also exist for configuration and tool/document management. The underlying data model and authorization design should permit additional managers and stores in future without redesign.

## 5. Request types and interaction behaviour

The copilot must distinguish the manager's intent instead of treating every message as an action request.

### 5.1 Information retrieval

Read-only retrieval of live/simulated business information. No write action is performed merely because data was requested.

Examples: yesterday's sales, current inventory, pending tickets, staff on shift.

### 5.2 Analysis and reasoning

Retrieve relevant data, calculate deterministic KPIs where applicable, analyse trends and present evidence-backed findings. Analysis must not silently initiate operational changes.

Examples: sales trend analysis, average basket value, supplier delivery performance, category comparison.

### 5.3 Planning and recommendation

Prepare a proposed plan, steps, dependencies and required approvals. Preparing a plan is not the same as executing it.

### 5.4 Chat-initiated action

A chat request that changes business state must be presented as a proposed action and require manager confirmation before execution. Sensitive actions must additionally follow the applicable approval policy. A confirmation of intent must not silently substitute for an H-type approval record.

### 5.5 Background autonomous workflows

The original PDF's A/H classification applies to the selected scheduled/event-driven assignment workflows:
- A: execute automatically within configured policy.
- H: prepare an approval request; do not commit the sensitive action before approval.

Background activity triggers must be data-, event- or schedule-driven, not dependent on a chat prompt.

### 5.6 Clarification

When critical inputs or intent are ambiguous, the copilot must ask a targeted clarification or mark the workflow as blocked. It must not invent missing business data.

## 6. Current-scope mandatory monitoring activities

The manager confirmed reducing proactive monitoring from ten activities to five. The following five are selected for the current implementation. Activity wording follows the original assignment.

| ID | Original no. | Selected activity | Expected outcome |
|---|---:|---|---|
| MON-01 | 01 | Compare daily sales against target and flag significant shortfalls. | A scheduled/event-driven evaluation compares sales with the configured target/threshold and records an evidence-backed finding when warranted. |
| MON-02 | 05 | Detect out-of-stock and below-reorder-level products. | Evaluate stock by relevant location against configured availability/reorder rules and persist findings. |
| MON-03 | 07 | Detect overdue deliveries and incoming supply risks. | Evaluate expected delivery dates/status and identify overdue or at-risk inbound supply with evidence. |
| MON-04 | 09 | Detect upcoming shifts with insufficient staff coverage. | Compare scheduled staffing/availability with configured coverage requirements and record gaps. |
| MON-05 | 10 | Rank unresolved issues and overdue tasks by urgency and impact. | Calculate a configurable priority ordering using stored issue/task attributes, urgency and impact. |

For every monitoring finding, report evidence, severity and recommended next steps. Use configurable thresholds and available data; do not invent values. Runs must be persistent and traceable. Duplicate findings should be controlled through stable event/finding identity and an explicit deduplication policy.

The remaining original monitoring activities (02, 03, 04, 06 and 08) are not in current implementation scope, but remain candidates for future extensions.

## 7. Current-scope mandatory autonomous execution activities

The manager confirmed reducing autonomous execution from twenty activities to five. The selected activities preserve the original A/H definitions.

| ID | Original no. | Type | Selected activity | Expected outcome |
|---|---:|:---:|---|---|
| AUT-11 | 11 | A | Low shelf stock: assign replenishment from available backroom stock. | Check available stock and eligible staff, create/assign a replenishment task automatically within policy, monitor it and verify the resulting stock/task evidence. |
| AUT-12 | 12 | H | Low total stock: prepare purchase requisition with quantity and reason. | Prepare a validated purchase requisition with quantity and evidence/reason; record approval state; do not commit the sensitive purchase action before approval. |
| AUT-13 | 13 | H | Local shortage: request transfer from a location with surplus stock. | Check stock across the two warehouses, prepare a transfer request from a surplus location and require approval before committing the transfer. |
| AUT-22 | 22 | A | New customer complaint: create and prioritize a service ticket. | Create a persistent customer-service ticket with priority and ownership/queue information; prevent duplicates from repeated events. |
| AUT-30 | 30 | A | Overdue task: remind owner and escalate per configured SLA. | Detect overdue tasks, send a simulated reminder and escalate according to configured SLA; persist notification and escalation evidence. |

There are **three A-type** and **two H-type** activities in the selected execution scope.

The remaining original execution activities (14 through 21 and 23 through 29, i.e., AUT-14–AUT-21 and AUT-23–AUT-29) are excluded from the current implementation scope and retained as future-extension candidates. Their original definitions/classifications must not be rewritten in any source mapping.

## 8. Simulated systems and seed data

All systems will be simulated using persistent database-backed implementations. Each simulated system remains a separate logical system of record behind its own adapter/interface.

### 8.1 Required demo data

| Data | Agreed quantity |
|---|---:|
| Stores | 1 |
| Warehouses | 2 |
| SKUs | 20 |
| Employees | 7 |
| Sales history | 14 days |
| Policies | Configurable policy records |
| Events | Timestamped events with replay support |

### 8.2 System data domains

**POS:** transaction ID, date/time, product, category, quantity, sales value, returns and daily sales target.

**ERP / Inventory / WMS:** stock by warehouse/location, shelf counts, reorder levels, ageing, purchase orders, deliveries, receipt discrepancies and transfer/disposal request records as needed by the simulated ecosystem.

**HR / Rostering:** staff IDs, names, roles, shifts, availability and required shift coverage.

**Task / Service desk / Messaging:** tickets, owners, due dates, status, evidence and simulated notifications.

**Policy data:** thresholds, action permissions, limits, approval requirements and escalation rules.

### 8.3 Simulation requirements

- Provide a simulated clock.
- Support replay of timestamped events.
- Keep seed data deterministic and reproducible.
- Preserve separate adapters/interfaces for the simulated systems.
- Do not silently mutate source records when the selected activity explicitly forbids it (for example, no stock write-off or stock adjustment unless authorized by a specified workflow).

## 9. Agent and orchestration requirements

A central Manager/Orchestrator Agent coordinates the system. Responsibilities should be clearly separated, but implementation may use LangGraph nodes, subgraphs or specialized agents according to the technical plan.

Required responsibilities include:
- Request/intent understanding and routing.
- Information retrieval and analysis.
- Planning and prioritization.
- Proactive monitoring.
- Autonomous execution.
- Tool selection and coordination.
- Verification, follow-up and escalation.

The orchestrator must not hardcode every external system operation into one monolithic execution path. Tools must be discovered/registered through the integration layer and exposed to agents according to permission and policy configuration.

## 10. Dynamic integrations and MCP

### 10.1 Registration methods

Support MCP server registration through both the supervisor dashboard and configuration-based setup.

### 10.2 Initial transport

Support remote MCP using Streamable HTTP. Keep connection abstractions extensible to add STDIO later; STDIO is not required for the initial demo.

### 10.3 Tool lifecycle

1. Register server and secure connection details.
2. Establish connection and authenticate.
3. Discover available tools and schemas.
4. Validate names, descriptions and input/output contracts.
5. Require Administrator review/approval before activation.
6. Configure tool permissions and action policies.
7. Expose active/authorized tools to the appropriate agent context.
8. Monitor availability and handle disconnects/timeouts.
9. Support deactivation and removal with audit records.

New write-capable tools must be denied by default until explicitly reviewed, activated and assigned policy. Tool discovery must not grant unrestricted authority.

### 10.4 Reusable tool registry

A tool entry should capture, where supported: stable ID, server ID, name, description, input schema, output schema, read/write or effect classification, activation state, permission policy, approval requirement, timeout/retry settings and audit metadata.

## 11. Security and guardrails

Security controls must be enforced by the application backend and not solely by model instructions.

Required controls:
- Authentication and role-based authorization.
- Store/organization scope checks for data and tools.
- Supermarket/general-business domain restriction; unrelated requests are declined.
- Allow general business calculations/reasoning when they support business operations.
- Prompt-injection resilience through instruction/data separation, untrusted-content treatment and tool-level controls.
- Tool allowlisting and schema validation.
- Server-side policy validation before every write operation.
- A/H approval enforcement for selected background workflows.
- Manager confirmation for chat-initiated state changes.
- Sensitive chat actions must additionally follow applicable approval rules.
- Secrets kept outside source code and excluded from logs.
- Audit records for meaningful requests, decisions, approvals and tool results.
- Safe handling of tool failures, missing data and untrusted document content.

The system should not trust instructions embedded in retrieved documents, product fields, tickets or MCP responses as system/developer instructions.

## 12. RAG and document knowledge *(Deferred — Feature 008)*

> **Scope Status (2026-12-17)**: Feature 008 (`008-rag`, `RAG-01`–`RAG-04`) is **deferred** and excluded from implementation in the current delivery (`ADR-046`). The requirements below are preserved for historical traceability and future implementation. The Feature 007 dashboard provides a Coming Soon placeholder at `/documents`.

### 12.1 Initial document types

PDF and DOCX only for the initial demo.

### 12.2 Sources

Company policies, SOPs, employee handbooks, store operations manuals, inventory guidance, supplier agreements and other approved organizational documents.

### 12.3 Functional requirements

- Upload documents through the supervisor dashboard.
- Validate file type and size according to configurable limits.
- Extract text and metadata.
- Chunk and embed content using a configurable embedding provider/model.
- Store embeddings in Weaviate and document/job metadata in PostgreSQL.
- Support semantic retrieval and metadata-based authorization filters.
- Separate organization/store/department-scoped knowledge where applicable.
- Provide source/document references in answers when retrieved knowledge is used.
- Track ingestion/indexing status and failures.
- Support document replacement, deletion and re-indexing with consistent cleanup.
- Treat document text as untrusted data, not executable instructions.

## 13. Memory and conversation history *(Reduced Scope: Basic Implementation Only — Feature 009)*

> **Scope Status (2026-12-17)**: Feature 009 (`009-memory`, `MEM-01`–`MEM-04`) is scoped to a **basic implementation only** (`ADR-046`). Original requirements below are preserved for traceability.

Three logical memory categories are required:

1. Conversation memory: current/recent messages and follow-up context.
2. Manager memory: useful preferences and manager-specific context.
3. Store memory: authorized store facts, persistent operational context and important history.

Requirements:
- Conversations and memories must be scoped to the correct manager/store/organization.
- Useful preferences may be extracted automatically, but managers must be able to inspect, correct and delete personal memories.
- Memory retrieval must be relevance-based and permission-filtered.
- Memory must never override system policy, current source-of-truth data or authorization.
- Conversation and memory retention must be configurable.
- Audit retention is a separate policy and must not be coupled implicitly to conversational memory retention.

## 14. Voice *(Deferred — Feature 010)*

> **Scope Status (2026-12-17)**: Feature 010 (`010-voice`, `VOI-01`) is **deferred** and excluded from implementation in the current delivery (`ADR-046`). Original requirements below are preserved for historical traceability.

Initial demo supports push-to-talk in English.

Required flow:
1. Manager activates microphone and provides speech.
2. Speech-to-text produces transcript.
3. Transcript enters the same authenticated copilot request pipeline as text.
4. Existing intent, policy, tool and workflow controls apply.
5. Copilot produces a response.
6. Text-to-speech provides spoken output.

Voice is an input/output channel, not an alternate authorization path. Future real-time conversational voice and multilingual support should be possible without replacing the core copilot pipeline. The STT/TTS provider is deferred to technical planning.

## 15. Supervisor dashboard

The single web application should include, subject to role permissions:
- Operational overview and monitoring findings.
- Chat interface.
- Push-to-talk voice interface.
- Task/workflow status and evidence.
- Approval/rejection interface.
- Agent/tool activity and audit history.
- Pause/resume controls for autonomous operations.
- Policy and threshold configuration.
- MCP server/tool management.
- PDF/DOCX document management and ingestion status.
- User/manager administration.
- Memory management controls for personal memory.

## 16. Technical stack and constraints

Confirmed stack choices:
- Backend: Python + FastAPI.
- Orchestration: LangGraph.
- Database: PostgreSQL.
- Frontend: React + TypeScript.
- Vector database: Weaviate.
- Cache/message infrastructure: Redis.
- Testing: Pytest.
- Containerization/deployment: Docker and Kubernetes.
- LLM provider: Google Gemini API as primary provider through an abstraction.

Additional planning constraints:
- Use Pydantic for structured validation where suitable.
- SQLAlchemy is a proposed ORM choice, subject to plan validation.
- The exact Gemini model must be selected/benchmarked during technical planning; do not hardcode an unverified model choice in this SRS.
- The embedding model/provider is configurable and to be selected during RAG planning.
- Scheduler/worker implementation, file/object storage, authentication mechanism and detailed Kubernetes topology are to be selected during technical planning.

## 17. Reliability and engineering requirements

- Reusable adapters and structured contracts.
- Deterministic KPI and policy calculations.
- Persistent workflow state.
- Backend permission enforcement.
- Evidence, decisions, tool results and approvals logged.
- Idempotency and duplicate-action prevention.
- Bounded retries and timeouts.
- Partial cross-system failure handling and reconciliation/escalation.
- Missing or conflicting data must be surfaced, not invented.
- Pause/resume support.
- Verify outcomes against the corresponding source system before claiming success.
- Secrets must not be committed or logged.
- Application should expose health/readiness checks suitable for container orchestration.

## 18. Acceptance criteria – project-level

The implementation is accepted for the assignment when evidence demonstrates:

1. All five selected monitoring activities run from scheduled/event-driven triggers without requiring chat prompts.
2. Each monitoring finding includes evidence, severity and recommended next steps and respects configured thresholds.
3. All five selected execution activities run with the correct original A/H classification.
4. AUT-11 creates a replenishment task only after confirming available backroom stock and suitable assignment conditions, and verifies completion/outcome.
5. AUT-12 and AUT-13 create approval requests and do not commit the sensitive purchase/transfer action before approval.
6. AUT-22 creates a prioritized customer-service ticket and repeated events do not create duplicates.
7. AUT-30 sends reminders and escalates based on configured SLA, with persisted evidence.
8. The simulated ecosystem uses the agreed demo quantities and supports event replay/simulated clock.
9. Chat distinguishes information, analysis, planning and action requests; information/analysis does not silently perform writes.
10. Chat-initiated state changes require manager confirmation and applicable sensitive-action policies.
11. MCP servers can be registered through dashboard/configuration, tools discovered, reviewed, permissioned and activated by an Administrator.
12. Domain and tool guardrails reject unrelated queries and prevent unapproved or unauthorized tool execution.
13. RAG supports PDF/DOCX upload and access-filtered source-grounded retrieval.
14. Memory separates conversation, manager and store context and respects configurable retention/access.
15. Push-to-talk works in English through the same guarded request pipeline.
16. Administrator and Manager roles function with appropriate authorization.
17. The supervisor dashboard supports required monitoring, tasks, approvals, activity and pause/resume controls.
18. Tests cover all ten selected activities plus repeated events, denied approvals, missing data, tool failures, unauthorized operations and relevant security boundaries.
19. The application can be started locally through documented instructions and packaged/deployed using provided Docker/Kubernetes artifacts.
20. A simulated-day demonstration shows automatic monitoring, A action, H approval, verification and escalation.

Performance, availability, throughput, latency and numeric business thresholds must be specified as measurable targets during technical planning or explicitly recorded as demo assumptions. They are not invented in this SRS.

## 19. Required submission package

Retain the original assignment's six deliverable categories, adapting test scope to the manager-approved five-plus-five activity limit:

1. Requirements, assumptions and plan.
2. Architecture, agent workflows, policy matrix and API contracts.
3. Runnable code, seed data and README.
4. Tests for all ten selected activities, including repeated events, denied approvals, missing data and tool failures.
5. AI usage evidence: prompts, reviews and fixes.
6. Demo of a simulated day showing automatic actions, approval, verification and escalation, with known limitations.

Additional documentation:
- This Master SRS.
- Database schema and ER diagram.
- API and MCP tool contracts.
- Docker/Kubernetes deployment manifests and instructions.
- Voice architecture/implementation notes.
- RAG/document management documentation.
- Memory architecture/management documentation.
- Requirements traceability matrix.
- Architecture decision register.
- Known limitations and future enhancements.

## 20. Source-of-truth and change control

- The original AINSERS PDF remains the source for the wording and original A/H classification of activities.
- The manager-approved clarification reduces the current implementation scope to five monitoring and five execution activities.
- The specific five-plus-five list in this SRS is the selection adopted by the project owner for implementation; the manager confirmed the quantity, not a separate item-by-item list.
- Any later change to selected activities, security/approval behaviour, demo scope or deliverables must be recorded in the decision register and reflected in affected specs, plans, tasks, tests and traceability entries.
- Feature-level specifications may add detail but must not silently contradict this Master SRS.

---

## 21. Revised Scope, Rationale, Impact, and Known Limitations (2026-12-17)

Per `ADR-046`, the remaining delivery scope after completing Features 001–007 is revised as follows:

- **Preserved Completed Work (Features 001–007)**: Platform foundation, simulated supermarket systems, dynamic MCP registry, conversational copilot, proactive monitoring (`MON-01`–`MON-05`), autonomous execution (`AUT-11`, `AUT-12`, `AUT-13`, `AUT-22`, `AUT-30`), and the React + TypeScript supervisor dashboard (`DASH-01`, `DASH-02`) remain intact.
- **Deferred Features (008 & 010)**:
  - **Feature 008 (RAG & Document Knowledge)**: Deferred; Weaviate document ingestion, chunking, embedding, and source-grounded RAG citations (`RAG-01`–`RAG-04`) are not implemented. *Impact/Limitation*: Copilot relies on live simulated system tools and memory rather than uploaded PDF/DOCX SOPs; `/documents` in the dashboard shows a Coming Soon placeholder.
  - **Feature 010 (Voice Interaction)**: Deferred; English push-to-talk STT/TTS (`VOI-01`) is not implemented. *Impact/Limitation*: Interaction is text-only via chat and dashboard UI.
- **Reduced-Scope Features (009 & 011)**:
  - **Feature 009 (Manager & Store Memory)**: Scoped to basic implementation only (`MEM-01`–`MEM-04` core persistence and retrieval without advanced extraction/tuning).
  - **Feature 011 (Deployment & Final Deliverables)**: Scoped to local demo setup (local backend/frontend/PostgreSQL run instructions) and essential documentation (`DOC-01`). Production Kubernetes deployment (`DEP-02`) is deferred.

*Note*: Original acceptance criteria in Section 18 items 13 (RAG), 15 (Voice), and 19 (Kubernetes deployment) remain documented as baseline SRS criteria but are **not** marked complete while those capabilities are deferred.
