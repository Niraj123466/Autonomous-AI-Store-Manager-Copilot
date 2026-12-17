# 04 — Technology Stack & Key Engineering Decisions

Verified directly from `backend/pyproject.toml` and `frontend/package.json` (2026-12-18).

## 1. Technology Stack Inventory

| Layer | Technology | What It Is | Why This Project Uses It | Where It Is Used | Alternative |
|---|---|---|---|---|---|
| **Backend** | **Python 3.11+ (`3.12`)** | General-purpose language | Dominant ecosystem for FastAPI, SQLAlchemy, and AI/LangGraph. | `backend/src/app/` | Node.js / Go |
| **Backend** | **FastAPI** | Async/sync Python web framework | Automatic OpenAPI docs (`/docs`), Pydantic validation, dependency injection for auth. | `backend/src/app/main.py`, `api/v1/` | Django / Flask |
| **Backend** | **Pydantic v2** | Data validation & settings | Validates every API request/response and `.env` config (`pydantic-settings`). | `backend/src/app/schemas/`, `core/config.py` | Marshmallow |
| **Backend** | **SQLAlchemy 2.0** | Python ORM | Clean typed database models and parameterized queries (prevents SQL injection). | `backend/src/app/models/`, `repositories/` | Raw SQL / Tortoise |
| **Backend** | **Alembic** | Database migration tool | Version-controls schema changes (`0001` through `0008_runtime_grants`). | `backend/alembic/versions/` | Flyway / Liquibase |
| **Database** | **PostgreSQL 16** | Relational database | ACID transactions, `JSONB` for flexible evidence, role-based table grants (`app_runtime`). | Local `store_manager` DB | MySQL / SQLite |
| **Database** | **psycopg (v3)** | PostgreSQL driver | Fast modern driver with binary support for SQLAlchemy 2.0. | `backend/pyproject.toml` | `psycopg2` / `asyncpg` |
| **Security** | **PyJWT** | JSON Web Token library | Signs & verifies short-lived access tokens (`15m`) and refresh tokens (`7d`). | `backend/src/app/core/security.py` | `python-jose` |
| **Security** | **pwdlib (Argon2)** | Password hashing library | Memory-hard password hashing (stronger than plain bcrypt/SHA256). | `backend/src/app/core/security.py` | `passlib` / `bcrypt` |
| **Security** | **cryptography (Fernet)** | Symmetric encryption | Encrypts external MCP server bearer tokens in PostgreSQL. | `backend/src/app/services/mcp_credentials.py` | HashiCorp Vault |
| **AI** | **Google Gemini (`google-genai`)** | LLM API (`gemini-3.5-flash-lite`) | Fast, low-cost structured output & tool-calling for Copilot. | `backend/src/app/adapters/llm/gemini.py` | OpenAI / Claude |
| **AI** | **LangGraph** | Stateful AI workflow graph | Enforces explicit nodes/edges so read-only turns can never reach write tools. | `backend/src/app/services/copilot_graph.py` | Raw prompt loops |
| **Integration** | **MCP (`httpx` + `jsonschema`)** | Model Context Protocol | Lets Admins attach external Streamable HTTP tools with SSRF & schema checks. | `backend/src/app/adapters/mcp/`, `services/mcp_*` | Custom REST plugins |
| **Frontend** | **React 19 + TypeScript** | UI library + typed JS | Component-based SPA with compile-time type safety against API contracts. | `frontend/src/` | Vue / Next.js |
| **Frontend** | **Vite 6 + Tailwind CSS v4** | Build tool + utility CSS | Instant dev server with `/api` proxy and rapid clean UI styling. | `frontend/vite.config.ts`, `src/index.css` | Webpack / CRA |
| **Frontend** | **TanStack React Query v5** | Server-state caching | Handles loading, polling (`refetchInterval`), and cache invalidation on mutations. | `frontend/src/pages/*` | Redux / plain `fetch` |
| **Frontend** | **React Router v7** | Client-side routing | Protects routes (`ProtectedRoute` / `adminOnly`) and maps sidebar links. | `frontend/src/App.tsx` | TanStack Router |
| **Quality** | **pytest, Ruff, Mypy** | Backend test, lint, strict types | `141` tests, fast linting, strict static type checking (`133` files). | `backend/tests/`, `pyproject.toml` | unittest / flake8 |
| **Quality** | **Vitest, Testing Library, tsc** | Frontend test & typecheck | `12/12` component/routing tests + `tsc --noEmit` + Vite build. | `frontend/tests/` | Jest |

> **Verified Non-Usage**: **Docker**, **Docker Compose**, **Kubernetes**, **Redis**, and **Weaviate** are **not** used in the final implementation (deferred in Feature 008 / 011).

---

## 2. Top Engineering Decisions & Trade-Offs (Interview Ready)

1. **Structural Read/Write Tool Separation in LangGraph (`copilot_graph.py`)**:
   - *Decision*: Build two separate catalogs (`read_tools` vs `write_tools`). `retrieve_or_analyze` and `plan_node` only receive `read_tools`.
   - *Why*: Even if a prompt-injection tricks the LLM during Q&A, it physically cannot call a write tool.
2. **Separate Lifecycles for A-Type vs H-Type Actions**:
   - *Decision*: A-type (`AUT-11`, `AUT-22`, `AUT-30`) run under policy; H-type (`AUT-12`, `AUT-13`) pause at `HApprovalRequest` (`pending`) until a human approves.
   - *Why*: Prevents the AI from spending money or moving warehouse inventory autonomously while still automating safe routine work.
3. **Simulated Retail Systems in PostgreSQL (Feature 002)**:
   - *Decision*: Build real PostgreSQL tables for POS, ERP, WMS, HR, Task Desk + `SimulatedClock` instead of calling live external APIs.
   - *Why*: Enables deterministic testing, time-travel testing (advancing clock for `AUT-30`), and reliable local demos without external outages.
4. **Idempotency Keys & `reconciliation_required`**:
   - *Decision*: Every proposal and autonomous job uses a deterministic `idempotency_key` / `dedup_key`, and ambiguous outcomes enter `reconciliation_required`.
   - *Why*: Prevents duplicate purchase orders or double stock movements on network retries or worker crashes.
5. **Deferring RAG (008), Voice (010), K8s (011), and Copilot Streaming (`UX-002`)**:
   - *Decision*: Keep Copilot synchronous and defer RAG/Voice/K8s so core safety, RBAC, monitoring, execution, and audit trails are 100% solid and tested (`141` backend + `12` frontend tests).

