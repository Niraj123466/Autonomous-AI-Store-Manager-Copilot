# Phase 1: Security Threat Model

> **Phase**: Phase 1 — Design & Planning Only (Zero Code or DB Modifications)
> **Status**: Proposed Threat Model for Review

---

## 1. Threat Model Overview

This threat model covers the 13 core security threats for the Autonomous AI Store Manager's evolution to a dynamic, multi-tenant, NL-to-SQL, and workflow-driven platform. Controls are categorized into **Preventive**, **Detection**, and **Recovery**.

```mermaid
flowchart LR
    T["Untrusted Inputs\n(User Prompt / LLM SQL /\nMCP Response / Worker Job)"] --> P["Preventive Controls\n(RBAC, Guardrails, sqlglot AST,\nMCP Context, RLS, H-Approval)"]
    P --> D["Detection Controls\n(audit_logs, Drift Hash,\nInjection Telemetry, Lease Monitor)"]
    D --> R["Recovery Controls\n(reconciliation_required,\nVersion Rollback, Token Revoke)"]
```

---

## 2. Threat Matrix (13 Core Threats)

| # | Threat | Preventive Controls | Detection Controls | Recovery Controls |
|---|---|---|---|---|
| **1** | **Cross-organization access** | `deps.py` org checks; composite `(organization_id, store_id)` FKs; PostgreSQL `FORCE ROW LEVEL SECURITY` reading `security_ctx.active_contexts` (never raw GUCs). | `authz.denied` events in append-only `audit_logs`; cross-org integration tests under `app_runtime`. | Revoke compromised `user_sessions`; rotate JWT/schedule secrets; audit trail forensic review. |
| **2** | **Cross-store access** | `require_store_access` / `require_store_scope`; Manager `ck_users_manager_requires_store`; `security_ctx` (`scope_mode = 'store'`); MCP `tenant_context_mode` (fails closed when `'unconfigured'`). | `authz.denied` (`cross_store_access_denied`) in `audit_logs`. | Revoke session; disable offending user/MCP server; verify no cross-store writes via `audit_logs`. |
| **3** | **Malicious generated SQL** | `SET LOCAL ROLE analytics_readonly` (`NOBYPASSRLS`, zero `security_ctx.set_context` privilege); `analytics.*` `security_invoker = true` views + column-level grants; `sqlglot` AST validator (single `SELECT`, no DML/DDL/`pg_catalog`/`set_config`); `statement_timeout = 5000ms`; `LIMIT <= 200`. | Log rejected SQL ASTs + user/store context to `audit_logs` (`sql_query.blocked`). | Automatic query cancellation on timeout; zero DB write or context-manipulation capability on `analytics_readonly`. |
| **4** | **Prompt injection** (direct & indirect) | **Hard-block high-confidence injection in all environments (including demo)** using multi-signal structural patterns (avoiding simplistic single-keyword blocking that causes false positives); escape **both** `<untrusted_data` and `</untrusted_data>`; wrap prior assistant turns; structural read/write split; tool argument validation & authorization outside LLM; output PII/secret filtering. | `copilot.injection_suspected` and `copilot.injection_blocked` audit events. | Abort turn before LLM/tool execution; require human confirmation/`HApprovalRequest` for any write. |
| **5** | **Tool argument manipulation** (LLM or user) | Pydantic schema validation against `mcp_tools.input_schema_json`; MCP `'unconfigured'` fails closed; conflicting LLM-supplied `store_id`/`organization_id` rejected (not silently overwritten); Policy Engine threshold checks. | `audit_logs` records `validated_arguments_json`, `mcp.context_conflict`, and `spec_hash`. | Reject invalid/conflicting arguments pre-execution; H-approval gate catches high-impact parameter anomalies. |
| **6** | **MCP server returning untrusted data** | SSRF IP-pinning + 2 MiB response cap (`streamable_http.py`); `wrap_untrusted_data` delimiter isolation; schema hash drift detection (`MCPSchemaValidator`). | Schema drift auto-reverts tool to `pending_approval` + `is_active = false`; audit alert. | Disable compromised `mcp_servers` row (`is_active = false`); revoke `auth_config_json` credentials. |
| **7** | **Unauthorized workflow execution** | RBAC on `activity_definitions` publish/run; `AutonomousExecutionState` / `MonitoringState` pause fence; `autonomy_tier` enforced at step execution. | `audit_logs` records `actor_user_id`, `actor_role`, `workflow_execution_id`. | Pause store execution (`AutonomousExecutionState = 'paused'`); cancel queued/awaiting workflows. |
| **8** | **Approval bypass** | DB `CHECK` `ck_h_approvals_exec_requires_approved`; `require_initiator_for_confirm`; atomic `UPDATE ... WHERE approval_status = 'approved' AND execution_status = 'not_started'`; autonomous MCP writes require H-approval unless policy + idempotency + read-back verification are all satisfied. | `audit_logs` immutable trail of `h_approval.created` -> `approved` -> `executed`. | Reject execution; flag anomalous state transitions; review `h_approval_requests` audit trail. |
| **9** | **Duplicate execution** | `uq_workflow_execs_tenant_idem`, `uq_wf_exec_steps_tenant_idem`, `uq_workflow_execs_active_mutex` (for `AUT-13`/`AUT-12`); `SELECT ... FOR UPDATE SKIP LOCKED`; `allow_retries = False` for non-idempotent MCP writes. | `reconciliation_required` state alert on lease expiry during `executing`. | Manual/operator reconciliation workflow using `verification_evidence_json` read-back. |
| **10** | **Workflow version tampering** | PostgreSQL `BEFORE UPDATE` trigger on `activity_versions` blocking mutation of `published` rows; `spec_hash` SHA-256 verification before execution; `workflow_executions` pins `activity_version_id`. | `spec_hash` mismatch raises execution error + `security.integrity_violation` audit event. | Roll back `active_version_id` to last known-good published version. |
| **11** | **Background worker context leakage** | Worker claims job first, then opens a fresh store-scoped transaction calling `security_ctx.set_context(job.organization_id, job.store_id, 'system_worker', 'store')`; no shared global mutable state across jobs. | Assert `job.store_id == security_ctx.current_store_id()` before side effects; audit `system_worker` actions. | Lease expiry recovers stuck jobs; store pause fence halts further claims. |
| **12** | **Connection pool context leakage** | `security_ctx.active_contexts` keyed by `(pg_backend_pid(), pg_current_xact_id())` so new transactions never match prior context; SQLAlchemy `reset_on_return="rollback"`; `SET LOCAL ROLE` reverts on `COMMIT`/`ROLLBACK`; fail-closed RLS when no row exists for current `txid`. | Integration tests under `app_runtime` verifying pooled connection reuse returns 0 rows when context is unset. | Pool recycle / `DISCARD ALL` on error. |
| **13** | **Sensitive data exposure in logs or responses** | `AuditService.sanitize_details` recursive key redaction (`password`, `secret`, `token`, `dsn`, `api_key`, `ciphertext`); `analytics.*` views exclude PII/auth tables; output PII/secret regex filter on Copilot `assistant_response`. | Scan/alert on output guardrail redaction triggers. | Rotate leaked credentials/tokens immediately; purge non-audit caches if needed. |

---

## 3. Assumptions, Open Questions, Risks & Decisions Requiring Review

- **Assumptions**: `AuditService.sanitize_details` remains the single entry point for all new audit events.
- **Open Questions**: None remaining on prompt injection enforcement (hard-blocking high-confidence injection in all environments is adopted).
- **Risks**: Over-aggressive output redaction could mask legitimate SKU codes or numeric IDs; regex patterns must target structured secrets (JWTs, API keys, DSNs, emails/phones) rather than generic numbers.
- **Decisions Requiring Review**: Approve hard-blocking mode for high-confidence prompt injection and mandatory `H`-approval fallback for MCP writes lacking idempotency/verification contracts.

