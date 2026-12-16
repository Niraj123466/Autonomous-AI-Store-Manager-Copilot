# Implementation Plan: Supervisor Dashboard

**Branch**: `007-supervisor-dashboard` | **Date**: 2026-12-17 | **Spec**: [spec.md](file:///Users/nirajvaijinathmore/Desktop/autonomous-store-manager/specs/007-supervisor-dashboard/spec.md)

**Input**: Feature specification from `/specs/007-supervisor-dashboard/spec.md`

## Summary

Build the single React + TypeScript Supervisor Dashboard (`frontend/`) for the Autonomous AI Store Manager platform (`DASH-01`, `DASH-02`), integrating cleanly with the existing FastAPI backend from Features 001–006 plus one minimal additive endpoint (`GET /api/v1/stores`) for server-enforced store discovery. The application provides role-aware navigation and 10 views: Sign-In, Store Overview (with per-store monitoring & execution pause/resume), Conversational AI Copilot, Human Approval Management, Tasks & Autonomous Execution (`AUT-11`, `AUT-12`, `AUT-13`, `AUT-22`, `AUT-30`), Proactive Monitoring (`MON-01`–`MON-05`, `MON-10`), Audit Logs, Administrator MCP Governance, Administrator User Management, and a Documents Coming Soon placeholder for Feature 008.

## Technical Context

**Language/Version**: TypeScript 5.x (strict mode) + React 19 (Frontend); Python 3.12 (additive `GET /api/v1/stores` backend endpoint)  
**Primary Dependencies**: Vite, `react-router-dom`, `@tanstack/react-query`, Tailwind CSS, `lucide-react` (Frontend); FastAPI, SQLAlchemy, Pydantic v2 (existing Backend)  
**Storage**: Browser `sessionStorage` for short-lived session tokens and active store selection; zero new PostgreSQL tables  
**Testing**: Vitest + React Testing Library + `jsdom` (`frontend/tests/`); Pytest (`backend/tests/integration/test_stores_list.py`)  
**Target Platform**: Modern desktop/tablet web browsers via Vite dev proxy (dev) or static bundle behind reverse proxy (prod)  
**Project Type**: Web application (`frontend/` added alongside existing `backend/`)  
**Performance Goals**: Store Overview initial data load < 3s locally; configurable 15s–30s background polling on operational views without UI stutter  
**Constraints**: Zero secrets in frontend bundle; zero `dangerouslySetInnerHTML` on untrusted operational text; single-flight token refresh; zero calls to unimplemented Feature 008/009/010 endpoints  
**Scale/Scope**: 10 dashboard views, 2 roles (`Administrator`, `Manager`), 1 demo store (extensible to multi-store orgs via `GET /api/v1/stores`)

## Constitution Check

*GATE: Must pass before Phase 0 research. Re-check after Phase 1 design.*

- **Principle I (Traceability & SRS Compliance)**: `DASH-01` and `DASH-02` mapped; excluded monitoring (`02, 03, 04, 06, 08`) and execution (`14–21, 23–29`) activities and deferred features (`008-rag`, `009-memory`, `010-voice`, `011-deployment`) remain strictly excluded. **PASS**
- **Principle II & III (Modular Architecture & Controlled Reasoning)**: Frontend consumes existing FastAPI/LangGraph endpoints without reimplementing orchestration or business logic. **PASS**
- **Principle IV (Deterministic Business Logic)**: All KPIs, stock checks, rankings, and SLAs are read from backend deterministic endpoints; frontend performs display formatting only. **PASS**
- **Principle V (Dynamic MCP Governance)**: MCP server registration, validation, discovery, approval, classification override, and activation are exposed strictly to `Administrator`; `auth_summary` is redacted. **PASS**
- **Principle VI (Security, RBAC & Isolation)**: UI route guards complement server-side RBAC; additive `GET /api/v1/stores` derives org/store scope strictly from `AuthenticatedContext`; untrusted strings rendered as escaped text; zero secrets in frontend code. **PASS**
- **Principle VII (A/H Classifications & Human Approval)**: `AUT-12`/`AUT-13` H-approvals and chat `ActionProposal`s require explicit UI confirmation/approval; proposal confirmation restricted to initiating user (`ADR-042`). **PASS**
- **Principle VIII & IX (Persistence, Audit & Verification)**: Pause/resume state, reconciliation, and verification evidence are persisted and read from PostgreSQL via backend APIs. **PASS**
- **Principle X (Automated Testing & Quality)**: Pytest integration tests for `GET /api/v1/stores` isolation + Vitest/RTL tests for all dashboard workflows. **PASS**
- **Principle XI & XII (API Contracts & Documentation)**: Typed TypeScript contracts mirror Pydantic schemas; `research.md`, `data-model.md`, `contracts/dashboard-api-and-ui.md`, and `quickstart.md` maintained. **PASS**

*Post-Phase 1 Re-Check*: All gates remain **PASS** with zero unjustified violations.

## Project Structure

### Documentation (this feature)

```text
specs/007-supervisor-dashboard/
├── spec.md
├── checklists/
│   └── requirements.md
├── plan.md
├── research.md
├── data-model.md
├── quickstart.md
└── contracts/
    └── dashboard-api-and-ui.md
```

### Source Code (repository root)

```text
backend/
├── src/app/
│   ├── api/v1/stores.py              # Additive GET /api/v1/stores endpoint
│   ├── repositories/store_repository.py
│   ├── services/store_service.py
│   └── schemas/store.py              # Additive StoreListResponse
└── tests/
    └── integration/
        └── test_stores_list.py       # Org & Manager store isolation tests

frontend/
├── index.html
├── package.json
├── tsconfig.json
├── vite.config.ts                    # Dev proxy (/api, /health, /ready -> :8000)
├── src/
│   ├── main.tsx
│   ├── App.tsx                       # Router + QueryClientProvider + Auth/Store providers
│   ├── api/
│   │   ├── client.ts                 # Fetch wrapper, single-flight refresh, ErrorResponse
│   │   ├── auth.ts
│   │   ├── stores.ts
│   │   ├── copilot.ts
│   │   ├── monitoring.ts
│   │   ├── executions.ts
│   │   ├── audit.ts
│   │   ├── mcp.ts
│   │   └── adminUsers.ts
│   ├── context/
│   │   ├── AuthContext.tsx
│   │   └── StoreContext.tsx
│   ├── components/
│   │   ├── layout/                   # AppShell, Sidebar, Header (store selector + pause badges)
│   │   └── common/                   # StatusBadge, ErrorBanner, EmptyState, ConfirmModal
│   ├── pages/
│   │   ├── LoginPage.tsx
│   │   ├── OverviewPage.tsx
│   │   ├── CopilotPage.tsx
│   │   ├── ApprovalsPage.tsx
│   │   ├── TasksExecutionPage.tsx
│   │   ├── MonitoringPage.tsx
│   │   ├── AuditLogsPage.tsx
│   │   ├── McpGovernancePage.tsx
│   │   ├── UserManagementPage.tsx
│   │   └── DocumentsPage.tsx         # Coming Soon placeholder (Feature 008)
│   └── types/
│       └── api.ts
└── tests/
    ├── setup.ts
    ├── auth-and-routing.test.tsx
    ├── overview-and-pause.test.tsx
    ├── copilot-and-approvals.test.tsx
    ├── tasks-and-monitoring.test.tsx
    ├── admin-governance.test.tsx
    └── documents-placeholder.test.tsx
```

**Structure Decision**: Web application layout (`backend/` + `frontend/`) matching `ADR-012` and `ADR-015`. Only `GET /api/v1/stores` (and its schema/service/repository/test) is added to `backend/`; all UI code lives in `frontend/`.

## Complexity Tracking

No Constitution violations requiring justification.
