# Phase 2 Design Summary: Universal Capability Registry & Policy Engine

> **Phase**: Phase 2 — Design-Only Specification (Zero Code, SQL, Migration, or Git Changes)
> **Status**: Ready for Architecture Review
> **Scope**: Executive Summary, Implementation Audit Findings, Architectural Decisions, and Unresolved Questions

---

## 1. Executive Summary

Phase 2 designs the **Universal Capability Registry** and **Deterministic Policy Engine** that decouple supermarket business operations across all 12 departments from hardcoded Python adapters and fragmented authorization checks.

### Key Architectural Outcomes
1. **Standardized `UniversalCapabilityContract`**: Unifies `internal`, `mcp`, `analytics`, and `platform` capabilities under one 19-dimension contract with strict relational vs. JSONB separation and immutable `capability_versions`.
2. **5-State Capability Trust Pipeline**: Separates `Discovered -> Registered -> Validated -> Authorized -> Enabled`, ensuring MCP discovery never implies trust or executability.
3. **Deterministic `PolicyEngine`**: Evaluates RBAC, tenant/store scope, financial/quantity thresholds, working hours, pause fences, and health into `ALLOW`, `DENY`, `REQUIRE_APPROVAL`, or `ALLOW_WITH_CONSTRAINTS`—completely independent of the LLM.
4. **Minimal Schema Extension**: Adds 5 focused tables (`capability_definitions`, `capability_versions`, `capability_health`, `policy_definitions`, `policy_evaluation_logs`) with `FORCE ROW LEVEL SECURITY` and immutable triggers, avoiding duplication of `mcp_tools` and `policy_records`.
5. **100% Legacy `MON`/`AUT` Continuity**: Preserves `A`-type (`AUT-11`, `AUT-22`, `AUT-30`) and `H`-type (`AUT-12`, `AUT-13`) semantics and `AUT-13`-before-`AUT-12` precedence.

---

## 2. Repository Audit: Implementation vs. Documentation Discrepancies

Inspecting the actual backend and frontend code revealed 4 concrete differences from Phase 0/1 documentation:
1. **`allowed_roles` in `mcp_tools.action_policy_json` is never enforced**: `CopilotToolCatalog.build_catalog` and `MCPToolRepository.list_tools` do not filter by `allowed_roles`, even though `CAPABILITY_AND_INTEGRATION_AUDIT.md` states role filtering is enforced.
2. **`requires_h_approval` is missing from `MCPActionPolicyInput`**: `copilot_graph.py:467` reads `action_policy_json.get("requires_h_approval", False)`, but `schemas/mcp.py` (`MCPActionPolicyInput`) only defines `allowed_roles`, `require_confirmation`, and `notes`.
3. **Silent MCP tool name collisions**: `copilot_tool_catalog.py` keys MCP tools as `f"mcp.{tool.name}"`, causing silent overwrites if two healthy servers expose the same tool name.
4. **Hardcoded `McpGovernancePage.tsx` approval payload**: The frontend hardcodes `allowed_roles: ["Administrator", "Manager"]` on tool approval without exposing role or H-approval configuration.

---

## 3. Unresolved Design Decisions Requiring Review

1. **Global vs. Per-Org Built-In Capability Rows**: Should built-in `internal` / `platform` capabilities be seeded once as platform-global templates (`organization_id IS NULL`) and overridden per-org/store only via `policy_definitions`, or cloned per organization? *(Recommended: platform-global `organization_id IS NULL` rows for built-ins, with org/store enablement and threshold overrides in `policy_definitions`.)*
2. **Financial Cost Lookup for Thresholds**: When `AUT-12` or a custom procurement capability passes `sku_id` and `quantity` without `unit_price`, should `PolicyEngine` look up `SKU.unit_price` / `Supplier` cost from PostgreSQL or require `estimated_cost` in the capability's normalized input? *(Recommended: `PolicyEngine` resolves `SKU.unit_price` authoritatively from PostgreSQL so the LLM cannot under-report cost.)*
3. **Circuit-Breaker Thresholds**: Default `consecutive_failures = 5` and `circuit_open_seconds = 60`—should these be configurable per `mcp_servers` row or global settings?

