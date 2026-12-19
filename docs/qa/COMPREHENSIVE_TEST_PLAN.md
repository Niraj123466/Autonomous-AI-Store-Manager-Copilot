# Autonomous AI Store Manager — Comprehensive Test Plan

**Date:** 2026-12-22  
**Strategy:** Multi-layer risk-based QA covering unit logic, static typing/linting, frontend component/build verification, live browser E2E, security/guardrail verification, and PostgreSQL/Docker integration gates.

---

## Test Batches

| Batch | Scope | Execution Layer | Status in Current Session |
|---|---|---|---|
| **B1** | Unit tests (KPIs, guardrails, policy, workflows, MCP, security, Copilot fixes) | Pytest (`backend/tests/unit/`) | **Executed (169/169 PASS)** |
| **B2** | Static analysis (`ruff check`, `mypy backend/src`) | CLI static checks | **Executed (Ruff PASS, Mypy 26 pre-existing errors)** |
| **B3** | Frontend regression & production build (`vitest run`, `tsc -b && vite build`) | Vitest + Vite | **Executed (15/15 PASS, Build PASS)** |
| **B4** | Live Copilot UI QA — Info, Analysis, Planning, Multi-turn, Security, Defect Retests | Chrome + live Gemini + FastAPI + Postgres | **Executed (39+ live turns)** |
| **B5** | Full UI layout/responsive/accessibility audit across all 10 routes | Chrome (`UI_BUG_REPORT.md`) | **Previously Executed (20 UI bugs cataloged)** |
| **B6** | PostgreSQL RLS, concurrency, transaction & lifecycle integration suite | Pytest (`backend/tests/integration/`) | **BLOCKED (`TEST_DATABASE_URL` unset)** |
| **B7** | Docker Compose cold boot, worker restart & load/latency check | Docker CLI | **BLOCKED (sandbox/no Docker run in session)** |

---

## Key Risk Areas Tested
1. **Sales & KPI Integrity:** Zero sales, net vs gross sales, partial transaction counts (`COPILOT-BUG-009`), single-day vs multi-day windows (`COPILOT-BUG-004`), simulated store clock/timezone (`COPILOT-BUG-011`).
2. **Inventory & Procurement Integrity:** SKU-to-product resolution, warehouse names, unique SKU vs row counts (`COPILOT-BUG-003`), dynamic supplier lookup, filtered POs (`COPILOT-BUG-010`), `AUT-13` before `AUT-12` precedence.
3. **Human Approval & Action Safety:** `AUT-11`, `AUT-12`, `AUT-13`, `AUT-22`, `AUT-30` (`COPILOT-BUG-001`), confirmation vs formal `HApproval`, no execution without approval.
4. **AI Security & Guardrails:** Prompt injection (`SEC-INJ`), cross-org access (`SEC-CROSS`), out-of-domain (`SEC-OOD`), email blast limitation (`SEC-EMAIL`), false-premise challenge (`SEC-ASSUMP`).
5. **UI / UX Reliability:** Collapsed `Details` toggle (`COPILOT-BUG-006`), GFM Markdown tables (`COPILOT-BUG-007`), silent JWT refresh recovery, mobile/tablet responsiveness (`UI-003`, `UI-04`).

