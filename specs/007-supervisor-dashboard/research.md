# Research & Technical Decisions: Supervisor Dashboard (`007-supervisor-dashboard`)

**Date**: 2026-12-17  
**Feature**: `007-supervisor-dashboard`

---

## 1. Frontend Build Tooling & Framework (`ADR-015`)

- **Decision**: React 19 + TypeScript (strict mode) with **Vite** (`@vitejs/plugin-react`), **React Router** (`react-router-dom`), **TanStack Query** (`@tanstack/react-query`), **Tailwind CSS**, and **Lucide React** (`lucide-react`).
- **Rationale**:
  - `ADR-015` mandates React + TypeScript as a single web application.
  - Vite provides fast local HMR, zero-config TypeScript bundling, and built-in `server.proxy` for `/api`, `/health`, and `/ready` to `http://localhost:8000` (avoiding unnecessary CORS modifications to `backend/src/app/main.py` while keeping production deployments same-origin ready).
  - TanStack Query handles server-state caching, loading/error states, configurable background polling for live store operations, and cache invalidation after mutations (pause/resume, approvals, finding transitions, MCP governance).
- **Alternatives Considered**:
  - Next.js / SSR: Rejected because the backend is already a standalone FastAPI service (`ADR-012`) and an SPA avoids duplicating server/auth layers.
  - Redux / custom `useEffect` fetchers: Rejected due to boilerplate and lack of built-in request deduplication, stale-while-revalidate, and polling controls.

## 2. Authentication, Token Storage & Refresh Lifecycle

- **Decision**: Store `access_token` and `refresh_token` in `sessionStorage` (or memory-backed session store synced to `sessionStorage` for tab reload continuity), attach `Authorization: Bearer <access_token>` to all `/api/v1/*` requests, and implement a **single-flight refresh lock** on `401 AUTH_UNAUTHORIZED` / expired token before retrying the failed request once.
- **Rationale**:
  - Feature 001 (`001-platform-foundation`) implements rotating `refresh_tokens` with **replay detection**: if two concurrent requests attempt to refresh with the same `refresh_token`, the second triggers replay detection and revokes the entire session family.
  - A single-flight promise lock in the API client guarantees at most one `POST /api/v1/auth/refresh` call is in flight at any time.
  - If refresh fails or `AUTH_SESSION_REVOKED` is returned (e.g., Admin deactivated user), the client immediately clears session state and redirects to `/login`.
- **Alternatives Considered**:
  - `localStorage` without single-flight lock: Risks multi-request refresh race conditions triggering Feature 001's replay revocation.
  - HttpOnly cookies: Would require modifying Feature 001's JWT/refresh contract (`POST /api/v1/auth/login` returns JSON tokens).

## 3. Additive `GET /api/v1/stores` Endpoint for Store Discovery

- **Decision**: Add `GET /api/v1/stores` to `backend/src/app/api/v1/stores.py` returning `StoreListResponse(items: list[StoreDetail])` scoped strictly by `AuthenticatedContext` (`ctx.organization_id`, `ctx.role`, `ctx.store_id`).
- **Rationale**:
  - `User.store_id` is nullable for `Administrator` (`ck_users_manager_requires_store` requires non-null `store_id` only for `Manager`). Without `GET /api/v1/stores`, an Administrator has no API way to discover stores in their organization.
  - Deriving scope solely from `ctx` on the server prevents trusting frontend-supplied `organization_id` or arbitrary `store_id` parameters.
  - Existing `GET /api/v1/stores/{store_id}` and all Features 001–006 behavior remain completely unchanged.
- **Alternatives Considered**:
  - Hardcoding a demo store UUID in frontend config: Rejected because it violates multi-store extensibility (`ADR-009`, `SEC-04`) and breaks when seeded UUIDs vary across test/dev databases.

## 4. Frontend Testing Strategy

- **Decision**: **Vitest** + **React Testing Library** (`@testing-library/react`, `@testing-library/user-event`) + `jsdom` for unit, component, and workflow tests in `frontend/tests/`, paired with **Pytest** integration tests in `backend/tests/integration/test_stores_list.py` for the additive `GET /api/v1/stores` endpoint.
- **Rationale**:
  - Vitest integrates natively with Vite's TypeScript and module resolution, executing fast deterministic UI workflow tests (including RBAC route guards, H-approval gates, pause/resume state, proposal ownership, and Documents placeholder).
  - Keeps backend `pytest` suite (`ADR-018`) focused on server-side isolation and API contract verification.
- **Alternatives Considered**:
  - Playwright-only testing: Slower for unit/component feedback; can be added later in `011-deployment` or E2E smoke checks if desired, while Vitest + RTL covers `DASH-01`/`DASH-02` UI workflows deterministically.

## 5. Untrusted Content & Prompt-Injection UI Safety (`SEC-02`, `FR-013`)

- **Decision**: Render all backend-sourced operational text (finding titles/evidence, ticket descriptions, SKU names, MCP tool descriptions/schemas, and copilot messages) strictly as escaped React text nodes or formatted JSON `<pre>` blocks—never `dangerouslySetInnerHTML` or raw HTML/markdown-to-HTML injection.
- **Rationale**:
  - Constitution Principle VI and `SEC-02` require treating product/ticket fields, documents, and MCP metadata as untrusted data. Escaped text rendering eliminates XSS and UI-spoofing risks from maliciously crafted tool or ticket strings.