---

## 4. Phase 2 Documentation Index

1. [CAPABILITY_REGISTRY_DESIGN.md](file:///Users/nirajvaijinathmore/Desktop/autonomous-store-manager/docs/architecture/phase-2/CAPABILITY_REGISTRY_DESIGN.md) — Registry architecture, 5-state lifecycle, collision detection, and health tracking.
2. [CAPABILITY_CONTRACT_SPECIFICATION.md](file:///Users/nirajvaijinathmore/Desktop/autonomous-store-manager/docs/architecture/phase-2/CAPABILITY_CONTRACT_SPECIFICATION.md) — 19-dimension `UniversalCapabilityContract`, relational/JSONB split, and versioning.
3. [POLICY_ENGINE_DESIGN.md](file:///Users/nirajvaijinathmore/Desktop/autonomous-store-manager/docs/architecture/phase-2/POLICY_ENGINE_DESIGN.md) — Deterministic 4-outcome `PolicyEngine`, thresholds, working hours, and autonomy rules.
4. [CAPABILITY_EXECUTION_FLOW.md](file:///Users/nirajvaijinathmore/Desktop/autonomous-store-manager/docs/architecture/phase-2/CAPABILITY_EXECUTION_FLOW.md) — 10-step end-to-end flow, MCP registration, approval lifecycle, and failure handling.
5. [DATABASE_DESIGN.md](file:///Users/nirajvaijinathmore/Desktop/autonomous-store-manager/docs/architecture/phase-2/DATABASE_DESIGN.md) — 5 new tables, 2 extensions, ER diagram, RLS, and rollback preservation.
6. [SECURITY_AND_GOVERNANCE.md](file:///Users/nirajvaijinathmore/Desktop/autonomous-store-manager/docs/architecture/phase-2/SECURITY_AND_GOVERNANCE.md) — 10 security requirements, Phase 1 ticket/pool continuity, and fail-closed controls.
7. [LEGACY_COMPATIBILITY_DESIGN.md](file:///Users/nirajvaijinathmore/Desktop/autonomous-store-manager/docs/architecture/phase-2/LEGACY_COMPATIBILITY_DESIGN.md) — `MON`/`AUT` preservation, bug fixes, and future Supervisor Dashboard UI implications.
8. [TESTING_AND_ACCEPTANCE_CRITERIA.md](file:///Users/nirajvaijinathmore/Desktop/autonomous-store-manager/docs/architecture/phase-2/TESTING_AND_ACCEPTANCE_CRITERIA.md) — 20 Phase 2 test suites + Phase 1 mandatory acceptance criteria.
9. [PHASE_2_DESIGN_SUMMARY.md](file:///Users/nirajvaijinathmore/Desktop/autonomous-store-manager/docs/architecture/phase-2/PHASE_2_DESIGN_SUMMARY.md) — Executive summary, audit findings, and open decisions.
10. [PHASE_2_1_DESIGN_CORRECTIONS.md](file:///Users/nirajvaijinathmore/Desktop/autonomous-store-manager/docs/architecture/phase-2/PHASE_2_1_DESIGN_CORRECTIONS.md) — Phase 2.1 design corrections resolving lifecycle, uniqueness, financial resolution, approval binding, relaxation, reproducibility, and DB FK integrity.
11. [PHASE_2_FINAL_ARCHITECTURE_REVIEW.md](file:///Users/nirajvaijinathmore/Desktop/autonomous-store-manager/docs/architecture/phase-2/PHASE_2_FINAL_ARCHITECTURE_REVIEW.md) — Final Phase 2 architecture review, cross-document consistency checklist, and implementation readiness verdict.

