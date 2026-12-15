"""Service layer for MCP tool governance, classification overrides, activation, and catalog."""

import uuid
from datetime import UTC, datetime

from sqlalchemy.orm import Session

from app.adapters.exceptions import (
    MCPConflictError,
    MCPForbiddenError,
    MCPNotFoundError,
    MCPValidationError,
)
from app.models.mcp_server import MCPServer
from app.models.mcp_tool import MCPTool
from app.repositories.mcp_server_repository import MCPServerRepository
from app.repositories.mcp_tool_repository import MCPToolRepository
from app.schemas.mcp import (
    MCPToolApproveRequest,
    MCPToolClassificationUpdate,
    MCPToolRejectRequest,
)
from app.services import audit_service


class MCPToolService:
    """Orchestrates Administrator tool approval, classification, activation, and scoped catalog."""

    def __init__(
        self,
        *,
        tool_repo: MCPToolRepository | None = None,
        server_repo: MCPServerRepository | None = None,
    ) -> None:
        self._tool_repo = tool_repo or MCPToolRepository()
        self._server_repo = server_repo or MCPServerRepository()

    def _get_tool_or_404(
        self, db: Session, tool_id: uuid.UUID, *, organization_id: uuid.UUID
    ) -> MCPTool:
        tool = self._tool_repo.get_by_id(db, tool_id, organization_id=organization_id)
        if tool is None:
            raise MCPNotFoundError("MCP tool not found.")
        return tool

    def list_tools(
        self,
        db: Session,
        *,
        organization_id: uuid.UUID,
        caller_role: str,
        caller_user_id: uuid.UUID,
        caller_store_id: uuid.UUID | None,
        server_id: uuid.UUID | None = None,
        filter_store_id: uuid.UUID | None = None,
        approval_status: str | None = None,
        is_active: bool | None = None,
        effective_classification: str | None = None,
        healthy_only: bool = False,
        limit: int = 100,
        offset: int = 0,
    ) -> list[MCPTool]:
        if caller_role != "Administrator":
            if filter_store_id is not None and filter_store_id != caller_store_id:
                audit_service.record_event(
                    db,
                    event_type="authz.denied",
                    outcome="denied",
                    visibility_scope="admin_only",
                    organization_id=organization_id,
                    store_id=caller_store_id,
                    actor_user_id=caller_user_id,
                    actor_role=caller_role,
                    target_type="mcp_tool",
                    details={"reason": "cross_store_mcp_tool_query"},
                )
                raise MCPForbiddenError("Cross-store MCP tool access is forbidden.")
            return self._tool_repo.list_tools(
                db,
                organization_id=organization_id,
                server_id=server_id,
                store_id=caller_store_id,
                include_org_wide_for_store=True,
                approval_status="approved",
                is_active=True,
                effective_classification=effective_classification,
                healthy_only=True,
                limit=limit,
                offset=offset,
            )

        return self._tool_repo.list_tools(
            db,
            organization_id=organization_id,
            server_id=server_id,
            store_id=filter_store_id,
            include_org_wide_for_store=False,
            approval_status=approval_status,
            is_active=is_active,
            effective_classification=effective_classification,
            healthy_only=healthy_only,
            limit=limit,
            offset=offset,
        )

    def get_tool(
        self,
        db: Session,
        *,
        tool_id: uuid.UUID,
        organization_id: uuid.UUID,
        caller_role: str,
        caller_user_id: uuid.UUID,
        caller_store_id: uuid.UUID | None,
    ) -> MCPTool:
        tool = self._get_tool_or_404(db, tool_id, organization_id=organization_id)
        if caller_role != "Administrator":
            if tool.store_id is not None and tool.store_id != caller_store_id:
                audit_service.record_event(
                    db,
                    event_type="authz.denied",
                    outcome="denied",
                    visibility_scope="admin_only",
                    organization_id=organization_id,
                    store_id=caller_store_id,
                    actor_user_id=caller_user_id,
                    actor_role=caller_role,
                    target_type="mcp_tool",
                    target_id=str(tool.id),
                    details={"reason": "cross_store_mcp_tool_read"},
                )
                raise MCPForbiddenError("Cross-store MCP tool access is forbidden.")
            server = db.get(MCPServer, tool.server_id)
            is_healthy_active = (
                tool.approval_status == "approved"
                and tool.is_active
                and tool.validation_status == "valid"
                and server is not None
                and server.deleted_at is None
                and server.is_active
                and server.health_status == "healthy"
            )
            if not is_healthy_active:
                raise MCPNotFoundError("MCP tool not found.")
        return tool

    def approve_tool(
        self,
        db: Session,
        *,
        tool_id: uuid.UUID,
        organization_id: uuid.UUID,
        actor_user_id: uuid.UUID,
        actor_role: str,
        payload: MCPToolApproveRequest,
    ) -> MCPTool:
        tool = self._get_tool_or_404(db, tool_id, organization_id=organization_id)
        if tool.validation_status != "valid":
            raise MCPConflictError(
                f"Cannot approve tool with validation_status '{tool.validation_status}'."
            )

        target_cls = payload.effective_classification or tool.effective_classification
        has_reason = bool(payload.classification_reason and payload.classification_reason.strip())
        if target_cls == "read_only" and not has_reason:
            raise MCPValidationError(
                "Explicit classification_reason is required to confirm 'read_only' classification."
            )
        if (
            payload.effective_classification is not None
            and payload.effective_classification != tool.discovered_classification
            and not has_reason
        ):
            raise MCPValidationError(
                "classification_reason is required when overriding discovered_classification."
            )

        now = datetime.now(UTC)
        tool.effective_classification = target_cls
        if payload.classification_reason:
            tool.classification_override_reason = payload.classification_reason.strip()
        tool.action_policy_json = payload.action_policy.model_dump()
        tool.approval_status = "approved"
        tool.approved_by_user_id = actor_user_id
        tool.approved_at = now
        # Approval and activation are strictly separate operations
        tool.is_active = False
        db.flush()

        audit_service.record_event(
            db,
            event_type="mcp.tool.approved",
            outcome="success",
            visibility_scope="admin_only",
            organization_id=tool.organization_id,
            store_id=tool.store_id,
            actor_user_id=actor_user_id,
            actor_role=actor_role,
            target_type="mcp_tool",
            target_id=str(tool.id),
            details={
                "name": tool.name,
                "effective_classification": tool.effective_classification,
                "allowed_roles": payload.action_policy.allowed_roles,
            },
        )
        return tool

    def reject_tool(
        self,
        db: Session,
        *,
        tool_id: uuid.UUID,
        organization_id: uuid.UUID,
        actor_user_id: uuid.UUID,
        actor_role: str,
        payload: MCPToolRejectRequest,
    ) -> MCPTool:
        tool = self._get_tool_or_404(db, tool_id, organization_id=organization_id)
        tool.approval_status = "rejected"
        tool.is_active = False
        tool.approved_by_user_id = actor_user_id
        tool.approved_at = datetime.now(UTC)
        tool.classification_override_reason = payload.reason.strip()
        db.flush()

        audit_service.record_event(
            db,
            event_type="mcp.tool.rejected",
            outcome="success",
            visibility_scope="admin_only",
            organization_id=tool.organization_id,
            store_id=tool.store_id,
            actor_user_id=actor_user_id,
            actor_role=actor_role,
            target_type="mcp_tool",
            target_id=str(tool.id),
            details={"name": tool.name, "reason": payload.reason.strip()},
        )
        return tool

    def update_classification(
        self,
        db: Session,
        *,
        tool_id: uuid.UUID,
        organization_id: uuid.UUID,
        actor_user_id: uuid.UUID,
        actor_role: str,
        payload: MCPToolClassificationUpdate,
    ) -> MCPTool:
        tool = self._get_tool_or_404(db, tool_id, organization_id=organization_id)
        changed = tool.effective_classification != payload.effective_classification
        tool.effective_classification = payload.effective_classification
        tool.classification_override_reason = payload.reason.strip()

        reverted = False
        if changed and tool.approval_status == "approved":
            tool.approval_status = "pending_approval"
            tool.is_active = False
            tool.approved_by_user_id = None
            tool.approved_at = None
            reverted = True

        db.flush()
        audit_service.record_event(
            db,
            event_type="mcp.tool.classification_updated",
            outcome="success",
            visibility_scope="admin_only",
            organization_id=tool.organization_id,
            store_id=tool.store_id,
            actor_user_id=actor_user_id,
            actor_role=actor_role,
            target_type="mcp_tool",
            target_id=str(tool.id),
            details={
                "effective_classification": tool.effective_classification,
                "reverted_to_pending_approval": reverted,
            },
        )
        return tool

    def activate_tool(
        self,
        db: Session,
        *,
        tool_id: uuid.UUID,
        organization_id: uuid.UUID,
        actor_user_id: uuid.UUID,
        actor_role: str,
    ) -> MCPTool:
        tool = self._get_tool_or_404(db, tool_id, organization_id=organization_id)
        if tool.approval_status != "approved":
            raise MCPConflictError(
                "Tool must be approved by an Administrator before activation.",
                code="MCP_TOOL_NOT_APPROVED",
            )
        if tool.validation_status != "valid":
            raise MCPConflictError(
                f"Cannot activate tool with validation_status '{tool.validation_status}'.",
                code="MCP_TOOL_INVALID",
            )
        tool.is_active = True
        db.flush()

        audit_service.record_event(
            db,
            event_type="mcp.tool.activated",
            outcome="success",
            visibility_scope="admin_only",
            organization_id=tool.organization_id,
            store_id=tool.store_id,
            actor_user_id=actor_user_id,
            actor_role=actor_role,
            target_type="mcp_tool",
            target_id=str(tool.id),
            details={"name": tool.name},
        )
        return tool

    def deactivate_tool(
        self,
        db: Session,
        *,
        tool_id: uuid.UUID,
        organization_id: uuid.UUID,
        actor_user_id: uuid.UUID,
        actor_role: str,
    ) -> MCPTool:
        tool = self._get_tool_or_404(db, tool_id, organization_id=organization_id)
        tool.is_active = False
        db.flush()

        audit_service.record_event(
            db,
            event_type="mcp.tool.deactivated",
            outcome="success",
            visibility_scope="admin_only",
            organization_id=tool.organization_id,
            store_id=tool.store_id,
            actor_user_id=actor_user_id,
            actor_role=actor_role,
            target_type="mcp_tool",
            target_id=str(tool.id),
            details={"name": tool.name},
        )
        return tool
