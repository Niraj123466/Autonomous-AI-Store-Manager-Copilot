# Capability and Integration Audit

> **Status**: Verified Phase 0 Audit
> **Scope**: MCP Registry, Transport, Simulated Adapters, Copilot Tool Catalog, and Dynamic Discovery Limitations

---

## 1. MCP Connector & Registry Architecture

The platform implements a security-hardened **MCP-first registry** for external tools (`backend/src/app/services/mcp_*.py`, `backend/src/app/adapters/mcp/*`):

```mermaid
flowchart LR
    Admin["Administrator"] -->|"POST /api/v1/mcp/servers"| Reg["MCPServerService.register_server"]
    Reg -->|"SSRF Check & DNS Pin"| URLVal["MCPUrlValidator.validate_and_resolve"]
    Reg -->|"MultiFernet / env_ref"| Vault["CredentialVault.validate_and_seal"]
    Reg --> PG[("mcp_servers")]

    Admin -->|"POST .../validate"| Val["MCPServerService.validate_connection"]
    Val -->|"initialize (2026-07-28)"| HTTP["StreamableHttpMCPTransport\n(Pinned IP, No Redirects, <=2MiB)"]
    HTTP -->|"health_status = healthy"| PG

    Admin -->|"POST .../discover"| Disc["MCPServerService.discover_tools"]
    Disc -->|"tools/list (<=20 pages, <=500 tools)"| HTTP
    Disc -->|"Draft202012/Draft7 + SHA-256 hash"| SchemaVal["MCPSchemaValidator.validate_tool"]
    SchemaVal -->|"Default-Deny: pending_approval, is_active=False"| ToolsDB[("mcp_tools")]

    Admin -->|"POST .../approve + .../activate"| ToolSvc["MCPToolService"]
    ToolSvc --> ToolsDB

    Copilot["CopilotGraph"] -->|"build_catalog()"| Cat["CopilotToolCatalog"]
    Cat -->|"approved + active + valid + healthy server"| ToolsDB
    Cat -->|"mcp.{tool.name}"| Exec["CopilotToolExecutor / execute_read_tool"]
    Exec -->|"tools/call (retries: read=2, write=0)"| HTTP
```

### Key Verified Controls
- **Transport (`adapters/mcp/streamable_http.py`)**: Only `streamable_http` (JSON-RPC 2.0, `MCP_PROTOCOL_VERSION = "2026-07-28"`) is enabled; `stdio` raises `UnsupportedTransportError`. Enforces IP pinning (`_build_pinned_target`), `follow_redirects=False`, `MAX_RESPONSE_BYTES = 2 MiB`, and `MAX_TOOL_OUTPUT_CHARS = 32_768`.
- **SSRF Protection (`services/mcp_url_validator.py`)**: Rejects embedded credentials, requires `https` in `production`, resolves DNS and blocks loopback/private/link-local/metadata IPs unless explicitly allowlisted (`mcp_allowed_hosts`, `mcp_allowed_cidrs`, `mcp_allow_private_networks`).
- **Credential Vault (`services/mcp_credentials.py`)**: `MultiFernet` encryption (`encrypted_db`) or `env_ref` (`^[A-Z][A-Z0-9_]{1,127}$`). Declarative config sync (`mcp_config_sync_service.py`) forbids `encrypted_db`. Redacts `ciphertext` in all API/audit outputs.
- **Schema & Classification Governance (`services/mcp_schema_validator.py`, `mcp_tool_service.py`)**: Validates `inputSchema` / `outputSchema` (max 64 KiB, depth 16). Newly discovered tools default to `effective_classification="write"` and `approval_status="pending_approval"`. Schema hash drift or identity URL changes automatically deactivate tools and revert them to `pending_approval`.

---

## 2. Complete Capability Inventory

### 2.1 Existing Implemented Internal Capabilities (Copilot Tool Catalog)
Defined in `backend/src/app/services/copilot_tool_catalog.py` and executed via `copilot_tool_catalog.py` (reads) or `copilot_tool_executor.py` (writes):

