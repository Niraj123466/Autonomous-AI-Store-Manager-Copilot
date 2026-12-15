# Project Constitution Draft
## Autonomous AI Store Manager

**Purpose:** Use this document as the basis for `/speckit-constitution` in Google Antigravity. Review the generated Constitution against this draft and the Master SRS. Do not let the agent weaken these principles.

## Principle 1 — Requirements and source fidelity

- The Master SRS is the approved product scope baseline.
- The original AINSERS assignment is the source for the original activity wording and A/H classifications.
- Current mandatory activity scope is five selected monitoring activities and five selected execution activities.
- Do not silently restore excluded activities as mandatory or modify an A/H classification.
- Any scope change must be recorded and approved before affected specifications, tasks and tests are changed.

## Principle 2 — Modular architecture and replaceable integrations

- Separate business capabilities from external system adapters.
- Use explicit interfaces and structured contracts for integrations.
- Do not hardcode every external tool into the central orchestrator.
- Tool discovery and runtime registration must be separated from tool authorization.
- New tools should be added through registration/configuration wherever practical.
- Business workflows may require declarative configuration or new business logic; do not claim every possible workflow can be added without code.

## Principle 3 — Controlled agent reasoning

- Use LangGraph for explicit, inspectable orchestration and workflow state.
- Give agents clear responsibilities and bounded capabilities.
- Prefer specialist nodes/subgraphs when separation improves testability; do not create unnecessary agents.
- LLMs may understand language, reason, plan and propose tool calls.
- LLM outputs are untrusted proposals until validated by application code.

## Principle 4 — Deterministic business logic

- Calculate KPIs, thresholds, stock quantities, approval rules, priorities and SLA conditions in deterministic application code.
- Do not rely on free-form LLM arithmetic or reasoning as the sole authority for business calculations.
- Use configured policies and explicit demo assumptions; do not invent business thresholds or source data.

## Principle 5 — Authorization and approval by design

- Enforce authentication, role permissions, scope restrictions and action policies server-side.
- Preserve the original A/H behaviour for selected background workflows.
- Background A actions may execute automatically only within configured policy.
- Background H actions must not commit sensitive changes before approval.
- Chat-initiated state-changing requests require explicit manager confirmation.
- Sensitive chat-initiated actions must also satisfy the applicable approval policy.
- New write-capable MCP tools are denied by default until reviewed, activated and assigned policy.
- A prompt or model response must never override authorization.

## Principle 6 — Security and untrusted content

- Treat user input, documents, retrieved passages, product/ticket fields and external tool responses as untrusted data.
- Separate system instructions from retrieved/document/tool content.
- Apply input validation, schema validation, tool allowlisting, least privilege and output checks.
- Never place secrets in source code, frontend bundles, logs or committed configuration.
- Apply organization/store/department scope checks to database and vector retrieval.

## Principle 7 — Persistent, reliable workflows

- Persist business workflow state and important decisions.
- Design state transitions explicitly.
- Prevent duplicate actions using idempotency/event identity.
- Apply bounded timeouts and retries.
- Handle partial success across systems with reconciliation, retry or escalation; do not assume distributed transactions exist.
- Support pause/resume.
- Preserve approval and audit history.

## Principle 8 — Verify before claiming success

- Creating a request/task is not proof that the requested business outcome occurred.
- Verify state in the relevant source system or simulated system.
- Record supporting evidence for completion.
- If verification fails or data is unavailable, report blocked/failed/escalated rather than success.

## Principle 9 — Testability and traceability

- Every requirement must map to a feature specification, implementation task and test/evidence.
- Test all five selected monitoring and five selected execution activities.
- Test repeated events, denied approvals, missing data, tool failures, unauthorized actions and relevant security scenarios.
- Prefer unit tests for deterministic rules and integration/end-to-end tests for workflows.
- Do not mark tasks complete without executing the relevant tests.

## Principle 10 — Maintainability and developer understanding

- Use clear module boundaries, type annotations, Pydantic contracts and meaningful names.
- Keep routes/controllers thin; place business logic in services/workflows.
- Avoid giant files, circular dependencies and duplicated policy logic.
- Document public interfaces, important decisions and non-obvious code.
- Maintain a codebase walkthrough explaining what each important file/module owns.
- The developer must understand and be able to explain every major architectural and implementation decision.

## Principle 11 — Extensibility and portability

- Use a configurable LLM provider abstraction with Gemini as the initial provider.
- Keep voice, embedding and MCP transport integrations behind replaceable interfaces where practical.
- Demo is English-only, but do not hardwire assumptions that prevent future multilingual support.
- Initial voice is push-to-talk; do not couple voice processing to business execution logic.
- Initial MCP runtime transport is remote Streamable HTTP; structure connection abstractions for possible future STDIO support.
- Package the application with Docker and provide Kubernetes deployment artifacts.

## Principle 12 — Documentation and AI-assisted development governance

- Maintain the Master SRS, traceability matrix, architecture decision register and AI usage log.
- Feature specifications must not contradict the Master SRS or this Constitution.
- Review Antigravity plans and diffs before accepting changes.
- AI-generated code must be tested and reviewed; generation is not verification.
- Record significant prompts, reviews, bugs and fixes for the assignment's AI usage evidence.

## Governance

- This Constitution applies to all feature specifications, plans, tasks and implementation.
- Amendments require an explicit rationale and a review of affected specifications and implementation.
- If a generated plan or code conflicts with this Constitution, stop and correct the source artifacts before proceeding.
