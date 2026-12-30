"""Centralized Capability Execution Service integrating Registry, PolicyEngine, and Adapters."""

import hashlib
import json
import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any, Literal

import jsonschema
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app.adapters.mcp import get_mcp_transport
from app.adapters.mcp.base import MCPConnectionParams
from app.adapters.simulated.erp_adapter import SimulatedERPAdapter
from app.adapters.simulated.pos_adapter import SimulatedPOSAdapter
from app.adapters.simulated.task_desk_adapter import SimulatedTaskServiceDeskAdapter
from app.adapters.simulated.wms_adapter import SimulatedWMSAdapter
from app.core.config import Settings, get_settings
from app.core.deps import AuthenticatedContext
from app.models.capability import CapabilityDefinition
from app.models.h_approval_request import HApprovalRequest
from app.models.mcp_server import MCPServer
from app.models.mcp_tool import MCPTool
from app.models.session import UserSession
from app.models.sku import SKU
from app.models.user import User
from app.models.wms import InventoryBalance
from app.schemas.capability import CapabilityDefinitionRead, CapabilityVersionRead
from app.schemas.policy import (
    PolicyActorContext,
    PolicyChannel,
    PolicyDecision,
    PolicyScopeContext,
    ScopeMode,
)
from app.services import audit_service, simulated_clock_service
from app.services.analytics_service import AnalyticsService
from app.services.capability_registry_service import (
    CapabilityNotFoundError,
    CapabilityRegistryService,
    CapabilityValidationError,
    is_capability_executable,
)
from app.services.h_approval_service import HApprovalService
from app.services.mcp_credentials import CredentialVault
from app.services.mcp_url_validator import MCPUrlValidator
from app.services.policy_context_builder import PolicyContextBuilder
from app.services.policy_engine import PolicyEngine

MAX_CAPABILITY_OUTPUT_CHARS = 32_768
_KNOWN_CONSTRAINTS = frozenset(
    {
        "require_chat_confirmation",
        "require_db_read_back",
        "allow_retries",
        "require_verification",
        "max_quantity_cap",
        "policy_constrained",
    }
)


class CapabilityExecutionError(Exception):
    """Raised when capability execution fails validation, policy, or adapter dispatch."""


class CapabilityExecutionResult(BaseModel):
    """Structured result of CapabilityExecutionService.invoke()."""

    status: Literal[
        "completed",
        "denied",
        "awaiting_h_approval",
        "pending_confirmation",
        "failed",
    ]
    outcome: Literal["ALLOW", "DENY", "REQUIRE_APPROVAL", "ALLOW_WITH_CONSTRAINTS"]
    capability_key: str
    capability_definition_id: uuid.UUID
    capability_version_id: uuid.UUID
    policy_evaluation_id: uuid.UUID
    h_approval_request_id: uuid.UUID | None = None
    reason_code: str
    explanation: str
    constraints: dict[str, Any] = Field(default_factory=dict)
    output: dict[str, Any] | None = None


