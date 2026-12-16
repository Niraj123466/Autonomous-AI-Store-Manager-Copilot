# Architecture Decision Register (ADR Register)
## Autonomous AI Store Manager

This register separates confirmed decisions from proposed design decisions and items deferred to feature planning. A decision marked “confirmed” reflects the user's/manager's stated choices. A “proposed” decision requires review before implementation. Deferred details should be decided in the relevant Spec Kit plan and recorded here.

| ID | Topic | Decision | Status | Rationale / notes |
|---|---|---|---|---|
| ADR-001 | Product vision | General-purpose supermarket operations copilot over existing systems | Confirmed | Copilot coordinates existing applications; it does not replace POS/ERP/HR systems. |
| ADR-002 | Current mandatory activity scope | Five proactive monitoring + five autonomous execution activities | Confirmed by manager at quantity level; item selection adopted by project owner | Manager confirmed “5 each”; specific list below is the proposed selection accepted by the user to proceed. |
| ADR-003 | Monitoring selection | PDF activities 01, 05, 07, 09 and 10 | Adopted for current scope | Covers sales, stock, deliveries, staffing and issue/task prioritization. |
| ADR-004 | Execution selection | PDF activities 11(A), 12(H), 13(H), 22(A), 30(A) | Adopted for current scope | Covers replenishment, purchase approval, warehouse transfer approval, customer tickets and overdue task escalation. |
| ADR-005 | Original A/H behaviour | Preserve PDF classifications for background workflows | Confirmed | A executes automatically within policy; H prepares approval request before commitment. |
| ADR-006 | Chat-initiated state changes | Require manager confirmation; sensitive actions also follow applicable approval policies | Confirmed | Confirmation does not implicitly satisfy a separate H approval record. |
| ADR-007 | Demo language | English only; keep multilingual expansion possible | Confirmed | Avoids expanding initial speech/NLP scope while preserving future extensibility. |
| ADR-008 | Query domain | Supermarket and general business questions; decline unrelated general-purpose questions | Confirmed | Domain guardrail must allow business calculations/reasoning. |
| ADR-009 | Roles | Administrator and Manager initially | Confirmed | Data/access design should allow more managers later. |
| ADR-010 | Demo data topology | One store, two warehouses, 20 SKUs, seven employees, 14 days of sales | Confirmed | Two warehouses support local shortage and stock-transfer workflow demonstration. |
| ADR-011 | Existing systems | Simulated persistent systems backed by database | Confirmed | No real integrations available for the assignment. |
| ADR-012 | Backend | Python + FastAPI | Confirmed | Agreed stack. |
| ADR-013 | Agent orchestration | LangGraph | Confirmed | Agreed stack; exact graph/node decomposition remains a design task. |
| ADR-014 | Database | PostgreSQL | Confirmed | Primary relational persistence. |
| ADR-015 | Frontend | React + TypeScript | Confirmed | Single web application for dashboard/chat/voice/admin. |
| ADR-016 | Vector database | Weaviate | Confirmed (Deferred via `ADR-046`) | RAG vector storage; deferred with Feature 008 (`008-rag`). |
| ADR-017 | Cache/message infrastructure | Redis | Confirmed at technology level | Exact use cases and deployment topology remain to be planned. |
| ADR-018 | Testing | Pytest | Confirmed | Backend and workflow tests. |
| ADR-019 | Container/deployment | Docker + Kubernetes | Confirmed (K8s deferred via `ADR-046`) | Local demo setup only in current scope; production Kubernetes deployment deferred. |
| ADR-020 | LLM provider | Gemini API primary behind configurable provider abstraction | Confirmed | Exact model/version selected and benchmarked during technical planning. |
| ADR-021 | Voice interaction | Push-to-talk in initial demo | Confirmed (Deferred via `ADR-046`) | Voice (`010-voice`) deferred from current delivery. |
| ADR-022 | RAG file formats | PDF and DOCX initially | Confirmed (Deferred via `ADR-046`) | RAG (`008-rag`) deferred from current delivery. |
| ADR-023 | Memory | Conversation, manager and store memory; configurable conversation/memory retention; separate audit retention | Confirmed (Basic scope via `ADR-046`) | Memory must not override policies/permissions; Feature 009 scoped to basic implementation only. |
| ADR-024 | MCP transport | Remote Streamable HTTP initially; architecture extensible to STDIO | Confirmed | STDIO is not an initial demo requirement. |
| ADR-025 | MCP tool activation | Administrator reviews/approves tools and configures permissions before activation | Confirmed | New write tools denied by default. |
| ADR-026 | MCP registration methods | Dashboard and configuration-based registration | Confirmed | Supports UI administration and deployment automation. |
| ADR-027 | Document upload | Through supervisor dashboard | Confirmed (Deferred via `ADR-046`) | Role/scope controls apply; Feature 007 provides Coming Soon placeholder until Feature 008 is implemented. |
| ADR-028 | Kubernetes packaging | Copilot container deployable as Kubernetes workload; dependencies may be external services | Confirmed (Deferred via `ADR-046`) | Production Kubernetes deployment deferred; local demo setup only. |
| ADR-029 | ORM | SQLAlchemy | Proposed | Validate in platform technical plan. |
| ADR-030 | API schema validation | Pydantic | Proposed | Suitable with FastAPI; confirm version/config in plan. |
| ADR-031 | Background jobs | PostgreSQL-backed persistent execution-job queue (`autonomous_execution_jobs`) + dedicated Python worker (`SELECT ... FOR UPDATE SKIP LOCKED` with lease expiration and recovery) + Kubernetes CronJob / authenticated scheduled trigger for periodic scans; Redis/Celery not required initially | Confirmed (via 006 plan) | Guarantees transactional job enqueueing with `SimulatedEvent`/`MonitoringFinding`, restart durability, lease-based crash recovery, and zero dual-write split-brain. Redis/Celery rejected to avoid broker/DB state divergence; CronJob-only rejected because it cannot support event-driven wakeup, backoff retries, or `awaiting_task_completion` state. |
| ADR-032 | Voice STT/TTS provider | Provider adapters; exact vendor deferred | Deferred | Choose based on English quality, latency, API availability and cost. |
| ADR-033 | Embedding provider/model | Configurable embedding interface; exact model deferred | Deferred | Evaluate English retrieval quality, dimensions, cost and Weaviate compatibility. |
| ADR-034 | File/object storage | Persistent storage abstraction; exact implementation deferred | Deferred | Choose local development and Kubernetes-compatible option during RAG/deployment plan. |
| ADR-035 | Authentication | Short-lived JWT access tokens + server-side persisted refresh/session records (immediate revocation on logout/deactivation) with Argon2id/bcrypt password hashing; env-driven initial Admin bootstrap | Confirmed (via 001 clarify) | Token TTLs and Redis revocation caching details deferred to `001-platform-foundation` `/speckit-plan`. |
| ADR-036 | Numeric thresholds and SLAs | Configurable policy records; demo values documented explicitly | Deferred | No business thresholds should be invented or hidden in code. |
| ADR-037 | Detailed graph decomposition | Single `CopilotGraph` (`StateGraph`) with 6 typed nodes (`load_context_and_catalog`, `guardrail_and_intent`, `retrieve_or_analyze`, `plan_node`, `propose_action_node`, `clarify_or_decline_node`) structurally separating `read_tools` from `write_tools` | Confirmed (via 004 plan) | Avoids agent proliferation while making read-only/planning non-mutation structural rather than prompt-dependent. |
| ADR-038 | MCP credential protection | Support both encrypted credentials in PostgreSQL (via env-configured encryption key) and env-var secret references; never plaintext | Confirmed (via 003 clarify) | Declarative config files must use env-var references only; missing key/secret fails safely with sanitized error. Key versioning/rotation deferred to `003-mcp-tool-registry` `/speckit-plan`. |
| ADR-039 | MCP server health vs. governance state | Decouple `health_status` (`pending`, `healthy`, `degraded`, `unreachable`) from Admin `approval_status` and `is_active`; exclude non-`healthy` servers/tools from active catalog and auto-restore on recovery | Confirmed (via 003 clarify) | Prevents transient network outages from wiping out Admin review/approval state. |
| ADR-040 | MCP server soft deletion | Soft-delete MCP servers (`deleted_at` + `is_active = false`) and deactivate associated tools rather than hard-deleting rows | Confirmed (via 003 clarify) | Preserves append-only audit trail (`SEC-05`) and historical tool records. |
| ADR-041 | MCP tool effect-classification override | Allow Administrator overrides of discovered read/write classifications with audit logging; require re-approval (`pending_approval` + `inactive`) on any post-approval effective classification change | Confirmed (via 003 clarify) | Enforces default-deny (`INT-05`) whenever effective tool risk changes. |
| ADR-042 | ActionProposal ownership, TTL, and state machine | Only the initiating user (`proposed_by_user_id`) may confirm a `pending_confirmation` `ActionProposal`; org Administrators may view and reject/cancel; default `15m` configurable TTL; status enum excludes `'confirmed'` (`pending_confirmation -> executing` for non-H, `pending_confirmation -> awaiting_h_approval -> executing` for H) | Confirmed (via 004 clarify/plan) | Preserves human accountability for chat intent while supporting Admin oversight and stale-proposal expiry. |
| ADR-043 | Ephemeral turn-level LangGraph state vs. PostgreSQL domain persistence | Keep single-turn LangGraph execution state ephemeral (no `langgraph-checkpoint-postgres` or checkpoint tables); persist `Conversation`, `ConversationMessage`, `ActionProposal`, `HApprovalRequest`, and `TransferRequest` in PostgreSQL; rebuild context from messages and restart interrupted in-progress LLM turns; use atomic claim + `idempotency_key` + `/reconcile` for crash recovery | Confirmed (via 004 clarify/plan) | Avoids unnecessary checkpoint tables (not mandated by SRS) while guaranteeing restart durability and no blind duplicate writes on crash. |
| ADR-044 | Conversation retention vs. audit retention | Default `30d` configurable conversation retention + user-initiated conversation deletion, strictly decoupled from append-only `AuditLog` retention | Confirmed (via 004 clarify) | Satisfies `ADR-023` and `SEC-05` without risking audit trail loss. |
| ADR-045 | Reusable `HApprovalRequest` and WMS `TransferRequest` boundaries | Separate formal H-type approval (`HApprovalRequest` + `HApprovalService` outside LangGraph, reusable by Feature 006) from chat confirmation; `AUT-12` reuses `PurchaseRequisition` (`status='pending'`); `AUT-13` adds WMS-owned `TransferRequest` (`status='pending'`, zero inventory mutation until formal approval); authorized Manager (store scope) or Administrator (org scope) may approve/reject without silent self-approval restrictions | Confirmed (via 004 plan) | Preserves `ADR-005`/`ADR-006` A/H governance without mutating Feature 002 `purchase_requisitions` or `inventory_balances` before formal approval. |
| ADR-046 | Revised Phase-2 delivery scope | Preserve Features 001–007; defer Feature 008 (`008-rag`) and Feature 010 (`010-voice`); scope Feature 009 (`009-memory`) to basic implementation only; scope Feature 011 (`011-deployment`) to local demo setup and essential documentation only (no production Kubernetes deployment) | Accepted (2026-12-17) | Focuses remaining delivery on core memory, local runnable demo, and essential docs without disturbing completed Features 001–007. |

