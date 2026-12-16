# Spec Kit Workflow for Google Antigravity

This guide describes how to use the project baseline with GitHub Spec Kit. Verify command availability and syntax against the installed Spec Kit version and the generated `.agents/skills/` files. In Antigravity, Spec Kit skill commands are invoked in agent chat, not as shell commands.

## 1. Initialize

Install and initialize Spec Kit with the Antigravity integration (the `agy` integration key):

```bash
uv tool install specify-cli
specify init autonomous-store-manager --integration agy
cd autonomous-store-manager
```

Open the generated repository in Antigravity. Check that Spec Kit skills are installed under `.agents/skills/` and that `.specify/` and `specs/` are created according to the installed version.

Copy/review this preparation pack into the repository, preferably under `docs/requirements/`, `docs/decisions/` and `docs/learning/` as appropriate. Do not overwrite Spec Kit-managed templates/scripts without a specific reason.

## 2. Establish project memory and rules

1. Review `PROJECT_CONSTITUTION_DRAFT.md`.
2. Run `/speckit-constitution` in Antigravity chat.
3. Provide the draft and Master SRS as context.
4. Review the generated `.specify/memory/constitution.md` for fidelity; ensure it preserves the five-plus-five scope and A/H model.
5. Add concise workspace rules for project constraints, security and testing. Keep long explanations in reference docs/skills rather than bloating always-active rules.

Suggested project rules:
- Master SRS and accepted ADRs are the scope baseline.
- Never change source activity wording or A/H classification.
- Do not implement excluded activities as current mandatory scope.
- LLM outputs are proposals; backend policies authorize execution.
- New write-capable tools are denied by default.
- No success claim without source-system verification.
- Every feature must have tests and traceability.
- Explain material code and architecture decisions in maintained learning docs.

## 3. Recommended feature sequence

Use a separate Spec Kit feature cycle for each substantial capability. Suggested order:

1. Platform foundation: configuration, database/migrations, Administrator and Manager, authz scopes.
2. Simulated supermarket systems: POS, ERP/inventory/WMS, HR, task/service, messaging, seed data, simulated clock and event replay.
3. Dynamic MCP/tool registry: registration, HTTP connection, discovery, schema validation, admin approval, activation, policy binding.
4. Conversational copilot: chat, Gemini provider abstraction, intent routing, information/analysis/planning/action paths, domain guardrail.
5. Proactive monitoring: MON-01 through MON-05.
6. Autonomous execution: AUT-11, AUT-12, AUT-13, AUT-22 and AUT-30.
7. Supervisor dashboard: findings, tasks, approvals, activity/audit, pause/resume, integration/document placeholder *(Implemented — Feature 007)*.
8. RAG: PDF/DOCX upload, parsing, chunking, embeddings, Weaviate retrieval, scope filters and citations *(Deferred via `ADR-046` — do not implement)*.
9. Memory: conversation, manager and store memory, controls and retention *(Basic implementation only via `ADR-046`)*.
10. Voice: English push-to-talk STT/TTS through the same guarded pipeline *(Deferred via `ADR-046` — do not implement)*.
11. Deployment and final verification: local demo setup, essential docs, tests and simulated-day demo *(Reduced scope via `ADR-046`; no production Kubernetes deployment)*.

Adjust dependency order if plan analysis demonstrates a better sequence, but do not begin dependent features before their required foundation exists.

## 4. Feature cycle

For each feature:

1. Discuss scope and edge cases before prompting Antigravity.
2. `/speckit-specify` — define what and why. Include stable requirement IDs and measurable acceptance scenarios.
3. `/speckit-clarify` — answer ambiguities; record decisions in ADR register where architectural/business impact exists.
4. `/speckit-plan` — select concrete technology details and produce design/data/contracts.
5. `/speckit-checklist` — evaluate specification quality and completeness.
6. `/speckit-tasks` — produce small, dependency-aware implementation tasks.
7. `/speckit-analyze` — fix contradictions/gaps across spec, plan and tasks.
8. `/speckit-implement` — implement in small reviewed batches, not the whole system in one prompt.
9. Run tests and manual verification.
10. `/speckit-converge` — identify remaining mismatches and finish them.
11. Update traceability, ADRs, codebase walkthrough and AI usage log.

