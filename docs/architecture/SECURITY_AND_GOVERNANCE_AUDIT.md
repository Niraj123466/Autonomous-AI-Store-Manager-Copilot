# Security and Governance Audit

> **Status**: Verified Phase 0 Audit
> **Scope**: Auth, RBAC, Store Isolation, MCP Security, Guardrails, SQL Safety, Secrets, Audit Integrity, and Worker Permissions

---

## 1. Existing Security Mechanisms (Verified)

1. **Authentication & Session Lifecycle (`core/security.py`, `core/deps.py`)**:
   - Argon2id password hashing (`pwdlib.PasswordHash.recommended()`).
   - Short-lived HS256 JWT access tokens (`15` min default) validated against live PostgreSQL `user_sessions` (`revoked_at IS NULL`, `expires_at > now`) and `users.is_active` on every request (`get_current_context`).
   - Opaque SHA-256-hashed refresh tokens (`7` days default) with single-use rotation tracking (`replaced_by_token_id`).
2. **RBAC & Store Isolation (`core/deps.py`, DB constraints)**:
   - Two roles (`Administrator`, `Manager`) enforced via `CHECK` constraints (`ck_users_role_valid`, `ck_users_manager_requires_store`).
   - `require_admin`, `require_store_access`, and `require_store_scope` enforce org and store boundaries; denials emit `authz.denied` audit events.
   - Composite FKs (`(organization_id, store_id) -> stores(organization_id, id)`) prevent cross-tenant relational references.
3. **MCP Security (`mcp_url_validator.py`, `mcp_credentials.py`, `mcp_schema_validator.py`, `streamable_http.py`)**:
   - SSRF protection with DNS resolution + IP pinning (`_build_pinned_target`) + `follow_redirects=False` + 2 MiB response cap.
   - `MultiFernet` credential encryption (`encrypted_db`) or `env_ref` with dangerous header blocklist (`host`, `proxy-authorization`, etc.) and redaction in responses/logs.
   - Default-deny tool governance (`effective_classification="write"`, `approval_status="pending_approval"`, `is_active=False`), plus automatic revert on schema hash drift or server URL/transport change.
4. **Human Approval & Tool Execution Controls (`copilot_graph.py`, `copilot_service.py`, `h_approval_service.py`)**:
   - Write tools are structurally excluded from `_run_read_only_tool_loop`.
   - Confirmations require `proposed_by_user_id == ctx.user_id` (`require_initiator_for_confirm=True`).
   - H-type actions require decoupled formal `HApprovalRequest` (`approve_and_execute`) with atomic status claims (`executing`).
   - Remote MCP write calls run with `allow_retries=False`.
5. **Audit Log Integrity (`models/audit_log.py`, `services/audit_service.py`, `0001_platform_foundation.py`)**:
   - PostgreSQL `trg_audit_logs_append_only` trigger + `REVOKE UPDATE, DELETE, TRUNCATE ON audit_logs FROM PUBLIC` + `app_runtime` granted `SELECT, INSERT` only.
   - `AuditService.sanitize_details` recursively redacts sensitive keys (`password`, `secret`, `token`, `authorization`, `dsn`, `api_key`, `ciphertext`, etc.).
   - `AuditService.list_events` restricts Managers to `visibility_scope == "store_policy_permitted"` in their own store.

---

## 2. Identified Vulnerabilities & Governance Gaps

