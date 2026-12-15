"""Backend execution, source-system verification, and reconciliation service (T026)."""

import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

import jsonschema
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.adapters.exceptions import (
    CopilotForbiddenError,
    CopilotValidationError,
    DomainInvariantError,
    DomainNotFoundError,
    DomainValidationError,
    MCPValidationError,
    MissingSecretError,
)
from app.adapters.mcp import get_mcp_transport
from app.adapters.mcp.base import MCPConnectionParams
from app.adapters.simulated.erp_adapter import SimulatedERPAdapter
from app.adapters.simulated.task_desk_adapter import SimulatedTaskServiceDeskAdapter
from app.adapters.simulated.wms_adapter import SimulatedWMSAdapter
from app.core.config import Settings, get_settings
from app.models.action_proposal import ActionProposal
from app.models.erp import PurchaseOrder, PurchaseRequisition
from app.models.mcp_server import MCPServer
from app.models.mcp_tool import MCPTool
from app.models.sku import SKU
from app.models.task_desk import OperationalTask, ServiceTicket
from app.models.wms import StockMovement, TransferRequest
from app.services import audit_service, simulated_clock_service
from app.services.copilot_guardrails import wrap_untrusted_data
from app.services.copilot_tool_catalog import CopilotToolCatalog, GovernedToolEntry
from app.services.mcp_credentials import CredentialVault
from app.services.mcp_url_validator import MCPUrlValidator


