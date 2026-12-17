# Local Demo Readiness Assessment

**Assessment Date**: 2026-12-18  
**Phase**: Phase 7 — Local Demo Readiness  
**Database**: `store_manager` (preserved without reset/reseed)

---

## 1. Environment & Configuration Verification

- **`.gitignore` / Git Hygiene**: `backend/.env` is ignored by `.gitignore` and untracked in Git (`git ls-files "*env*"` returns only `backend/.env.example`, `backend/alembic/env.py`, `frontend/src/vite-env.d.ts`).
- **Backend Configuration (`backend/.env.example` & `backend/.env`)**:
  - `MIGRATION_DATABASE_URL`, `DATABASE_URL` (`app_runtime`), `JWT_SECRET_KEY`, `BOOTSTRAP_ADMIN_PASSWORD`, `DEMO_MANAGER_PASSWORD`, and `GEMINI_API_KEY` are configured locally in `backend/.env`.
  - Default Gemini model is `gemini-3.5-flash-lite` (verified live). If `GEMINI_API_KEY` is unset, `GeminiLLMProvider` returns an actionable `502` (`"Gemini API key is not configured."`).
- **Frontend Configuration**: `frontend/vite.config.ts` proxies `/api`, `/health`, and `/ready` to `http://localhost:8000`; `VITE_API_BASE_URL` defaults to `""`.

---

## 2. Startup, Health & Shutdown Verification

| Check | Command / Endpoint | Result |
|---|---|---|
| Port Check | `lsof -i :8000 -i :5173` | Clear (no port conflicts) |
| Backend Startup | `cd backend && .venv/bin/uvicorn app.main:app --host 127.0.0.1 --port 8000` | Started cleanly on `:8000` |
| Worker Startup & Exit | `cd backend && .venv/bin/python -m app.cli run-execution-worker --max-iterations 1 --poll-interval 0.1` | Exited `0` cleanly |
| Frontend Startup | `cd frontend && npm run dev -- --host 127.0.0.1 --port 5173` | Ready in `108ms` on `:5173` |
| Backend `/health` & `/ready` | `GET http://127.0.0.1:8000/health`, `/ready` | `200 {"status": "ok"}` & `200 {"status": "ready", "database": "ok"}` |
| Frontend Proxy `/health` & `/ready` | `GET http://127.0.0.1:5173/health`, `/ready` | `200 {"status": "ok"}` & `200 {"status": "ready", "database": "ok"}` |
| Clean Restart Persistence | Killed `uvicorn`, restarted `uvicorn`, reloaded browser | Silent refresh (`POST /api/v1/auth/refresh` -> `200`) succeeded; all findings, approvals, tasks, conversations, and audit logs persisted |

---

## 3. Frontend Quality & Build Verification

| Check | Command | Result |
|---|---|---|
| Vitest Suite | `cd frontend && npm test` | **PASS** (6 test files, 11/11 tests passed) |
| TypeScript Check | `cd frontend && npx tsc --noEmit` | **PASS** (0 errors) |
| Production Build | `cd frontend && npm run build` | **PASS** (`1675` modules, 0 errors) |

---

## 4. Post-Restart Live Browser Verification (`http://127.0.0.1:5173/`)

- **Store Overview (`/`)**: Loaded persisted KPIs (`$7.98` / `$500.00`, `23` low-stock SKUs, `5` open findings, `21` open tasks, `Execution: active`, `Monitoring: active`).
- **AI Copilot (`/copilot`)**: Persisted conversations listed; live Gemini (`gemini-3.5-flash-lite`) answered `"Summarize our current open monitoring findings in one sentence."` (`200 OK`) accurately referencing all 5 open findings.
- **Monitoring (`/monitoring`)**, **Approvals (`/approvals`)**, **Tasks (`/tasks`)**, **Audit Logs (`/audit-logs`)**: All `200 OK` with persisted data.
- **Documents (`/documents`)**: Clearly displays `"Coming Soon — Feature 008"` deferred placeholder.
- **Console**: `0` JavaScript application errors.

---

## 5. Documentation & Known Limitations

- Created root `README.md` with local prerequisites, environment setup, role/migration/seed commands, backend/worker/frontend startup, health checks, demo account references (no secrets), and shutdown steps.
- **Known limitations**: No dedicated UI page for Feature 009 store memory CRUD (backend API + Copilot retrieval active); `CopilotPage` / `TasksExecutionPage` / `McpGovernancePage` initial `GET` queries do not render an `ErrorBanner` on failure.