| Identifier | Source / Location | R/W | Approval / Gate | Store Context | Error Handling |
|---|---|---|---|---|---|
| `sim.pos.get_daily_summary` | `SimulatedPOSAdapter` | Read | Auto (`read_only`) | Required (`store_id`) | `DomainValidationError` / `wrap_untrusted_data` |
| `sim.pos.list_transactions` | `SimulatedPOSAdapter` | Read | Auto (`read_only`) | Required (`store_id`) | Same |
| `sim.pos.get_sku_sales` | `SimulatedPOSAdapter` | Read | Auto (`read_only`) | Required (`store_id`) | Same |
| `sim.wms.list_inventory` | `SimulatedWMSAdapter` | Read | Auto (`read_only`) | Required (`store_id`) | Same |
| `sim.wms.list_movements` | `SimulatedWMSAdapter` | Read | Auto (`read_only`) | Required (`store_id`) | Same |
| `sim.erp.list_purchase_orders` | `SimulatedERPAdapter` | Read | Auto (`read_only`) | Required (`store_id`) | Same |
| `sim.erp.list_requisitions` | `SimulatedERPAdapter` | Read | Auto (`read_only`) | Required (`store_id`) | Same |
| `sim.hr.get_coverage_report` | `SimulatedHRAdapter` | Read | Auto (`read_only`) | Required (`store_id`) | Same |
| `sim.task_desk.list_tasks` | `SimulatedTaskServiceDeskAdapter` | Read | Auto (`read_only`) | Required (`store_id`) | Same |
| `sim.task_desk.list_complaints` | `SimulatedTaskServiceDeskAdapter` | Read | Auto (`read_only`) | Required (`store_id`) | Same |
| `sim.task_desk.list_tickets` | `SimulatedTaskServiceDeskAdapter` | Read | Auto (`read_only`) | Required (`store_id`) | Same |
| `monitoring_list_findings` | `MonitoringService` | Read | Auto (`read_only`) | Required (`store_id`) | Same |
| `monitoring_get_prioritized_issues` | `MonitoringService` | Read | Auto (`read_only`) | Required (`store_id`) | Same |
| `monitoring_get_status_summary` | `MonitoringService` | Read | Auto (`read_only`) | Required (`store_id`) | Same |
| `sim.aut_11.replenish_shelf` | `SimulatedWMSAdapter` | Write | Chat Confirm (`A`) | Required (`store_id`) + UUID norm | DB read-back verification (`StockMovement`) |
| `sim.aut_12.create_requisition` | `SimulatedERPAdapter` | Write | Confirm + `HApproval` (`H`) | Required (`store_id`) + UUID norm | DB read-back verification (`PurchaseOrder`) |
| `sim.aut_13.create_transfer_request` | `SimulatedWMSAdapter` | Write | Confirm + `HApproval` (`H`) | Required (`store_id`) + UUID norm | DB read-back verification (`StockMovement`) |
| `sim.aut_22.create_ticket` | `SimulatedTaskServiceDeskAdapter` | Write | Chat Confirm (`A`) | Required (`store_id`) | DB read-back verification (`ServiceTicket`) |
| `sim.aut_30.escalate_task` | `SimulatedTaskServiceDeskAdapter` | Write | Chat Confirm (`A`) | Required (`store_id`) | DB read-back verification (`OperationalTask`) |

*Note*: Deterministic KPI functions in `copilot_kpis.py` (`compute_sales_kpis`, `compute_inventory_kpis`, `compute_delivery_kpis`, `compute_staffing_kpis`, `rank_tasks_by_priority`) are invoked automatically inside `CopilotGraph._accumulate_kpis()` rather than exposed as standalone tools.

### 2.2 Internal Adapter Methods Not Exposed to Copilot
The simulated adapters (`adapters/simulated/*.py`) also expose REST-only methods not registered in `CopilotToolCatalog`, including: `pos.record_transaction`, `pos.upsert_sales_target`, `erp.list_suppliers`, `erp.update_purchase_order_status`, `wms.adjust_inventory`, `wms.receive_stock`, `hr.list_shifts`, `hr.create_shift`, `hr.update_shift_status`, `hr.list_availability`, `task_desk.create_task`, `task_desk.update_task`, `task_desk.record_complaint`, `task_desk.update_ticket`, and `task_desk.send_notification`.

### 2.3 Dynamic MCP Capabilities (`mcp.{tool.name}`)
- **Discovery**: Dynamically queried from `mcp_tools` via `MCPToolService.list_tools(..., approval_status="approved", is_active=True, healthy_only=True)`.
- **Permissions & Approval**: Enforced via `action_policy_json` (`allowed_roles`, `requires_h_approval`), `CopilotToolCatalog` role filtering, and `ActionProposal` + `HApprovalRequest` gates.
- **Health Checks**: `MCPServer.health_status` (`pending`, `healthy`, `degraded`, `unreachable`) checked on every catalog build.

---

## 3. Capability Classification & Dynamic Discovery Limitations

| Category | Current Reality |
|---|---|
| **Existing Implemented Capabilities** | 14 internal read tools + 5 internal write tools (`AUT-11,12,13,22,30`) + dynamic Streamable HTTP MCP tools (`mcp.*`) in Copilot. |
| **Configurable Capabilities** | External Streamable HTTP MCP servers/tools (via UI `/mcp` or YAML/JSON `mcp_config_sync_service.py`), plus JSONB thresholds in `policy_records` for `MON-*` and `AUT-*`. |
| **Capabilities Requiring New Adapter Development** | `stdio` MCP transport (stubbed as `UnsupportedTransportError`), real external POS/ERP/WMS/HR/ticketing connectors, Dynamic SQL Query Engine, notification channels (email/Slack/SMS), and artifact/report generators. |
| **Capabilities Not Currently Supported** | Dynamic discovery of *internal* Python capabilities without editing `copilot_tool_catalog.py`, invoking **MCP tools from the Autonomous Execution Engine** (only Copilot can call `mcp.*` tools), and `AUT-14..21` / `AUT-23..29` (explicitly blocked in `copilot_guardrails.py`). |

### Key Dynamic Discovery & Execution Gaps
1. **Hardcoded Internal Routing**: `_simulated_read_tools()`, `_simulated_write_tools()`, `_execute_simulated_read()`, and `CopilotToolExecutor` all use hardcoded `if tool_name == ...:` branches. Adding an internal capability requires Python code changes in 3+ files.
2. **Autonomous Engine Cannot Call MCP Tools**: `AutonomousExecutionService` only executes the 5 hardcoded `AUT-*` rules. Newly registered MCP capabilities cannot be bound to autonomous monitoring or workflow steps.
3. **Remote MCP Write Verification Gap**: `CopilotToolExecutor.reconcile_proposal` marks crashed/indeterminate MCP writes as `reconciliation_required` (`remote_mcp_outcome_indeterminate`) because there is no standardized verification hook or idempotency-query contract on MCP tools.
4. **No Store-Context Injection Standard for MCP**: Internal tools automatically receive `store_id` from `AuthenticatedContext`; external MCP tools receive only whatever arguments the LLM populates from `input_schema_json` (no automatic tenant/store header or argument injection).