class CapabilityExecutionService:
    """Orchestrates registry resolution, PolicyEngine gating, approval binding, and dispatch."""

    def __init__(
        self,
        db: Session,
        *,
        settings: Settings | None = None,
        analytics_session_factory: sessionmaker[Session] | None = None,
    ) -> None:
        self.db = db
        self._settings = settings or get_settings()
        self._registry = CapabilityRegistryService(db)
        self._context_builder = PolicyContextBuilder(db)
        self._h_approval = HApprovalService(settings=self._settings)
        self._analytics = AnalyticsService(settings=self._settings)
        self._analytics_session_factory = analytics_session_factory
        self._url_validator = MCPUrlValidator(self._settings)
        self._vault = CredentialVault(self._settings)

    def resolve_definition(
        self,
        capability_key: str,
        *,
        organization_id: uuid.UUID,
        store_id: uuid.UUID | None,
    ) -> CapabilityDefinition:
        """Resolve capability definition preferring store > org > global built-in."""
        if store_id is not None:
            store_def = self._registry.repo.get_definition_by_scope_key(
                organization_id=organization_id,
                store_id=store_id,
                capability_key=capability_key,
            )
            if store_def is not None:
                return store_def

        org_def = self._registry.repo.get_definition_by_scope_key(
            organization_id=organization_id,
            store_id=None,
            capability_key=capability_key,
        )
        if org_def is not None:
            return org_def

        global_def = self._registry.repo.get_global_definition_by_key(capability_key)
        if global_def is not None:
            return global_def

        raise CapabilityNotFoundError(
            f"Capability '{capability_key}' not found in organization/global scope."
        )

    def invoke(
        self,
        *,
        capability_key: str,
        organization_id: uuid.UUID,
        store_id: uuid.UUID | None,
        scope_mode: ScopeMode = "store",
        actor_user_id: uuid.UUID | None,
        actor_role: str,
        channel: PolicyChannel = "api",
        arguments: dict[str, Any] | None = None,
        idempotency_key: str | None = None,
        confirmed_by_user: bool = False,
        evaluated_at_utc: datetime | None = None,
        approved_h_approval_id: uuid.UUID | None = None,
    ) -> CapabilityExecutionResult:
        """Resolve, validate, evaluate policy, enforce decision, execute, and verify output."""
        args = dict(arguments or {})
        definition = self.resolve_definition(
            capability_key, organization_id=organization_id, store_id=store_id
        )

        # 1. Assert capability is enabled, published, hash-valid, healthy, and role/scope-valid
        def_read, ver_read = self._registry.assert_executable(
            definition.id,
            store_id=store_id,
            actor_role=actor_role,
            actor_user_id=actor_user_id,
        )

        # 2. Validate input arguments against published input_schema_json
        try:
            jsonschema.validate(instance=args, schema=ver_read.input_schema_json)
        except jsonschema.ValidationError as exc:
            raise CapabilityValidationError(
                f"Input arguments failed schema validation for '{capability_key}': {exc.message}"
            ) from exc

        # 3. Build trusted PolicyEvaluationRequest and evaluate deterministically
        req = self._context_builder.build_request(
            actor=PolicyActorContext(user_id=actor_user_id, role=actor_role),
            scope=PolicyScopeContext(
                organization_id=organization_id,
                store_id=store_id,
                scope_mode=scope_mode,
            ),
            channel=channel,
            capability_definition_id=def_read.id,
            capability_version_id=ver_read.id,
            validated_arguments=args,
            evaluated_at_utc=evaluated_at_utc,
        )
        decision, eval_log = PolicyEngine.evaluate_and_log(self.db, req)

        # 4. Enforce all four PolicyDecision outcomes
        if decision.outcome == "DENY":
            return CapabilityExecutionResult(
                status="denied",
                outcome="DENY",
                capability_key=capability_key,
                capability_definition_id=def_read.id,
                capability_version_id=ver_read.id,
                policy_evaluation_id=eval_log.id,
                reason_code=decision.reason_code,
                explanation=decision.explanation,
                constraints=decision.constraints,
            )

        approved_record: HApprovalRequest | None = None
        if decision.outcome == "REQUIRE_APPROVAL":
            if approved_h_approval_id is not None:
                approved_record = self.db.get(HApprovalRequest, approved_h_approval_id)
                binding_ok = (
                    approved_record is not None
                    and approved_record.organization_id == organization_id
                    and approved_record.store_id == store_id
                    and approved_record.approval_status == "approved"
                    and approved_record.capability_definition_id == def_read.id
                    and (
                        approved_record.capability_version_id is None
                        or approved_record.capability_version_id == ver_read.id
                    )
                    and (
                        approved_record.canonical_arguments_hash is None
                        or approved_record.canonical_arguments_hash
                        == req.canonical_arguments_hash
                    )
                )
                if not binding_ok:
                    return CapabilityExecutionResult(
                        status="denied",
                        outcome="DENY",
                        capability_key=capability_key,
                        capability_definition_id=def_read.id,
                        capability_version_id=ver_read.id,
                        policy_evaluation_id=eval_log.id,
                        h_approval_request_id=approved_h_approval_id,
                        reason_code="H_APPROVAL_INVALIDATED",
                        explanation=(
                            "Bound H-approval request is invalid, unapproved, or drifted."
                        ),
                    )
            else:
                if store_id is None:
                    return CapabilityExecutionResult(
                        status="denied",
                        outcome="DENY",
                        capability_key=capability_key,
                        capability_definition_id=def_read.id,
                        capability_version_id=ver_read.id,
                        policy_evaluation_id=eval_log.id,
                        reason_code="SCOPE_OR_CONTEXT_VIOLATION",
                        explanation="H-approval requests require a store_id.",
                    )
                idem = idempotency_key or f"cap:{def_read.id}:{uuid.uuid4()}"
                approval = self._h_approval.create_approval_request(
                    self.db,
                    organization_id=organization_id,
                    store_id=store_id,
                    activity_code=capability_key[:32],
                    source_channel=channel,
                    target_type="capability_invocation",
                    target_id=def_read.id,
                    requested_by_user_id=actor_user_id,
                    payload=args,
                    idempotency_key=idem,
                    capability_definition_id=def_read.id,
                    capability_version_id=ver_read.id,
                    canonical_arguments_hash=req.canonical_arguments_hash,
                    policy_evaluation_id=eval_log.id,
                )
                return CapabilityExecutionResult(
                    status="awaiting_h_approval",
                    outcome="REQUIRE_APPROVAL",
                    capability_key=capability_key,
                    capability_definition_id=def_read.id,
                    capability_version_id=ver_read.id,
                    policy_evaluation_id=eval_log.id,
                    h_approval_request_id=approval.id,
                    reason_code=decision.reason_code,
                    explanation=decision.explanation,
                    constraints=decision.constraints,
                )

        if decision.outcome == "ALLOW_WITH_CONSTRAINTS":
            blocked = self._enforce_pre_execution_constraints(
                decision=decision,
                def_read=def_read,
                ver_read=ver_read,
                policy_evaluation_id=eval_log.id,
                args=args,
                confirmed_by_user=confirmed_by_user,
            )
            if blocked is not None:
                return blocked

        # 5. Dispatch by capability_source
        allow_retries = bool(decision.constraints.get("allow_retries", True))
        if ver_read.rw_classification == "write" or ver_read.idempotency_mode == "non_idempotent":
            allow_retries = False

        try:
            output = self._dispatch(
                def_read=def_read,
                ver_read=ver_read,
                organization_id=organization_id,
                store_id=store_id,
                scope_mode=scope_mode,
                actor_user_id=actor_user_id,
                actor_role=actor_role,
                args=args,
                idempotency_key=idempotency_key,
                allow_retries=allow_retries,
            )
        except Exception as exc:
            self._registry.record_execution_failure(
                def_read.id,
                error_code=type(exc).__name__[:64],
                organization_id=def_read.organization_id,
                store_id=def_read.store_id,
            )
            audit_service.record_event(
                self.db,
                event_type="capability.execution_failed",
                outcome="failure",
                visibility_scope="admin_only",
                organization_id=organization_id,
                store_id=store_id,
                actor_user_id=actor_user_id,
                actor_role=actor_role,
                target_type="capability_definition",
                target_id=str(def_read.id),
                details={
                    "capability_key": capability_key,
                    "policy_evaluation_id": str(eval_log.id),
                    "error": f"{type(exc).__name__}: {str(exc)[:200]}",
                },
            )
            raise

        # 6. Validate output against output_schema_json (if defined)
        if ver_read.output_schema_json:
            try:
                jsonschema.validate(instance=output, schema=ver_read.output_schema_json)
            except jsonschema.ValidationError as exc:
                self._registry.record_execution_failure(
                    def_read.id,
                    error_code="OUTPUT_SCHEMA_INVALID",
                    organization_id=def_read.organization_id,
                    store_id=def_read.store_id,
                )
                raise CapabilityValidationError(
                    f"Capability '{capability_key}' output failed schema validation: {exc.message}"
                ) from exc

        self._registry.record_execution_success(
            def_read.id,
            organization_id=def_read.organization_id,
            store_id=def_read.store_id,
        )
        if approved_record is not None:
            now_utc = datetime.now(UTC)
            approved_record.execution_status = "completed"
            approved_record.executed_at = now_utc
            approved_record.updated_at = now_utc
            approved_record.decision_evidence_json = {"output": output}
        audit_service.record_event(
            self.db,
            event_type="capability.executed",
            outcome="success",
            visibility_scope="store_policy_permitted",
            organization_id=organization_id,
            store_id=store_id,
            actor_user_id=actor_user_id,
            actor_role=actor_role,
            target_type="capability_definition",
            target_id=str(def_read.id),
            details={
                "capability_key": capability_key,
                "capability_version_id": str(ver_read.id),
                "policy_evaluation_id": str(eval_log.id),
                "outcome": decision.outcome,
            },
        )
        return CapabilityExecutionResult(
            status="completed",
            outcome=decision.outcome,
            capability_key=capability_key,
            capability_definition_id=def_read.id,
            capability_version_id=ver_read.id,
            policy_evaluation_id=eval_log.id,
            reason_code=decision.reason_code,
            explanation=decision.explanation,
            constraints=decision.constraints,
            output=output,
        )

    def _enforce_pre_execution_constraints(
        self,
        *,
        decision: PolicyDecision,
        def_read: CapabilityDefinitionRead,
        ver_read: CapabilityVersionRead,
        policy_evaluation_id: uuid.UUID,
        args: dict[str, Any],
        confirmed_by_user: bool,
    ) -> CapabilityExecutionResult | None:
        unknown = set(decision.constraints.keys()) - _KNOWN_CONSTRAINTS
        if unknown:
            return CapabilityExecutionResult(
                status="denied",
                outcome="DENY",
                capability_key=def_read.capability_key,
                capability_definition_id=def_read.id,
                capability_version_id=ver_read.id,
                policy_evaluation_id=policy_evaluation_id,
                reason_code="UNENFORCEABLE_CONSTRAINT",
                explanation=f"Unsupported policy constraints: {sorted(unknown)}",
                constraints=decision.constraints,
            )

        if decision.constraints.get("require_chat_confirmation") and not confirmed_by_user:
            return CapabilityExecutionResult(
                status="pending_confirmation",
                outcome="ALLOW_WITH_CONSTRAINTS",
                capability_key=def_read.capability_key,
                capability_definition_id=def_read.id,
                capability_version_id=ver_read.id,
                policy_evaluation_id=policy_evaluation_id,
                reason_code="CONFIRMATION_REQUIRED",
                explanation="Explicit user confirmation required before execution.",
                constraints=decision.constraints,
            )

        max_qty_cap = decision.constraints.get("max_quantity_cap")
        if max_qty_cap is not None and "quantity" in args:
            try:
                if int(args["quantity"]) > int(max_qty_cap):
                    return CapabilityExecutionResult(
                        status="denied",
                        outcome="DENY",
                        capability_key=def_read.capability_key,
                        capability_definition_id=def_read.id,
                        capability_version_id=ver_read.id,
                        policy_evaluation_id=policy_evaluation_id,
                        reason_code="CONSTRAINT_VIOLATION",
                        explanation=(
                            f"Quantity {args['quantity']} exceeds max_quantity_cap {max_qty_cap}."
                        ),
                        constraints=decision.constraints,
                    )
            except (TypeError, ValueError):
                return CapabilityExecutionResult(
                    status="denied",
                    outcome="DENY",
                    capability_key=def_read.capability_key,
                    capability_definition_id=def_read.id,
                    capability_version_id=ver_read.id,
                    policy_evaluation_id=policy_evaluation_id,
                    reason_code="CONSTRAINT_VIOLATION",
                    explanation="Invalid quantity for max_quantity_cap constraint.",
                    constraints=decision.constraints,
                )
        return None

    def _dispatch(
        self,
        *,
        def_read: CapabilityDefinitionRead,
        ver_read: CapabilityVersionRead,
        organization_id: uuid.UUID,
        store_id: uuid.UUID | None,
        scope_mode: ScopeMode,
        actor_user_id: uuid.UUID | None,
        actor_role: str,
        args: dict[str, Any],
        idempotency_key: str | None,
        allow_retries: bool,
    ) -> dict[str, Any]:
        src = def_read.capability_source
        if src == "internal":
            return self._execute_internal(
                capability_key=def_read.capability_key,
                store_id=store_id,
                args=args,
                idempotency_key=idempotency_key,
            )
        if src == "mcp":
            return self._execute_mcp(
                def_read=def_read,
                args=args,
                allow_retries=allow_retries,
            )
        if src == "analytics":
            return self._execute_analytics(
                organization_id=organization_id,
                store_id=store_id,
                scope_mode=scope_mode,
                actor_user_id=actor_user_id,
                actor_role=actor_role,
                args=args,
            )
        if src == "platform":
            raise CapabilityExecutionError(
                f"Platform capability '{def_read.capability_key}' requires dedicated "
                "platform governance flow."
            )
        raise CapabilityExecutionError(f"Unsupported capability source '{src}'.")

    def _execute_internal(
        self,
        *,
        capability_key: str,
        store_id: uuid.UUID | None,
        args: dict[str, Any],
        idempotency_key: str | None,
    ) -> dict[str, Any]:
        if store_id is None:
            raise CapabilityValidationError("Internal store capability requires store_id.")
        if not is_capability_executable("internal", capability_key):
            raise CapabilityExecutionError(
                f"Internal capability '{capability_key}' has no registered execution handler."
            )

        if capability_key == "internal.wms.list_inventory":
            wms = SimulatedWMSAdapter(self.db)
            items = wms.list_inventory(
                store_id=store_id,
                sku_id=uuid.UUID(str(args["sku_id"])) if args.get("sku_id") else None,
            )
            return {"items": items}

        if capability_key == "internal.wms.replenish_shelf":
            wms = SimulatedWMSAdapter(self.db)
            sku_uuid = uuid.UUID(str(args["sku_id"]))
            qty = int(args["quantity"])
            wh_id: uuid.UUID | None = (
                uuid.UUID(str(args["warehouse_id"])) if args.get("warehouse_id") else None
            )
            if wh_id is None:
                bal = self.db.execute(
                    select(InventoryBalance)
                    .where(
                        InventoryBalance.store_id == store_id,
                        InventoryBalance.sku_id == sku_uuid,
                        InventoryBalance.backroom_quantity >= qty,
                    )
                    .limit(1)
                ).scalar_one_or_none()
                if bal is None:
                    raise CapabilityValidationError(
                        "No warehouse with sufficient backroom_quantity found for SKU."
                    )
                wh_id = bal.warehouse_id
            result = wms.replenish_shelf(
                store_id=store_id,
                warehouse_id=wh_id,
                sku_id=sku_uuid,
                quantity=qty,
                reason="capability_execution",
                reference_id=idempotency_key or f"cap-wms-{uuid.uuid4()}",
            )
            return {
                "movement_id": str(result.get("movement_id", "")),
                "quantity_moved": qty,
            }

        if capability_key == "internal.task_desk.create_ticket":
            desk = SimulatedTaskServiceDeskAdapter(self.db)
            now = simulated_clock_service.get_current_time(self.db, store_id)
            raw_ref = idempotency_key or f"TKT-{uuid.uuid4().hex[:8]}"
            ticket_ref = (
                raw_ref
                if len(raw_ref) <= 64
                else hashlib.sha256(raw_ref.encode("utf-8")).hexdigest()[:64]
            )
            ticket = desk.create_ticket(
                store_id=store_id,
                ticket_ref=ticket_ref,
                title=str(args["title"]),
                priority=str(args.get("priority", "medium")),
                assigned_queue=str(args.get("assigned_queue", "store_operations")),
                sla_due_at=now + timedelta(hours=24),
            )
            return {"ticket_id": str(ticket.get("id", ""))}

        if capability_key == "internal.pos.get_daily_summary":
            pos = SimulatedPOSAdapter(self.db)
            now = simulated_clock_service.get_current_time(self.db, store_id)
            biz_date = now.date()
            summary_rows = pos.get_daily_summary(
                store_id=store_id, start_date=biz_date, end_date=biz_date
            )
            first = summary_rows[0] if summary_rows else {}
            return {
                "total_sales": float(first.get("net_sales", 0.0)),
                "target_sales": float(first.get("target_sales", 0.0)),
                "shortfall_pct": float(first.get("shortfall_pct", 0.0)),
            }

        if capability_key == "internal.erp.create_purchase_order":
            erp = SimulatedERPAdapter(self.db)
            sku_uuid = uuid.UUID(str(args["sku_id"]))
            sup_uuid = uuid.UUID(str(args["supplier_id"]))
            qty = int(args["quantity"])
            sku_row = self.db.get(SKU, sku_uuid)
            unit_cost = sku_row.unit_price if sku_row is not None else Decimal("1.00")
            now = simulated_clock_service.get_current_time(self.db, store_id)
            raw_po = idempotency_key or f"PO-{uuid.uuid4().hex[:12]}"
            po_num = (
                raw_po
                if len(raw_po) <= 64
                else hashlib.sha256(raw_po.encode("utf-8")).hexdigest()[:64]
            )
            po = erp.create_purchase_order(
                store_id=store_id,
                po_number=po_num,
                supplier_id=sup_uuid,
                sku_id=sku_uuid,
                ordered_quantity=qty,
                unit_cost=unit_cost,
                expected_delivery_at=now + timedelta(days=2),
            )
            return {
                "po_id": str(po.get("id", "")),
                "po_number": str(po.get("po_number", "")),
            }

        raise CapabilityExecutionError(
            f"Internal capability '{capability_key}' has no registered execution handler."
        )

    def _execute_mcp(
        self,
        *,
        def_read: CapabilityDefinitionRead,
        args: dict[str, Any],
        allow_retries: bool,
    ) -> dict[str, Any]:
        if def_read.mcp_tool_id is None:
            raise CapabilityValidationError("MCP capability missing mcp_tool_id.")
        tool = self.db.get(MCPTool, def_read.mcp_tool_id)
        if tool is None:
            raise CapabilityValidationError("Backing MCPTool not found.")
        server = self.db.execute(
            select(MCPServer).where(MCPServer.id == tool.server_id, MCPServer.deleted_at.is_(None))
        ).scalar_one_or_none()
        if server is None or not server.is_active:
            raise CapabilityValidationError("Backing MCPServer is missing or inactive.")
        if server.tenant_context_mode == "unconfigured":
            raise CapabilityValidationError("MCPServer tenant_context_mode is unconfigured.")
        if not server.endpoint_url:
            raise CapabilityValidationError("MCPServer endpoint_url is missing.")

        validated_ep = self._url_validator.validate_and_resolve(server.endpoint_url)
        headers = self._vault.resolve_headers(server.auth_config_json)
        params = MCPConnectionParams(
            endpoint_url=validated_ep.url,
            pinned_ips=validated_ep.resolved_ips,
            headers=headers,
            connect_timeout_seconds=server.connect_timeout_seconds,
            timeout_seconds=server.timeout_seconds,
            max_retries=server.max_retries if allow_retries else 0,
        )
        transport = get_mcp_transport(server.transport_type)
        raw_result = transport.call_tool(
            params,
            tool_name=tool.name,
            arguments=args,
            allow_retries=allow_retries,
        )
        serialized = json.dumps(raw_result, default=str)
        if len(serialized) > MAX_CAPABILITY_OUTPUT_CHARS:
            return {"truncated_output": serialized[:MAX_CAPABILITY_OUTPUT_CHARS]}
        return raw_result if isinstance(raw_result, dict) else {"result": raw_result}

    def _execute_analytics(
        self,
        *,
        organization_id: uuid.UUID,
        store_id: uuid.UUID | None,
        scope_mode: ScopeMode,
        actor_user_id: uuid.UUID | None,
        actor_role: str,
        args: dict[str, Any],
    ) -> dict[str, Any]:
        view_name = args.get("view_name")
        if not isinstance(view_name, str) or not view_name:
            raise CapabilityValidationError(
                "Analytics execution requires a curated 'view_name' (arbitrary SQL is forbidden)."
            )
        user = self.db.get(User, actor_user_id) if actor_user_id is not None else None
        if user is None:
            user = User(
                id=actor_user_id or uuid.uuid4(),
                organization_id=organization_id,
                store_id=store_id,
                email="analytics-ctx@internal",
                password_hash="",
                full_name="Analytics Actor",
                role=actor_role,
                is_active=True,
            )
        session = UserSession(
            id=uuid.uuid4(),
            user_id=user.id,
        )
        ctx = AuthenticatedContext(user=user, session=session)
        rows = self._analytics.query_curated_view(
            self.db,
            ctx=ctx,
            view_name=view_name,
            requested_store_id=store_id,
            org_wide=(scope_mode == "org_wide"),
            limit=int(args.get("limit", 100)),
            analytics_session_factory=self._analytics_session_factory,
        )
        return {"rows": rows}