Use the commands available in the installed version. If a command is absent or renamed, inspect the generated skill documentation instead of inventing a command.

## 5. Example specify prompt — selected monitoring feature

```text
Create the feature specification for the Proactive Monitoring Engine.

Use MASTER_SRS.md and REQUIREMENTS_TRACEABILITY.md as authoritative scope.
Implement only MON-01 through MON-05:
- MON-01: Compare daily sales against target and flag significant shortfalls.
- MON-02: Detect out-of-stock and below-reorder-level products.
- MON-03: Detect overdue deliveries and incoming supply risks.
- MON-04: Detect upcoming shifts with insufficient staff coverage.
- MON-05: Rank unresolved issues and overdue tasks by urgency and impact.

The original assignment requires scheduled or relevant event-driven execution, evidence,
severity, recommended next steps, configurable thresholds and no invented data.
Monitoring must not depend on a chatbot prompt.

Specify triggers, required source data, deterministic decision rules, persistence,
deduplication, missing-data handling, acceptance scenarios and testable outcomes.
Do not design implementation details prematurely and do not implement code.
Do not add the five excluded monitoring activities to current scope.
```

## 6. Example specify prompt — selected execution feature

```text
Create the feature specification for the selected Autonomous Execution Engine.

Use MASTER_SRS.md and REQUIREMENTS_TRACEABILITY.md as authoritative scope.
Implement only:
- AUT-11 / PDF 11 / A: Low shelf stock; assign replenishment from available backroom stock.
- AUT-12 / PDF 12 / H: Low total stock; prepare purchase requisition with quantity and reason.
- AUT-13 / PDF 13 / H: Local shortage; request transfer from a location with surplus stock.
- AUT-22 / PDF 22 / A: New customer complaint; create and prioritize a service ticket.
- AUT-30 / PDF 30 / A: Overdue task; remind owner and escalate per configured SLA.

Preserve exact A/H behaviour. Background triggers must be event/data/schedule-driven,
not chat-driven. Validate inputs, persist results and verify status. Enforce policies in
backend code, prevent duplicate actions, cap retries and handle partial failures.
H actions must not commit sensitive operations before authorized approval.

Define triggers, dependencies, policy checks, state transitions, tool contracts,
verification evidence, failure paths and measurable acceptance criteria.
Do not implement code and do not add excluded activities to current scope.
```

## 7. Review protocol for the developer

Before accepting a generated specification:
- Does it match the Master SRS?
- Does it preserve the selected scope and source activity wording?
- Are all actor permissions and approval rules explicit?
- Are triggers, preconditions, postconditions and failure paths defined?
- Are acceptance criteria testable?

Before accepting a plan:
- Are boundaries and dependencies clear?
- Are deterministic business rules outside free-form LLM decisions?
- Is data ownership and source-of-truth clear?
- Are security and authorization enforced server-side?
- Are persistence, idempotency and verification designed?

Before accepting tasks:
- Are tasks small and testable?
- Are dependencies explicit?
- Does every requirement map to at least one task and test?
- Are migrations, API contracts, observability and docs covered?

Before accepting implementation:
- Review diffs and code ownership.
- Run tests and inspect failures.
- Exercise critical paths manually.
- Verify audit/evidence records.
- Update `docs/learning/codebase-walkthrough.md` and `docs/ai-usage-log.md`.

## 8. Learning while building

For every substantial feature, maintain a short learning note covering:
- Problem solved and business context.
- Decision made and alternatives/trade-offs.
- End-to-end sequence/flow.
- Important files/classes/functions and each responsibility.
- Data model/API/tool contracts involved.
- Failure and security scenarios.
- Tests proving behaviour.
- Interview questions and an explanation grounded in the actual implementation.

A feature is not considered understood merely because Antigravity generated code for it.