| Area | Verified Gap / Risk | Impact on Target Autonomous Architecture |
|---|---|---|
| **Database Isolation (RLS)** | **No PostgreSQL Row-Level Security (RLS)** policies exist on any table. Isolation relies on app-layer `WHERE store_id = ...` filters and composite FKs. | **Critical for Dynamic Query Engine (NL-to-SQL)**: An LLM-generated SQL query executed via `app_runtime` could read other stores/orgs or sensitive tables (`users`, `mcp_servers`) unless isolated by a dedicated read-only DB role + RLS + SQL AST validation. |
| **Prompt-Injection Defenses** | `detect_prompt_injection_signals` (`copilot_guardrails.py`) is **telemetry-only** (logs `copilot.injection_suspected` without blocking). `wrap_untrusted_data` escapes `</untrusted_data>` but not `<untrusted_data>`, and prior `assistant` messages in `_wrapped_history` are unwrapped. | Indirect prompt injection via MCP tool outputs, store memories, or customer complaints could influence tool argument extraction in `propose_action_node` or NL-to-SQL generation. |
| **Output Guardrails** | No post-generation validation or PII/secret redaction on free-text `assistant_response` in `CopilotGraph`. | LLM could echo sensitive operational data or hallucinate policy claims outside structured tool outputs. |
| **MCP Store-Context Enforcement** | External MCP tools do not automatically receive verified `organization_id` / `store_id` context in headers or injected arguments; they rely on LLM-populated `input_schema_json` arguments. | A Manager could prompt the LLM to pass a different `store_id` to an org-wide MCP server unless the platform enforces tenant context injection or argument validation. |
| **HTTP / CORS / Rate-Limit Middleware** | `create_app()` (`main.py`) registers **no** CORS middleware, security headers middleware, or rate-limiting middleware. | Production deployment and browser-based multi-origin access require explicit CORS, CSRF/CSP, and per-user/endpoint rate limits (especially on `/auth/login` and `/copilot/*/messages`). |
| **JWT & Frontend Token Storage** | Frontend (`api/client.ts`) stores `asm_access_token` and `asm_refresh_token` in `sessionStorage` (accessible to any XSS script), rather than `HttpOnly` cookies. | XSS would expose Bearer tokens; `SafeMarkdown.tsx` mitigates Markdown XSS, but `HttpOnly` cookies or strict CSP are stronger for production. |
| **Background Worker & Schedule Auth** | `AutonomousWorkerService` shares `DATABASE_URL` (`app_runtime`) with the API and has no separate least-privilege DB role; `execution_schedule_token` / `monitoring_schedule_token` are static shared secrets. | Compromising worker or schedule token grants broad `app_runtime` table access across all stores in the allowlist. |
| **Policy Enforcement Gaps** | `McpGovernancePage.tsx` hardcodes `action_policy` (`allowed_roles: ["Administrator", "Manager"]`) on approval; `CopilotService` / `AutonomousExecutionService` have no unified Policy Engine evaluating risk tiers, dollar/quantity thresholds, or department-level autonomy rules. | Cannot express fine-grained policies (e.g., "Auto-approve POs < \$500, require H-approval >= \$500"). |
| **Secret Handling (`core/config.py`)** | `mcp_credentials_encryption_key` and `jwt_secret_key` have local dev defaults; `env_ref` reads `os.getenv` from the API process environment, meaning any compromised env var in the API container is exposed if misconfigured. | Production requires strict startup validation forbidding default secrets and isolating connector secrets. |

---

## 3. Recommended Safeguards for Evolution

1. **Dynamic Query Engine Isolation**: Provision a dedicated PostgreSQL `analytics_readonly` role with `SELECT`-only access to an explicit allowlisted schema/view set, enforce PostgreSQL RLS (`SET LOCAL app.current_store_id = ...`), parse/validate SQL AST (e.g., `sqlglot`: single `SELECT` only, no `pg_catalog`/`information_schema`/DDL/DML, mandatory `LIMIT` and `statement_timeout`).
2. **Blocking Guardrail Mode & Output Filtering**: Upgrade `copilot_guardrails.py` to support configurable block-on-high-confidence-injection, escape opening `<untrusted_data` tags, wrap prior assistant turns, and add output PII/secret redaction.
3. **Unified Policy Engine**: Introduce a centralized `PolicyEvaluationService` that evaluates autonomy tier (`read_only`, `auto_execute`, `confirm_required`, `h_approval_required`) using both capability metadata and runtime argument thresholds (e.g., quantity/cost).
4. **MCP Tenant Context Injection**: Support server-level `tenant_context_mode` (e.g., injecting `X-Organization-Id` / `X-Store-Id` headers or validating `store_id` arguments against `ctx.store_id`).
5. **Production HTTP Middleware**: Add configurable `CORSMiddleware`, security headers, and rate limiting in `main.py`.

