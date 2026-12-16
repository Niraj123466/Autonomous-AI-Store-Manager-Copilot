# Quickstart & Validation Guide: Supervisor Dashboard (`007-supervisor-dashboard`)

**Date**: 2026-12-17  
**Feature**: `007-supervisor-dashboard`

---

## 1. Prerequisites

- Python 3.12+ and PostgreSQL running with Features 001–006 migrations applied and demo seed data loaded.
- Node.js 20+ (verified `v23.6.1`) and `npm` (`10.9.2`).

## 2. Backend Verification (Additive `GET /api/v1/stores`)

1. Start the FastAPI backend from `backend/`:
   ```bash
   uvicorn app.main:app --reload --port 8000
   ```
2. Run backend tests including the new store-list isolation tests:
   ```bash
   pytest backend/tests/integration/test_stores_list.py
   ```
   Expected: Organization isolation (Admin sees only own org stores) and Manager store isolation (Manager sees only assigned store) pass.

## 3. Frontend Setup & Test Verification

1. Install dependencies and run frontend tests from `frontend/`:
   ```bash
   npm install
   npm test
   ```
   Expected: All Vitest + React Testing Library workflow tests pass (Auth, Store Overview, Copilot & Action Proposals, H-Approvals, Tasks & Execution, Monitoring, Pause/Resume `DASH-02`, Audit Logs, MCP Governance, User Management, Documents Coming Soon placeholder).
2. Type-check and build production bundle:
   ```bash
   npm run build
   ```
   Expected: Zero TypeScript errors, zero secrets in `dist/`.
3. Start the Vite dev server:
   ```bash
   npm run dev
   ```
   Vite proxies `/api/*`, `/health`, and `/ready` to `http://localhost:8000`.

## 4. End-to-End Smoke Scenarios

1. **Manager Sign-In & Overview (`DASH-01`)**: Sign in as seeded Manager; verify Store Overview displays assigned store KPIs, simulated clock, open findings, and active/paused badges.
2. **Pause & Resume (`DASH-02`)**: Click Pause Autonomous Execution on Store Overview or Tasks & Execution with an optional reason; reload page and verify `paused` state persists and execution scan returns `skipped_paused`; click Resume and verify return to `active`.
3. **Copilot & Proposal Gate**: Ask a read-only sales question (verify evidence, zero proposals); request a state-changing action (verify `pending_confirmation` proposal card); confirm or reject.
4. **H-Approval Gate**: Review a pending `AUT-12` or `AUT-13` approval in Approvals; approve with reason and verify execution status updates.
5. **Admin Store Switching & Governance**: Sign in as Administrator; switch active store in header selector (`GET /api/v1/stores`); verify MCP Governance and User Management views work and are inaccessible to Manager accounts.
6. **Documents Placeholder**: Navigate to `/documents` as Manager or Administrator; verify Coming Soon message for Feature 008 renders with zero network errors.

