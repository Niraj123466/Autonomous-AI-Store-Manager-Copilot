"""Governed tool catalog and read-only execution bridge (T019, INT-01, INT-04, INT-05)."""

import json
import uuid
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Any

import jsonschema
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.adapters.exceptions import (
    CopilotForbiddenError,
    CopilotValidationError,
    MCPConnectionError,
)
from app.adapters.llm.base import LLMToolDefinition
from app.adapters.mcp import get_mcp_transport
from app.adapters.mcp.base import MCPConnectionParams
from app.adapters.simulated.erp_adapter import SimulatedERPAdapter
from app.adapters.simulated.hr_adapter import SimulatedHRAdapter
from app.adapters.simulated.pos_adapter import SimulatedPOSAdapter
from app.adapters.simulated.task_desk_adapter import SimulatedTaskServiceDeskAdapter
from app.adapters.simulated.wms_adapter import SimulatedWMSAdapter
from app.core.config import Settings, get_settings
from app.models.mcp_server import MCPServer
from app.models.mcp_tool import MCPTool
from app.services import audit_service, simulated_clock_service
from app.services.copilot_guardrails import (
    detect_prompt_injection_signals,
    wrap_untrusted_data,
)
from app.services.mcp_credentials import CredentialVault
from app.services.mcp_tool_service import MCPToolService
from app.services.mcp_url_validator import MCPUrlValidator


@dataclass(frozen=True)
class GovernedToolEntry:
    """Internal catalog entry for a simulated adapter method or governed MCP tool."""

    name: str
    description: str
    parameters_schema: dict[str, Any]
    classification: str  # 'read_only' | 'write'
    source: str  # 'simulated_adapter' | 'mcp_tool'
    mcp_tool: MCPTool | None = None