## Current selected activity list

### Monitoring
- MON-01 / PDF 01 — Compare daily sales against target and flag significant shortfalls.
- MON-02 / PDF 05 — Detect out-of-stock and below-reorder-level products.
- MON-03 / PDF 07 — Detect overdue deliveries and incoming supply risks.
- MON-04 / PDF 09 — Detect upcoming shifts with insufficient staff coverage.
- MON-05 / PDF 10 — Rank unresolved issues and overdue tasks by urgency and impact.

### Execution
- AUT-11 / PDF 11 / A — Low shelf stock: assign replenishment from available backroom stock.
- AUT-12 / PDF 12 / H — Low total stock: prepare purchase requisition with quantity and reason.
- AUT-13 / PDF 13 / H — Local shortage: request transfer from a location with surplus stock.
- AUT-22 / PDF 22 / A — New customer complaint: create and prioritize a service ticket.
- AUT-30 / PDF 30 / A — Overdue task: remind owner and escalate per configured SLA.

## Change-control template

For each new decision, record:

- ADR ID:
- Date:
- Status: Proposed / Accepted / Superseded / Rejected
- Context/problem:
- Decision:
- Alternatives considered:
- Consequences/trade-offs:
- Affected requirements/specs/tasks/tests:
- Approval/source:

### Recorded Change-Control Entry: `ADR-046`

