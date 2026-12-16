# Autonomous AI Store Manager — Spec Kit Preparation Pack

This folder contains the agreed project baseline to use before and during Spec-Driven Development in Google Antigravity with GitHub Spec Kit.

## Included documents

1. `MASTER_SRS.md` — product scope, functional requirements, selected assignment activities, roles, constraints and acceptance criteria.
2. `REQUIREMENTS_TRACEABILITY.md` — requirement IDs mapped to planned specifications, implementation areas and verification evidence.
3. `PROJECT_CONSTITUTION_DRAFT.md` — project-wide engineering principles to review and use when running `/speckit-constitution`.
4. `ARCHITECTURE_DECISION_REGISTER.md` — confirmed decisions, proposed design decisions and items intentionally deferred to technical planning.
5. `SPECKIT_WORKFLOW.md` — recommended Spec Kit feature workflow and starter instructions for Antigravity.

## Important scope note

The manager confirmed that the implementation should include **five proactive monitoring activities and five autonomous execution activities**. The specific five-plus-five selection in this pack is the proposed selection previously presented and accepted by the user to proceed with. The manager confirmed the quantity, not a separate item-by-item selection.

The original AINSERS assignment remains the source of the activity definitions and A/H classifications. Only the selected ten activities are in the current implementation scope; the remaining activities are recorded as future-extension candidates, not deleted from the source assignment.

## How to use this pack

1. Review `MASTER_SRS.md` and correct any remaining business assumptions.
2. Use `PROJECT_CONSTITUTION_DRAFT.md` as input to `/speckit-constitution`; review the generated Constitution rather than blindly copying it.
3. Keep the Master SRS as the human-approved scope baseline. Use separate Spec Kit feature cycles for platform foundation, simulated systems, MCP registry, copilot, selected monitoring, selected execution, dashboard, RAG, memory, voice and deployment.
4. After each Spec Kit stage, review the generated artifacts against `REQUIREMENTS_TRACEABILITY.md`.
5. Record any later manager-approved scope change in the decision register and update affected specs/tasks/tests.

## Scope and planning caveats

- **Completed baseline (Features 001–007)**: Platform foundation, simulated systems, dynamic MCP registry, conversational copilot, proactive monitoring (`MON-01`–`MON-05`), autonomous execution (`AUT-11`, `AUT-12`, `AUT-13`, `AUT-22`, `AUT-30`), and the React + TypeScript supervisor dashboard (`DASH-01`, `DASH-02`) are implemented.
- **Revised Phase-2 scope (`ADR-046`, 2026-12-17)**:
  - **Feature 008 (RAG & Document Knowledge)**: Deferred; do not implement (`DocumentsPage` shows a Coming Soon placeholder).
  - **Feature 009 (Manager & Store Memory)**: Basic implementation only.
  - **Feature 010 (Voice Interaction)**: Deferred; do not implement (text-only interaction).
  - **Feature 011 (Deployment & Final Deliverables)**: Local demo setup and essential documentation only (no production Kubernetes deployment).
- The demo dataset is one store, two warehouses, 20 SKUs, seven employees and 14 days of sales.
- English is the demo language. Multilingual support is a future extensibility requirement, not a demo acceptance requirement.
- The initial demo has one manager and one administrator role available in the system; the data model and authorization design should not block additional managers/stores later.
- The Gemini API is the primary LLM provider for the demo, behind a provider abstraction.
- Original deferred requirements (`RAG-01`–`04`, `VOI-01`, `DEP-02`) remain preserved in `MASTER_SRS.md` and `REQUIREMENTS_TRACEABILITY.md` for historical traceability.