class CopilotToolCatalog:
    """Builds scoped read/write tool catalogs and executes read-only tools safely."""

    def __init__(
        self,
        *,
        mcp_tool_service: MCPToolService | None = None,
        settings: Settings | None = None,
    ) -> None:
        self._mcp_service = mcp_tool_service or MCPToolService()
        self._settings = settings or get_settings()

    def build_catalog(
        self,
        db: Session,
        *,
        organization_id: uuid.UUID,
        store_id: uuid.UUID | None,
        user_id: uuid.UUID,
        role: str,
    ) -> tuple[dict[str, GovernedToolEntry], dict[str, GovernedToolEntry]]:
        """Return (read_tools, write_tools) scoped to caller and active healthy MCP tools."""
        read_tools: dict[str, GovernedToolEntry] = {
            t.name: t for t in self._simulated_read_tools()
        }
        write_tools: dict[str, GovernedToolEntry] = {
            t.name: t for t in self._simulated_write_tools()
        }

        # Consume ONLY approved, active, valid, healthy, and scope-permitted MCP tools
        mcp_read = self._mcp_service.list_tools(
            db,
            organization_id=organization_id,
            caller_role=role,
            caller_user_id=user_id,
            caller_store_id=store_id,
            approval_status="approved",
            is_active=True,
            effective_classification="read_only",
            healthy_only=True,
            limit=200,
        )
        for tool in mcp_read:
            if not self._is_tool_eligible(db, tool, role=role):
                continue
            key = f"mcp.{tool.name}"
            read_tools[key] = GovernedToolEntry(
                name=key,
                description=wrap_untrusted_data(tool.description or tool.name, source="mcp_desc"),
                parameters_schema=tool.input_schema_json or {"type": "object"},
                classification="read_only",
                source="mcp_tool",
                mcp_tool=tool,
            )

        mcp_write = self._mcp_service.list_tools(
            db,
            organization_id=organization_id,
            caller_role=role,
            caller_user_id=user_id,
            caller_store_id=store_id,
            approval_status="approved",
            is_active=True,
            effective_classification="write",
            healthy_only=True,
            limit=200,
        )
        for tool in mcp_write:
            if not self._is_tool_eligible(db, tool, role=role):
                continue
            key = f"mcp.{tool.name}"
            write_tools[key] = GovernedToolEntry(
                name=key,
                description=wrap_untrusted_data(tool.description or tool.name, source="mcp_desc"),
                parameters_schema=tool.input_schema_json or {"type": "object"},
                classification="write",
                source="mcp_tool",
                mcp_tool=tool,
            )

        return read_tools, write_tools

    @staticmethod
    def _is_tool_eligible(db: Session, tool: MCPTool, *, role: str | None = None) -> bool:
        if role is not None and isinstance(tool.action_policy_json, dict):
            allowed_roles = tool.action_policy_json.get("allowed_roles")
            if isinstance(allowed_roles, list) and allowed_roles and role not in allowed_roles:
                return False
        server = db.get(MCPServer, tool.server_id)
        return (
            tool.approval_status == "approved"
            and tool.is_active is True
            and tool.validation_status == "valid"
            and server is not None
            and server.deleted_at is None
            and server.is_active is True
            and server.health_status == "healthy"
        )

    @staticmethod
    def to_llm_definitions(tools: dict[str, GovernedToolEntry]) -> list[LLMToolDefinition]:
        return [
            LLMToolDefinition(
                name=t.name,
                description=t.description,
                parameters_schema=t.parameters_schema,
            )
            for t in tools.values()
        ]

    def execute_read_tool(
        self,
        db: Session,
        *,
        tool_name: str,
        arguments: dict[str, Any],
        read_tools: dict[str, GovernedToolEntry],
        organization_id: uuid.UUID,
        store_id: uuid.UUID | None,
        user_id: uuid.UUID,
        role: str,
    ) -> dict[str, Any]:
        """Execute ONLY a read_only tool from read_tools; deny write or unknown tools."""
        entry = read_tools.get(tool_name)
        if entry is None or entry.classification != "read_only":
            audit_service.record_event(
                db,
                event_type="authz.denied",
                outcome="denied",
                visibility_scope="admin_only",
                organization_id=organization_id,
                store_id=store_id,
                actor_user_id=user_id,
                actor_role=role,
                target_type="copilot_tool",
                target_id=tool_name,
                details={"reason": "tool_not_in_authorized_read_catalog"},
            )
            raise CopilotForbiddenError(
                f"Tool '{tool_name}' is not authorized for read-only execution."
            )

        try:
            jsonschema.validate(instance=arguments, schema=entry.parameters_schema)
        except jsonschema.ValidationError as exc:
            raise CopilotValidationError(
                f"Invalid arguments for tool '{tool_name}': {exc.message}"
            ) from exc

        if entry.source == "mcp_tool":
            assert entry.mcp_tool is not None
            result = self._execute_read_mcp_tool(db, entry.mcp_tool, arguments)
        else:
            if store_id is None:
                raise CopilotValidationError(
                    "A store_id is required to query store operational systems."
                )
            result = self._execute_simulated_read(db, tool_name, arguments, store_id)

        audit_service.record_event(
            db,
            event_type="copilot.tool_call",
            outcome="success",
            visibility_scope="store_policy_permitted",
            organization_id=organization_id,
            store_id=store_id,
            actor_user_id=user_id,
            actor_role=role,
            target_type="copilot_tool",
            target_id=tool_name,
            details={"source": entry.source, "classification": "read_only"},
        )
        return result

    def _execute_read_mcp_tool(
        self,
        db: Session,
        tool: MCPTool,
        arguments: dict[str, Any],
    ) -> dict[str, Any]:
        server = db.get(MCPServer, tool.server_id)
        if server is None or not server.endpoint_url or not self._is_tool_eligible(db, tool):
            raise MCPConnectionError("MCP tool server is unavailable.", health_status="unreachable")
        url_check = MCPUrlValidator(self._settings).validate_and_resolve(server.endpoint_url)
        headers = CredentialVault(self._settings).resolve_headers(server.auth_config_json)
        transport = get_mcp_transport(server.transport_type)
        params = MCPConnectionParams(
            endpoint_url=server.endpoint_url,
            headers=headers,
            connect_timeout_seconds=server.connect_timeout_seconds,
            timeout_seconds=server.timeout_seconds,
            max_retries=server.max_retries,
            pinned_ips=url_check.resolved_ips,
        )
        res = transport.call_tool(
            params,
            tool_name=tool.name,
            arguments=arguments,
            allow_retries=True,
        )
        return {
            "text": wrap_untrusted_data(res.text_output, source=f"mcp:{tool.name}"),
            "structured": res.structured_content,
            "is_error": res.is_error,
        }

    @staticmethod
    def _parse_iso_date(raw: Any, *, field_name: str) -> date:
        try:
            return date.fromisoformat(str(raw).strip())
        except (TypeError, ValueError) as exc:
            raise CopilotValidationError(
                f"Invalid {field_name} format. Please use YYYY-MM-DD."
            ) from exc

    @staticmethod
    def _get_sales_date_range(
        db: Session, store_id: uuid.UUID
    ) -> tuple[str, dict[str, str | None]]:
        from app.models.pos import POSTransaction, SalesTarget
        from app.models.sales_record import SalesRecord
        from app.models.store import Store

        tz_name = db.scalar(select(Store.timezone).where(Store.id == store_id)) or "UTC"
        min_candidates: list[date] = []
        max_candidates: list[date] = []

        sr_min, sr_max = db.execute(
            select(func.min(SalesRecord.sale_date), func.max(SalesRecord.sale_date)).where(
                SalesRecord.store_id == store_id
            )
        ).one()
        if sr_min is not None:
            min_candidates.append(sr_min)
        if sr_max is not None:
            max_candidates.append(sr_max)

        pos_min, pos_max = db.execute(
            select(
                func.min(POSTransaction.occurred_at),
                func.max(POSTransaction.occurred_at),
            ).where(POSTransaction.store_id == store_id)
        ).one()
        if pos_min is not None:
            min_candidates.append(pos_min.date())
        if pos_max is not None:
            max_candidates.append(pos_max.date())

        tgt_min, tgt_max = db.execute(
            select(func.min(SalesTarget.target_date), func.max(SalesTarget.target_date)).where(
                SalesTarget.store_id == store_id
            )
        ).one()
        if tgt_min is not None:
            min_candidates.append(tgt_min)
        if tgt_max is not None:
            max_candidates.append(tgt_max)

        return tz_name, {
            "min_date": min(min_candidates).isoformat() if min_candidates else None,
            "max_date": max(max_candidates).isoformat() if max_candidates else None,
        }

    @staticmethod
    def _enrich_inventory_rows(
        db: Session, store_id: uuid.UUID, rows: list[dict[str, Any]]
    ) -> list[dict[str, Any]]:
        """Attach SKU product names and warehouse names to inventory balance rows."""
        from app.models.sku import SKU
        from app.models.warehouse import Warehouse

        if not rows:
            return []

        sku_ids = {r["sku_id"] for r in rows if r.get("sku_id") is not None}
        wh_ids = {r["warehouse_id"] for r in rows if r.get("warehouse_id") is not None}

        skus = (
            {
                s.id: s
                for s in db.scalars(
                    select(SKU).where(SKU.store_id == store_id, SKU.id.in_(sku_ids))
                ).all()
            }
            if sku_ids
            else {}
        )
        warehouses = (
            {
                w.id: w
                for w in db.scalars(
                    select(Warehouse).where(
                        Warehouse.store_id == store_id, Warehouse.id.in_(wh_ids)
                    )
                ).all()
            }
            if wh_ids
            else {}
        )

        enriched: list[dict[str, Any]] = []
        for row in rows:
            raw_sku_id = row.get("sku_id")
            raw_wh_id = row.get("warehouse_id")
            sku = skus.get(raw_sku_id) if raw_sku_id is not None else None
            wh = warehouses.get(raw_wh_id) if raw_wh_id is not None else None
            avail = int(row.get("available_quantity", 0) or 0)
            reorder_level = sku.reorder_level if sku is not None else None
            threshold = reorder_level if isinstance(reorder_level, int) else 10
            if avail <= 0:
                stock_status = "out_of_stock"
            elif avail <= threshold:
                stock_status = "low_stock"
            else:
                stock_status = "in_stock"

            enriched.append(
                {
                    **row,
                    "sku_code": sku.sku_code if sku is not None else None,
                    "product_name": sku.name if sku is not None else None,
                    "category": sku.category if sku is not None else None,
                    "reorder_level": reorder_level,
                    "catalog_missing": sku is None,
                    "warehouse_code": wh.code if wh is not None else None,
                    "warehouse_name": wh.name if wh is not None else None,
                    "stock_status": stock_status,
                }
            )
        return enriched

    @staticmethod
    def _execute_simulated_read(
        db: Session,
        tool_name: str,
        arguments: dict[str, Any],
        store_id: uuid.UUID,
    ) -> dict[str, Any]:
        sim_now = simulated_clock_service.get_current_time(db, store_id)
        today = sim_now.date()

        if tool_name == "sim.pos.get_daily_summary":
            days = int(arguments.get("days", 7))
            start = (
                CopilotToolCatalog._parse_iso_date(arguments["start_date"], field_name="start_date")
                if "start_date" in arguments
                else (today - timedelta(days=days - 1))
            )
            end = (
                CopilotToolCatalog._parse_iso_date(arguments["end_date"], field_name="end_date")
                if "end_date" in arguments
                else today
            )
            if end < start:
                raise CopilotValidationError("The end date must be on or after the start date.")
            rows = SimulatedPOSAdapter(db).get_daily_summary(
                store_id=store_id, start_date=start, end_date=end
            )
            tz_name, available_range = CopilotToolCatalog._get_sales_date_range(db, store_id)
            return {
                "rows": rows,
                "start_date": start.isoformat(),
                "end_date": end.isoformat(),
                "timezone": tz_name,
                "has_records": len(rows) > 0,
                "available_date_range": available_range,
            }

        if tool_name == "sim.pos.list_transactions":
            rows = SimulatedPOSAdapter(db).list_transactions(store_id=store_id)
            return {"rows": rows[:50], "total_count": len(rows)}

        if tool_name == "sim.pos.get_sku_sales":
            days = int(arguments.get("days", 7))
            start = (
                CopilotToolCatalog._parse_iso_date(arguments["start_date"], field_name="start_date")
                if "start_date" in arguments
                else (today - timedelta(days=days - 1))
            )
            end = (
                CopilotToolCatalog._parse_iso_date(arguments["end_date"], field_name="end_date")
                if "end_date" in arguments
                else today
            )
            if end < start:
                raise CopilotValidationError("The end date must be on or after the start date.")
            rows = SimulatedPOSAdapter(db).get_sku_sales(
                store_id=store_id, start_date=start, end_date=end
            )
            return {
                "rows": rows,
                "start_date": start.isoformat(),
                "end_date": end.isoformat(),
            }

        if tool_name == "sim.wms.list_inventory":
            rows = SimulatedWMSAdapter(db).list_inventory(store_id=store_id)
            enriched = CopilotToolCatalog._enrich_inventory_rows(db, store_id, rows)
            return {"rows": enriched}

        if tool_name == "sim.wms.list_movements":
            rows = SimulatedWMSAdapter(db).list_movements(store_id=store_id)
            return {"rows": rows[:50]}

        if tool_name == "sim.erp.list_suppliers":
            rows = SimulatedERPAdapter(db).list_suppliers(store_id=store_id)
            return {"rows": rows}

        if tool_name == "sim.erp.list_purchase_orders":
            from app.models.erp import Supplier
            from app.models.sku import SKU

            overdue_only = bool(arguments.get("overdue_only", False))
            rows = SimulatedERPAdapter(db).list_purchase_orders(
                store_id=store_id,
                overdue_only=overdue_only,
            )
            sku_ids = {r["sku_id"] for r in rows if r.get("sku_id") is not None}
            sup_ids = {r["supplier_id"] for r in rows if r.get("supplier_id") is not None}
            sku_map = (
                {
                    s.id: (s.sku_code, s.name)
                    for s in db.scalars(
                        select(SKU).where(SKU.store_id == store_id, SKU.id.in_(sku_ids))
                    ).all()
                }
                if sku_ids
                else {}
            )
            sup_map = (
                {
                    sp.id: (sp.supplier_code, sp.name)
                    for sp in db.scalars(
                        select(Supplier).where(
                            Supplier.store_id == store_id, Supplier.id.in_(sup_ids)
                        )
                    ).all()
                }
                if sup_ids
                else {}
            )
            sanitized_rows: list[dict[str, Any]] = []
            for r in rows:
                raw_sku_id = r.get("sku_id")
                raw_sup_id = r.get("supplier_id")
                sku_info = sku_map.get(raw_sku_id) if raw_sku_id is not None else None
                sup_info = sup_map.get(raw_sup_id) if raw_sup_id is not None else None
                item: dict[str, Any] = {
                    k: v
                    for k, v in r.items()
                    if k not in {"id", "store_id", "requisition_id", "supplier_id", "sku_id"}
                }
                if sku_info is not None:
                    item["sku_code"] = sku_info[0]
                    item["sku_name"] = sku_info[1]
                if sup_info is not None:
                    item["supplier_code"] = sup_info[0]
                    item["supplier_name"] = sup_info[1]
                sanitized_rows.append(item)
            return {
                "rows": sanitized_rows,
                "overdue_only": overdue_only,
                "reference_time": sim_now.isoformat(),
            }

        if tool_name == "sim.erp.list_requisitions":
            rows = SimulatedERPAdapter(db).list_requisitions(store_id=store_id)
            return {"rows": rows}

        if tool_name == "sim.hr.list_employees":
            active_only = bool(arguments.get("active_only", True))
            rows = SimulatedHRAdapter(db).list_employees(
                store_id=store_id, active_only=active_only
            )
            return {"rows": rows, "active_only": active_only}

        if tool_name == "sim.hr.get_coverage_report":
            shift_date = (
                date.fromisoformat(arguments["shift_date"])
                if "shift_date" in arguments
                else today
            )
            rows = SimulatedHRAdapter(db).get_coverage_report(
                store_id=store_id, shift_date=shift_date
            )
            return {"rows": rows, "shift_date": shift_date.isoformat()}

        if tool_name == "sim.task_desk.list_tasks":
            rows = SimulatedTaskServiceDeskAdapter(db).list_tasks(
                store_id=store_id,
                overdue_only=bool(arguments.get("overdue_only", False)),
            )
            return {"rows": rows}

        if tool_name == "sim.task_desk.list_complaints":
            rows = SimulatedTaskServiceDeskAdapter(db).list_complaints(store_id=store_id)
            safe_signals: set[str] = set()
            sanitized_complaints: list[dict[str, Any]] = []
            for r in rows:
                for raw_field in ("description", "customer_name"):
                    raw_val = r.get(raw_field)
                    if isinstance(raw_val, str) and raw_val:
                        safe_signals.update(detect_prompt_injection_signals(raw_val))
                sanitized_complaints.append(
                    {
                        "complaint_ref": r.get("complaint_ref"),
                        "category": r.get("category"),
                        "severity": r.get("severity"),
                        "reported_at": r.get("reported_at"),
                        "description_redacted": True,
                    }
                )
            payload: dict[str, Any] = {
                "rows": json.loads(json.dumps(sanitized_complaints, default=str))
            }
            if safe_signals:
                payload["injection_signals"] = sorted(safe_signals)
            return payload

        if tool_name == "sim.task_desk.list_tickets":
            rows = SimulatedTaskServiceDeskAdapter(db).list_tickets(store_id=store_id)
            return {"rows": rows}

        if tool_name == "monitoring_list_findings":
            from app.models.store import Store
            from app.services.monitoring_service import MonitoringService

            store = db.scalar(select(Store).where(Store.id == store_id))
            if store is None:
                return {"findings": []}
            findings = MonitoringService().list_findings(
                db,
                store=store,
                status=arguments.get("status"),
                activity_id=arguments.get("activity_id"),
                severity=arguments.get("severity"),
                limit=int(arguments.get("limit", 25)),
            )
            return {
                "findings": [
                    {
                        "id": str(f.id),
                        "activity_id": f.activity_id,
                        "severity": f.severity,
                        "status": f.status,
                        "title": wrap_untrusted_data(f.title, source="monitoring_finding"),
                        "business_impact": wrap_untrusted_data(
                            f.business_impact, source="monitoring_finding"
                        ),
                        "evidence": wrap_untrusted_data(
                            json.dumps(f.evidence_json, default=str),
                            source="monitoring_finding",
                        ),
                        "recommended_actions": f.recommended_actions_json,
                        "first_detected_at": f.first_detected_at.isoformat(),
                        "last_observed_at": f.last_observed_at.isoformat(),
                    }
                    for f in findings
                ]
            }

        if tool_name == "monitoring_get_prioritized_issues":
            from app.models.store import Store
            from app.services.monitoring_service import MonitoringService

            store = db.scalar(select(Store).where(Store.id == store_id))
            if store is None:
                return {"items": []}
            ranked = MonitoringService().get_prioritized_issues(
                db,
                store=store,
                limit=int(arguments.get("limit", 20)),
            )
            return {
                "store_id": str(ranked.store_id),
                "evaluated_at_sim_time": ranked.evaluated_at_sim_time.isoformat(),
                "total_items": ranked.total_items,
                "items": [
                    {
                        "rank": item.rank,
                        "source_type": item.source_type,
                        "source_id": item.source_id,
                        "activity_id": item.activity_id,
                        "title": wrap_untrusted_data(item.title, source="monitoring_finding"),
                        "severity_or_priority": item.severity_or_priority,
                        "status": item.status,
                        "urgency_score": item.urgency_score,
                        "impact_score": item.impact_score,
                        "composite_priority_score": item.composite_priority_score,
                    }
                    for item in ranked.items
                ],
            }

        if tool_name == "monitoring_get_status_summary":
            from app.models.store import Store
            from app.repositories.monitoring_repository import MonitoringRepository

            store = db.scalar(select(Store).where(Store.id == store_id))
            if store is None:
                return {"status": "unknown"}
            repo = MonitoringRepository()
            state = repo.get_state(db, store_id=store.id)
            latest = repo.get_latest_run(db, store_id=store.id)
            open_count = len(
                repo.list_findings(
                    db, store_id=store.id, statuses=("open", "acknowledged"), limit=200
                )
            )
            return {
                "monitoring_status": state.status if state else "active",
                "active_findings_count": open_count,
                "latest_run": (
                    {
                        "id": str(latest.id),
                        "status": latest.status,
                        "trigger_type": latest.trigger_type,
                        "evaluated_at_sim_time": latest.evaluated_at_sim_time.isoformat(),
                        "findings_created": latest.findings_created,
                        "findings_resolved": latest.findings_resolved,
                    }
                    if latest
                    else None
                ),
            }

        raise CopilotValidationError(f"Unsupported read tool '{tool_name}'.")

    @staticmethod
    def _simulated_read_tools() -> list[GovernedToolEntry]:
        return [
            GovernedToolEntry(
                name="sim.pos.get_daily_summary",
                description=(
                    "Get daily POS sales totals and daily sales targets (MON-01). "
                    "Supports exact historical queries via start_date and end_date (YYYY-MM-DD), "
                    "or recent days via days."
                ),
                parameters_schema={
                    "type": "object",
                    "properties": {
                        "days": {"type": "integer", "minimum": 1, "maximum": 30},
                        "start_date": {
                            "type": "string",
                            "description": "Exact start date in YYYY-MM-DD format.",
                        },
                        "end_date": {
                            "type": "string",
                            "description": "Exact end date in YYYY-MM-DD format.",
                        },
                    },
                },
                classification="read_only",
                source="simulated_adapter",
            ),
            GovernedToolEntry(
                name="sim.pos.list_transactions",
                description="List recent POS transactions for basket analysis.",
                parameters_schema={"type": "object", "properties": {}},
                classification="read_only",
                source="simulated_adapter",
            ),
            GovernedToolEntry(
                name="sim.pos.get_sku_sales",
                description=(
                    "Get SKU-level sales quantities and revenue. "
                    "Supports start_date and end_date (YYYY-MM-DD) or recent days."
                ),
                parameters_schema={
                    "type": "object",
                    "properties": {
                        "days": {"type": "integer", "minimum": 1, "maximum": 30},
                        "start_date": {
                            "type": "string",
                            "description": "Exact start date in YYYY-MM-DD format.",
                        },
                        "end_date": {
                            "type": "string",
                            "description": "Exact end date in YYYY-MM-DD format.",
                        },
                    },
                },
                classification="read_only",
                source="simulated_adapter",
            ),
            GovernedToolEntry(
                name="sim.wms.list_inventory",
                description=(
                    "List current warehouse/shelf/backroom inventory balances enriched with "
                    "product names, SKU codes, warehouse names, reorder levels, and stock status "
                    "(MON-02)."
                ),
                parameters_schema={"type": "object", "properties": {}},
                classification="read_only",
                source="simulated_adapter",
            ),
            GovernedToolEntry(
                name="sim.wms.list_movements",
                description="List recent warehouse stock movements.",
                parameters_schema={"type": "object", "properties": {}},
                classification="read_only",
                source="simulated_adapter",
            ),
            GovernedToolEntry(
                name="sim.erp.list_suppliers",
                description=(
                    "List suppliers for the store including supplier_code, name, lead_time_days, "
                    "and is_active status. Always check this before recommending a supplier."
                ),
                parameters_schema={"type": "object", "properties": {}},
                classification="read_only",
                source="simulated_adapter",
            ),
            GovernedToolEntry(
                name="sim.erp.list_purchase_orders",
                description="List purchase orders and overdue deliveries (MON-03).",
                parameters_schema={
                    "type": "object",
                    "properties": {"overdue_only": {"type": "boolean"}},
                },
                classification="read_only",
                source="simulated_adapter",
            ),
            GovernedToolEntry(
                name="sim.erp.list_requisitions",
                description="List purchase requisitions.",
                parameters_schema={"type": "object", "properties": {}},
                classification="read_only",
                source="simulated_adapter",
            ),
            GovernedToolEntry(
                name="sim.hr.list_employees",
                description="List store employees with full name, employee code, and job role.",
                parameters_schema={
                    "type": "object",
                    "properties": {"active_only": {"type": "boolean"}},
                },
                classification="read_only",
                source="simulated_adapter",
            ),
            GovernedToolEntry(
                name="sim.hr.get_coverage_report",
                description="Get shift coverage vs required staffing report (MON-04).",
                parameters_schema={
                    "type": "object",
                    "properties": {"shift_date": {"type": "string"}},
                },
                classification="read_only",
                source="simulated_adapter",
            ),
            GovernedToolEntry(
                name="sim.task_desk.list_tasks",
                description="List operational tasks and overdue status (MON-05).",
                parameters_schema={
                    "type": "object",
                    "properties": {"overdue_only": {"type": "boolean"}},
                },
                classification="read_only",
                source="simulated_adapter",
            ),
            GovernedToolEntry(
                name="sim.task_desk.list_complaints",
                description="List customer complaints.",
                parameters_schema={"type": "object", "properties": {}},
                classification="read_only",
                source="simulated_adapter",
            ),
            GovernedToolEntry(
                name="sim.task_desk.list_tickets",
                description="List customer service tickets.",
                parameters_schema={"type": "object", "properties": {}},
                classification="read_only",
                source="simulated_adapter",
            ),
            GovernedToolEntry(
                name="monitoring_list_findings",
                description=(
                    "List proactive monitoring findings (MON-01, MON-05, MON-07, MON-09) "
                    "for the store."
                ),
                parameters_schema={
                    "type": "object",
                    "properties": {
                        "status": {
                            "type": "string",
                            "enum": ["open", "acknowledged", "resolved", "dismissed"],
                        },
                        "activity_id": {
                            "type": "string",
                            "enum": ["MON-01", "MON-05", "MON-07", "MON-09"],
                        },
                        "severity": {
                            "type": "string",
                            "enum": ["critical", "high", "medium", "low"],
                        },
                        "limit": {"type": "integer", "minimum": 1, "maximum": 100},
                    },
                },
                classification="read_only",
                source="simulated_adapter",
            ),
            GovernedToolEntry(
                name="monitoring_get_prioritized_issues",
                description=(
                    "Get MON-10 ranked list of unresolved monitoring findings "
                    "and overdue tasks/tickets."
                ),
                parameters_schema={
                    "type": "object",
                    "properties": {
                        "limit": {"type": "integer", "minimum": 1, "maximum": 100},
                    },
                },
                classification="read_only",
                source="simulated_adapter",
            ),
            GovernedToolEntry(
                name="monitoring_get_status_summary",
                description=(
                    "Get store proactive monitoring pause/resume state, "
                    "active finding count, and latest run summary."
                ),
                parameters_schema={"type": "object", "properties": {}},
                classification="read_only",
                source="simulated_adapter",
            ),
        ]

    @staticmethod
    def _simulated_write_tools() -> list[GovernedToolEntry]:
        return [
            GovernedToolEntry(
                name="sim.aut_11.replenish_shelf",
                description="Assign backroom-to-shelf replenishment (AUT-11 [A]).",
                parameters_schema={
                    "type": "object",
                    "properties": {
                        "warehouse_id": {"type": "string", "description": "Warehouse UUID"},
                        "warehouse_code": {
                            "type": "string",
                            "description": "Warehouse code (e.g. WH-001)",
                        },
                        "sku_id": {"type": "string", "description": "SKU UUID"},
                        "sku_code": {"type": "string", "description": "SKU code (e.g. SKU-001)"},
                        "quantity": {"type": "integer", "minimum": 1},
                        "reason": {"type": "string"},
                    },
                },
                classification="write",
                source="simulated_adapter",
            ),
            GovernedToolEntry(
                name="sim.aut_12.create_requisition",
                description="Prepare purchase requisition (AUT-12 [H]).",
                parameters_schema={
                    "type": "object",
                    "properties": {
                        "sku_id": {"type": "string", "description": "SKU UUID"},
                        "sku_code": {"type": "string", "description": "SKU code (e.g. SKU-001)"},
                        "supplier_id": {"type": "string", "description": "Supplier UUID"},
                        "supplier_code": {
                            "type": "string",
                            "description": "Supplier code (e.g. SUP-001)",
                        },
                        "requested_quantity": {"type": "integer", "minimum": 1},
                        "reason": {"type": "string"},
                    },
                },
                classification="write",
                source="simulated_adapter",
            ),
            GovernedToolEntry(
                name="sim.aut_13.create_transfer_request",
                description="Prepare inter-warehouse transfer request (AUT-13 [H]).",
                parameters_schema={
                    "type": "object",
                    "properties": {
                        "from_warehouse_id": {"type": "string", "description": "Source WH UUID"},
                        "from_warehouse_code": {
                            "type": "string",
                            "description": "Source warehouse code (e.g. WH-002)",
                        },
                        "to_warehouse_id": {"type": "string", "description": "Dest WH UUID"},
                        "to_warehouse_code": {
                            "type": "string",
                            "description": "Destination warehouse code (e.g. WH-001)",
                        },
                        "sku_id": {"type": "string", "description": "SKU UUID"},
                        "sku_code": {"type": "string", "description": "SKU code (e.g. SKU-001)"},
                        "requested_quantity": {"type": "integer", "minimum": 1},
                        "reason": {"type": "string"},
                    },
                },
                classification="write",
                source="simulated_adapter",
            ),
            GovernedToolEntry(
                name="sim.aut_22.create_ticket",
                description="Create customer complaint service ticket (AUT-22 [A]).",
                parameters_schema={
                    "type": "object",
                    "properties": {
                        "title": {"type": "string", "description": "Concise ticket title"},
                        "priority": {
                            "type": "string",
                            "description": "low, medium, high, or critical",
                        },
                        "assigned_queue": {
                            "type": "string",
                            "description": "Queue name (default: customer_service)",
                        },
                        "sla_hours": {"type": "integer", "minimum": 1},
                    },
                },
                classification="write",
                source="simulated_adapter",
            ),
            GovernedToolEntry(
                name="sim.aut_30.escalate_task",
                description="Remind owner / escalate overdue task (AUT-30 [A]).",
                parameters_schema={
                    "type": "object",
                    "properties": {
                        "task_id": {"type": "string", "description": "OperationalTask UUID"},
                    },
                },
                classification="write",
                source="simulated_adapter",
            ),
        ]