class CopilotToolExecutor:
    """Authoritative server-side validator and executor for confirmed actions."""

    def __init__(
        self,
        *,
        catalog: CopilotToolCatalog | None = None,
        settings: Settings | None = None,
    ) -> None:
        self._settings = settings or get_settings()
        self._catalog = catalog or CopilotToolCatalog(settings=self._settings)

    def revalidate_write_tool(
        self,
        db: Session,
        *,
        tool_identifier: str,
        arguments: dict[str, Any],
        organization_id: uuid.UUID,
        store_id: uuid.UUID | None,
        user_id: uuid.UUID,
        role: str,
    ) -> GovernedToolEntry:
        """Revalidate tool catalog membership, classification, scope, and arguments."""
        _, write_tools = self._catalog.build_catalog(
            db,
            organization_id=organization_id,
            store_id=store_id,
            user_id=user_id,
            role=role,
        )
        entry = write_tools.get(tool_identifier)
        if entry is None or entry.classification != "write":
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
                target_id=tool_identifier,
                details={"reason": "write_tool_not_authorized_or_unavailable"},
            )
            raise CopilotForbiddenError(
                f"Write tool '{tool_identifier}' is not authorized or unavailable."
            )
        try:
            jsonschema.validate(instance=arguments, schema=entry.parameters_schema)
        except jsonschema.ValidationError as exc:
            raise CopilotValidationError(
                f"Invalid arguments for '{tool_identifier}': {exc.message}"
            ) from exc
        return entry

    def execute_non_h_action(
        self,
        db: Session,
        *,
        proposal: ActionProposal,
        actor_user_id: uuid.UUID,
        actor_role: str,
    ) -> dict[str, Any]:
        """Execute an A-type simulated or governed MCP write action and verify outcome."""
        entry = self.revalidate_write_tool(
            db,
            tool_identifier=proposal.tool_identifier,
            arguments=proposal.validated_arguments_json,
            organization_id=proposal.organization_id,
            store_id=proposal.store_id,
            user_id=actor_user_id,
            role=actor_role,
        )
        if entry.source == "mcp_tool":
            return self._execute_mcp_write_tool(
                db,
                entry=entry,
                arguments=proposal.validated_arguments_json,
                organization_id=proposal.organization_id,
                store_id=proposal.store_id,
                actor_user_id=actor_user_id,
                actor_role=actor_role,
            )

        if proposal.store_id is None:
            raise CopilotValidationError("A store_id is required to execute store actions.")

        args = proposal.validated_arguments_json
        store_id = proposal.store_id
        idem = proposal.idempotency_key

        try:
            if proposal.tool_identifier == "sim.aut_11.replenish_shelf":
                wms = SimulatedWMSAdapter(db)
                wms.replenish_shelf(
                    store_id=store_id,
                    warehouse_id=uuid.UUID(str(args["warehouse_id"])),
                    sku_id=uuid.UUID(str(args["sku_id"])),
                    quantity=int(args["quantity"]),
                    reason=str(args.get("reason", proposal.impact_summary)),
                    reference_id=idem,
                    actor_user_id=actor_user_id,
                    actor_role=actor_role,
                )
                movement = db.scalar(
                    select(StockMovement).where(
                        StockMovement.store_id == store_id,
                        StockMovement.reference_id == idem,
                    )
                )
                if movement is None:
                    raise DomainInvariantError("Verification failed: StockMovement not persisted.")
                return {"verified": True, "movement_id": str(movement.id), "reference_id": idem}

            if proposal.tool_identifier == "sim.aut_22.create_ticket":
                desk = SimulatedTaskServiceDeskAdapter(db)
                now = simulated_clock_service.get_current_time(db, store_id)
                desk.create_ticket(
                    store_id=store_id,
                    ticket_ref=idem,
                    title=str(args["title"]),
                    priority=str(args.get("priority", "high")),
                    assigned_queue=str(args.get("assigned_queue", "customer_service")),
                    sla_due_at=now + timedelta(hours=int(args.get("sla_hours", 24))),
                    actor_user_id=actor_user_id,
                    actor_role=actor_role,
                )
                ticket = db.scalar(
                    select(ServiceTicket).where(
                        ServiceTicket.store_id == store_id,
                        ServiceTicket.ticket_ref == idem,
                    )
                )
                if ticket is None:
                    raise DomainInvariantError("Verification failed: ServiceTicket not persisted.")
                return {"verified": True, "ticket_id": str(ticket.id), "ticket_ref": idem}

            if proposal.tool_identifier == "sim.aut_30.escalate_task":
                desk = SimulatedTaskServiceDeskAdapter(db)
                task_id = uuid.UUID(str(args["task_id"]))
                desk.update_task(
                    store_id=store_id,
                    task_id=task_id,
                    escalate=True,
                    actor_user_id=actor_user_id,
                    actor_role=actor_role,
                )
                task = db.scalar(
                    select(OperationalTask).where(
                        OperationalTask.id == task_id,
                        OperationalTask.store_id == store_id,
                    )
                )
                if task is None or task.status != "escalated":
                    raise DomainInvariantError(
                        "Verification failed: Task escalation not persisted."
                    )
                return {"verified": True, "task_id": str(task.id), "status": task.status}

        except (DomainValidationError, DomainNotFoundError, DomainInvariantError) as exc:
            raise CopilotValidationError(exc.message) from exc

        raise CopilotValidationError(
            f"Execution of '{proposal.tool_identifier}' is not supported in this executor."
        )

    def prepare_h_action(
        self,
        db: Session,
        *,
        proposal: ActionProposal,
        actor_user_id: uuid.UUID,
        actor_role: str,
    ) -> tuple[str, uuid.UUID, str]:
        """Prepare domain record (PurchaseRequisition or TransferRequest) without committing H op.

        Returns (target_type, target_id, activity_code).
        """
        entry = self.revalidate_write_tool(
            db,
            tool_identifier=proposal.tool_identifier,
            arguments=proposal.validated_arguments_json,
            organization_id=proposal.organization_id,
            store_id=proposal.store_id,
            user_id=actor_user_id,
            role=actor_role,
        )
        if entry.source == "mcp_tool":
            assert entry.mcp_tool is not None
            return "mcp_tool", entry.mcp_tool.id, "MCP-H"

        if proposal.store_id is None:
            raise CopilotValidationError("A store_id is required to prepare H-type actions.")
        args = proposal.validated_arguments_json
        store_id = proposal.store_id
        idem = proposal.idempotency_key

        try:
            if proposal.tool_identifier == "sim.aut_12.create_requisition":
                erp = SimulatedERPAdapter(db)
                req = erp.create_requisition(
                    store_id=store_id,
                    requisition_ref=idem,
                    sku_id=uuid.UUID(str(args["sku_id"])),
                    supplier_id=uuid.UUID(str(args["supplier_id"])),
                    requested_quantity=int(args["requested_quantity"]),
                    reason=str(args.get("reason", proposal.impact_summary)),
                    actor_user_id=actor_user_id,
                    actor_role=actor_role,
                )
                return "purchase_requisition", uuid.UUID(str(req["id"])), "AUT-12"

            if proposal.tool_identifier == "sim.aut_13.create_transfer_request":
                wms = SimulatedWMSAdapter(db)
                tr = wms.create_transfer_request(
                    store_id=store_id,
                    transfer_ref=idem,
                    from_warehouse_id=uuid.UUID(str(args["from_warehouse_id"])),
                    to_warehouse_id=uuid.UUID(str(args["to_warehouse_id"])),
                    sku_id=uuid.UUID(str(args["sku_id"])),
                    requested_quantity=int(args["requested_quantity"]),
                    reason=str(args.get("reason", proposal.impact_summary)),
                    requested_by_user_id=actor_user_id,
                    actor_role=actor_role,
                )
                return "transfer_request", uuid.UUID(str(tr["id"])), "AUT-13"
        except (DomainValidationError, DomainNotFoundError, DomainInvariantError) as exc:
            raise CopilotValidationError(exc.message) from exc

        raise CopilotValidationError(
            f"Unsupported H-type action preparation for '{proposal.tool_identifier}'."
        )

    def execute_approved_h_action(
        self,
        db: Session,
        *,
        store_id: uuid.UUID,
        activity_code: str,
        target_type: str,
        target_id: uuid.UUID,
        idempotency_key: str,
        actor_user_id: uuid.UUID,
        actor_role: str,
        payload: dict[str, Any] | None = None,
        organization_id: uuid.UUID | None = None,
    ) -> dict[str, Any]:
        """Execute and verify a formally approved H-type action (AUT-12, AUT-13, or MCP-H)."""
        if activity_code == "MCP-H" and target_type == "mcp_tool":
            tool = db.get(MCPTool, target_id)
            if tool is None or (
                organization_id is not None and tool.organization_id != organization_id
            ):
                raise CopilotForbiddenError("Governed MCP tool not found in organization scope.")
            entry = self.revalidate_write_tool(
                db,
                tool_identifier=f"mcp.{tool.name}",
                arguments=payload or {},
                organization_id=tool.organization_id,
                store_id=store_id,
                user_id=actor_user_id,
                role=actor_role,
            )
            return self._execute_mcp_write_tool(
                db,
                entry=entry,
                arguments=payload or {},
                organization_id=tool.organization_id,
                store_id=store_id,
                actor_user_id=actor_user_id,
                actor_role=actor_role,
            )
        try:
            if activity_code == "AUT-12" and target_type == "purchase_requisition":
                req = db.scalar(
                    select(PurchaseRequisition).where(
                        PurchaseRequisition.id == target_id,
                        PurchaseRequisition.store_id == store_id,
                    )
                )
                if req is None:
                    raise CopilotValidationError("Linked PurchaseRequisition not found.")
                sku = db.scalar(select(SKU).where(SKU.id == req.sku_id, SKU.store_id == store_id))
                unit_cost = sku.unit_price if sku is not None else Decimal("1.00")

                erp = SimulatedERPAdapter(db)
                if req.status == "pending":
                    erp.update_requisition_status(
                        store_id=store_id,
                        requisition_id=req.id,
                        new_status="approved",
                        actor_user_id=actor_user_id,
                        actor_role=actor_role,
                    )
                po_number = f"PO-{idempotency_key[:24]}"
                existing_po = db.scalar(
                    select(PurchaseOrder).where(
                        PurchaseOrder.store_id == store_id,
                        PurchaseOrder.po_number == po_number,
                    )
                )
                if existing_po is None:
                    now = simulated_clock_service.get_current_time(db, store_id)
                    erp.create_purchase_order(
                        store_id=store_id,
                        po_number=po_number,
                        supplier_id=req.supplier_id,
                        sku_id=req.sku_id,
                        ordered_quantity=req.requested_quantity,
                        unit_cost=unit_cost,
                        expected_delivery_at=now + timedelta(days=3),
                        requisition_id=req.id,
                        actor_user_id=actor_user_id,
                        actor_role=actor_role,
                    )
                po = db.scalar(
                    select(PurchaseOrder).where(
                        PurchaseOrder.store_id == store_id,
                        PurchaseOrder.po_number == po_number,
                    )
                )
                if po is None:
                    raise DomainInvariantError("Verification failed: PurchaseOrder not persisted.")
                return {
                    "verified": True,
                    "requisition_id": str(req.id),
                    "po_id": str(po.id),
                    "po_number": po.po_number,
                }

            if activity_code == "AUT-13" and target_type == "transfer_request":
                tr = db.scalar(
                    select(TransferRequest).where(
                        TransferRequest.id == target_id,
                        TransferRequest.store_id == store_id,
                    )
                )
                if tr is None:
                    raise CopilotValidationError("Linked TransferRequest not found.")
                wms = SimulatedWMSAdapter(db)
                if tr.status == "pending":
                    wms.update_transfer_request_status(
                        store_id=store_id,
                        transfer_request_id=tr.id,
                        new_status="approved",
                        actor_user_id=actor_user_id,
                        actor_role=actor_role,
                    )
                existing_mov = db.scalar(
                    select(StockMovement).where(
                        StockMovement.store_id == store_id,
                        StockMovement.reference_id == idempotency_key,
                    )
                )
                if existing_mov is None:
                    wms.transfer_stock(
                        store_id=store_id,
                        from_warehouse_id=tr.from_warehouse_id,
                        to_warehouse_id=tr.to_warehouse_id,
                        sku_id=tr.sku_id,
                        quantity=tr.requested_quantity,
                        reason=tr.reason,
                        reference_id=idempotency_key,
                        actor_user_id=actor_user_id,
                        actor_role=actor_role,
                    )
                    wms.update_transfer_request_status(
                        store_id=store_id,
                        transfer_request_id=tr.id,
                        new_status="executed",
                        actor_user_id=actor_user_id,
                        actor_role=actor_role,
                    )
                mov = db.scalar(
                    select(StockMovement).where(
                        StockMovement.store_id == store_id,
                        StockMovement.reference_id == idempotency_key,
                    )
                )
                if mov is None:
                    raise DomainInvariantError("Verification failed: StockMovement not persisted.")
                return {
                    "verified": True,
                    "transfer_request_id": str(tr.id),
                    "movement_id": str(mov.id),
                    "reference_id": idempotency_key,
                }
        except (DomainValidationError, DomainNotFoundError, DomainInvariantError) as exc:
            raise CopilotValidationError(exc.message) from exc

        raise CopilotValidationError(f"Unsupported H-type execution '{activity_code}'.")

    def reconcile_proposal(
        self,
        db: Session,
        *,
        proposal: ActionProposal,
    ) -> tuple[str, str, dict[str, Any] | None, bool]:
        """Verify target-system state by idempotency_key without blindly re-executing writes.

        Returns (execution_status, verification_outcome, evidence, manual_resolution_required).
        """
        now = datetime.now(UTC).isoformat()
        idem = proposal.idempotency_key
        store_id = proposal.store_id

        if proposal.tool_source == "mcp_tool" or store_id is None:
            # Remote MCP write outcome cannot be verified deterministically without remote query
            return (
                "reconciliation_required",
                "indeterminate",
                {"checked_at": now, "reason": "remote_mcp_outcome_indeterminate"},
                True,
            )

        if proposal.tool_identifier == "sim.aut_22.create_ticket":
            ticket = db.scalar(
                select(ServiceTicket).where(
                    ServiceTicket.store_id == store_id,
                    ServiceTicket.ticket_ref == idem,
                )
            )
            if ticket is not None:
                return (
                    "completed",
                    "verified_committed",
                    {"source_record_id": str(ticket.id), "checked_at": now},
                    False,
                )
            return (
                "failed",
                "verified_not_committed",
                {"checked_at": now, "reason": "ticket_not_found"},
                False,
            )

        if proposal.tool_identifier in (
            "sim.aut_11.replenish_shelf",
            "sim.aut_13.create_transfer_request",
        ):
            mov = db.scalar(
                select(StockMovement).where(
                    StockMovement.store_id == store_id,
                    StockMovement.reference_id == idem,
                )
            )
            if mov is not None:
                return (
                    "completed",
                    "verified_committed",
                    {"source_record_id": str(mov.id), "checked_at": now},
                    False,
                )
            return (
                "failed",
                "verified_not_committed",
                {"checked_at": now, "reason": "movement_not_found"},
                False,
            )

        if proposal.tool_identifier == "sim.aut_12.create_requisition":
            po_number = f"PO-{idem[:24]}"
            po = db.scalar(
                select(PurchaseOrder).where(
                    PurchaseOrder.store_id == store_id,
                    PurchaseOrder.po_number == po_number,
                )
            )
            if po is not None:
                return (
                    "completed",
                    "verified_committed",
                    {"source_record_id": str(po.id), "checked_at": now},
                    False,
                )
            return (
                "failed",
                "verified_not_committed",
                {"checked_at": now, "reason": "purchase_order_not_found"},
                False,
            )

        return (
            "reconciliation_required",
            "indeterminate",
            {"checked_at": now, "reason": "unreconcilable_tool"},
            True,
        )

    def _execute_mcp_write_tool(
        self,
        db: Session,
        *,
        entry: GovernedToolEntry,
        arguments: dict[str, Any],
        organization_id: uuid.UUID,
        store_id: uuid.UUID | None,
        actor_user_id: uuid.UUID,
        actor_role: str,
    ) -> dict[str, Any]:
        """Execute a governed MCP write tool with 0 automatic retries on ambiguous failure."""
        tool = entry.mcp_tool
        if tool is None:
            raise CopilotForbiddenError("MCP tool metadata missing.")
        server = db.get(MCPServer, tool.server_id)
        if (
            server is None
            or server.deleted_at is not None
            or not server.is_active
            or server.health_status != "healthy"
            or not server.endpoint_url
            or tool.approval_status != "approved"
            or not tool.is_active
            or tool.validation_status != "valid"
        ):
            raise CopilotForbiddenError("MCP tool or server is not approved, active, and healthy.")

        try:
            url_check = MCPUrlValidator(self._settings).validate_and_resolve(server.endpoint_url)
            headers = CredentialVault(self._settings).resolve_headers(server.auth_config_json)
        except (MCPValidationError, MissingSecretError) as exc:
            raise CopilotValidationError(exc.message) from exc

        transport = get_mcp_transport(server.transport_type)
        params = MCPConnectionParams(
            endpoint_url=server.endpoint_url,
            headers=headers,
            connect_timeout_seconds=server.connect_timeout_seconds,
            timeout_seconds=server.timeout_seconds,
            max_retries=server.max_retries,
            pinned_ips=url_check.resolved_ips,
        )
        # Write calls MUST use allow_retries=False to prevent duplicate remote mutations
        res = transport.call_tool(
            params,
            tool_name=tool.name,
            arguments=arguments,
            allow_retries=False,
        )
        if res.is_error:
            raise CopilotValidationError(
                f"Remote MCP tool '{tool.name}' reported an error: {res.text_output[:300]}"
            )

        audit_service.record_event(
            db,
            event_type="copilot.tool_call",
            outcome="success",
            visibility_scope="store_policy_permitted",
            organization_id=organization_id,
            store_id=store_id,
            actor_user_id=actor_user_id,
            actor_role=actor_role,
            target_type="mcp_tool",
            target_id=str(tool.id),
            details={"tool_name": tool.name, "classification": "write"},
        )
        return {
            "verified": True,
            "tool_name": tool.name,
            "text": wrap_untrusted_data(res.text_output, source=f"mcp:{tool.name}"),
            "structured": res.structured_content,
        }
