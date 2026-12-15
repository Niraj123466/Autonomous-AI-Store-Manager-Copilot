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

- The demo dataset is one store, two warehouses, 20 SKUs, seven employees and 14 days of sales.
- English is the demo language. Multilingual support is a future extensibility requirement, not a demo acceptance requirement.
- Push-to-talk is the demo voice interaction. Real-time conversational voice is future extensibility.
- PDF and DOCX are the initial RAG document formats.
- The initial demo has one manager and one administrator role available in the system; the data model and authorization design should not block additional managers/stores later.
- The Gemini API is the primary LLM provider for the demo, behind a provider abstraction. The exact model is chosen and benchmarked during technical planning.
- Voice/STT/TTS provider, embedding model, object/file storage, scheduler/worker implementation, authentication mechanism and detailed numeric business thresholds are not yet fixed. They must be chosen or documented as demo policies during feature planning; do not invent hidden defaults.
