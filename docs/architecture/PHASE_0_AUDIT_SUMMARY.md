# Phase 0 Audit Summary

> **Status**: Complete (Audit Only — Zero Application Code Modified)
> **Date**: 2026-12-20

---

## 1. Executive Summary

The **Autonomous AI Store Manager** has a remarkably solid engineering foundation for a demo/v1 platform:
- **41 PostgreSQL tables** across **8 Alembic migrations** (`0001`–`0008`) with strict composite foreign keys, `app_runtime` least-privilege grants, and an append-only `audit_logs` trigger.
- **Security-hardened MCP Registry** (`StreamableHttpMCPTransport`, `MCPUrlValidator` SSRF/IP-pinning, `CredentialVault` MultiFernet/env_ref, `MCPSchemaValidator` drift detection, default-deny tool governance).
- **Safe Conversational Copilot** (`CopilotGraph` on LangGraph + `GeminiLLMProvider`) that structurally separates read-only tool loops from write `ActionProposal`s and formal `HApprovalRequest`s.
- **Resilient Autonomous Worker** (`AutonomousWorkerService`) using `SELECT ... FOR UPDATE SKIP LOCKED`, stage-aware lease recovery (`reconciliation_required` on `executing` crashes), and PostgreSQL read-back verification.
- **Functional React 19 Supervisor Dashboard** with all **9 pages** genuinely wired to backend APIs.

However, **dynamic plug-and-play autonomy across all supermarket departments is currently blocked** because:
1. All internal capabilities (`14` read, `5` write), monitoring evaluators (`MON-01,05,07,09,10`), and autonomous rules (`AUT-11,12,13,22,30`) are **hardcoded in Python** and locked down by SQL `CHECK` constraints.
2. The autonomous execution worker **cannot invoke MCP tools** (only Copilot can).
3. There is **no Dynamic Query Engine (NL-to-SQL)**, **no PostgreSQL RLS**, **no generic multi-step Workflow Engine**, and **no Activity Builder / Policy UI**.

---

## 2. Architecture Readiness Scorecard

| Dimension | Readiness | Assessment |
|---|---|---|
| **Relational Core & Tenant Schema** | **High** | 41 tables with composite `(organization_id, store_id)` FKs; needs RLS + new activity/workflow tables. |
| **MCP Connector Layer** | **High** | Production-grade SSRF, MultiFernet, schema hash drift, and Streamable HTTP transport already built. |
| **Human Approval & Audit Trail** | **High** | `HApprovalRequest`, `ActionProposal`, and append-only `AuditLog` are directly reusable. |
| **AI / Copilot Orchestration** | **Medium** | Safe read/write split exists; needs Dynamic Query intent, Activity Creation intent, and stronger injection blocking. |
| **Activity & Workflow Engine** | **Low** | Monitoring and autonomous rules are hardcoded Python; `AutonomousExecutionJob` is single-step only. |
| **Dynamic Query (NL-to-SQL)** | **Low** | Missing SQL validator, curated schema catalog, `analytics_readonly` DB role, and RLS. |
| **Frontend Extensibility** | **Medium** | Clean React 19 + React Query patterns; missing flow/DAG library, Activity Builder, Policy UI, and Memory UI. |

---

## 3. Unresolved Technical Decisions Requiring Approval

Before starting Phase 1 implementation, the following architectural decisions require manager/owner sign-off:

1. **Dynamic Query Engine Isolation Model**: Approve creating a dedicated PostgreSQL `analytics_readonly` role + PostgreSQL Row-Level Security (RLS) policies on queryable tables/views, rather than relying on application-level SQL rewriting alone.
2. **Legacy `MON-*` / `AUT-*` Migration Strategy**: Decide whether to (a) keep existing `MON-*`/`AUT-*` evaluators running alongside the new `Dynamic Activity Engine` during a transition period, or (b) migrate them immediately into seeded `activity_definitions` rows and drop the hardcoded `CHECK` constraints.
3. **MCP Store-Context Injection Contract**: Decide how org-wide MCP servers should receive store scope (`X-Store-Id` HTTP header vs. mandatory `store_id` argument injection) when invoked by Store Managers or autonomous workflows.
4. **Visual Activity Builder Library**: Approve adding a graph/DAG UI dependency (e.g., `@xyflow/react`) vs. starting with a structured step-list/form-based Activity Builder in Phase 5.
5. **Prompt-Injection Enforcement Mode**: Decide whether `detect_prompt_injection_signals` should hard-block requests when injection patterns are detected (vs. current telemetry-only logging) and whether to add an LLM/regex output guardrail.
6. **Autonomous MCP Write Idempotency Policy**: Decide whether autonomous workflows should be allowed to invoke external MCP write tools automatically (`A`-type) or require `H`-approval whenever an MCP tool lacks a verifiable idempotency/read-back contract.

---

## 4. Audit Documentation Index

- [CURRENT_ARCHITECTURE.md](file:///Users/nirajvaijinathmore/Desktop/autonomous-store-manager/docs/architecture/CURRENT_ARCHITECTURE.md)
- [DATABASE_AUDIT.md](file:///Users/nirajvaijinathmore/Desktop/autonomous-store-manager/docs/architecture/DATABASE_AUDIT.md)
- [CAPABILITY_AND_INTEGRATION_AUDIT.md](file:///Users/nirajvaijinathmore/Desktop/autonomous-store-manager/docs/architecture/CAPABILITY_AND_INTEGRATION_AUDIT.md)
- [ACTIVITY_AND_WORKFLOW_AUDIT.md](file:///Users/nirajvaijinathmore/Desktop/autonomous-store-manager/docs/architecture/ACTIVITY_AND_WORKFLOW_AUDIT.md)
- [SECURITY_AND_GOVERNANCE_AUDIT.md](file:///Users/nirajvaijinathmore/Desktop/autonomous-store-manager/docs/architecture/SECURITY_AND_GOVERNANCE_AUDIT.md)
- [ARCHITECTURE_GAP_ANALYSIS.md](file:///Users/nirajvaijinathmore/Desktop/autonomous-store-manager/docs/architecture/ARCHITECTURE_GAP_ANALYSIS.md)