- **ADR ID**: `ADR-046`
- **Date**: `2026-12-17`
- **Status**: `Accepted`
- **Context/problem**: Features `001`–`007` are implemented and verified. Completing full-scale RAG ingestion (`008-rag`), push-to-talk voice (`010-voice`), and production Kubernetes manifests (`DEP-02`) adds infrastructure and external-vendor complexity not needed for the core local demonstration.
- **Decision**: Preserve Features `001`–`007` as-is; defer Feature `008` (RAG & Document Knowledge) and Feature `010` (Voice Interaction); scope Feature `009` (Manager & Store Memory) to a basic implementation only; scope Feature `011` (Deployment & Final Deliverables) to local demo setup and essential documentation only (no production Kubernetes deployment).
- **Alternatives considered**: Implementing all 11 features at full production scope (rejected due to time/infrastructure overhead for Weaviate, STT/TTS vendors, and Kubernetes cluster validation).
- **Consequences/trade-offs**:
  - *Impact*: Copilot operates without uploaded PDF/DOCX RAG retrieval (`/documents` remains a Coming Soon placeholder), interaction is text-only without voice, memory is basic, and deployment targets local demo execution rather than Kubernetes.
  - *Preservation*: All original requirements (`RAG-01`–`04`, `VOI-01`, `DEP-02`) remain in `MASTER_SRS.md` and `REQUIREMENTS_TRACEABILITY.md` marked `Deferred` so they can be resumed later without redesign.
- **Affected requirements/specs/tasks/tests**: `RAG-01`–`RAG-04` (Deferred), `MEM-01`–`MEM-04` (Basic Scope), `VOI-01` (Deferred), `DEP-01` (Local Demo Only), `DEP-02` (Deferred), `DOC-01` (Essential Docs Only).
- **Approval/source**: Project-owner revised delivery scope direction (2026-12-17). Note: External manager approval is not claimed for this phase-2 scope reduction.
