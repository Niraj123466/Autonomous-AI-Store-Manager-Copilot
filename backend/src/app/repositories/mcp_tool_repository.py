"""Repository for MCPTool persistence, governance queries, and healthy active catalog."""

import uuid

from sqlalchemy import Select, or_, select, update
from sqlalchemy.orm import Session

from app.models.mcp_server import MCPServer
from app.models.mcp_tool import MCPTool


class MCPToolRepository:
    """Data-access layer for mcp_tools."""

    def get_by_id(
        self,
        db: Session,
        tool_id: uuid.UUID,
        *,
        organization_id: uuid.UUID,
    ) -> MCPTool | None:
        stmt = (
            select(MCPTool)
            .join(MCPServer, MCPTool.server_id == MCPServer.id)
            .where(
                MCPTool.id == tool_id,
                MCPTool.organization_id == organization_id,
                MCPServer.deleted_at.is_(None),
            )
        )
        return db.scalar(stmt)

    def get_by_server_id(self, db: Session, server_id: uuid.UUID) -> list[MCPTool]:
        stmt = select(MCPTool).where(MCPTool.server_id == server_id).order_by(MCPTool.name.asc())
        return list(db.scalars(stmt).all())

    def add(self, db: Session, tool: MCPTool) -> MCPTool:
        db.add(tool)
        db.flush()
        return tool

    def deactivate_all_for_server(self, db: Session, server_id: uuid.UUID) -> int:
        stmt = (
            update(MCPTool)
            .where(MCPTool.server_id == server_id, MCPTool.is_active.is_(True))
            .values(is_active=False)
        )
        result = db.execute(stmt)
        db.flush()
        rowcount: int = getattr(result, "rowcount", 0) or 0
        return rowcount

    def list_tools(
        self,
        db: Session,
        *,
        organization_id: uuid.UUID,
        server_id: uuid.UUID | None = None,
        store_id: uuid.UUID | None = None,
        include_org_wide_for_store: bool = False,
        approval_status: str | None = None,
        is_active: bool | None = None,
        effective_classification: str | None = None,
        healthy_only: bool = False,
        limit: int = 100,
        offset: int = 0,
    ) -> list[MCPTool]:
        stmt: Select[tuple[MCPTool]] = (
            select(MCPTool)
            .join(MCPServer, MCPTool.server_id == MCPServer.id)
            .where(
                MCPTool.organization_id == organization_id,
                MCPServer.deleted_at.is_(None),
            )
            .order_by(MCPTool.name.asc())
        )
        if server_id is not None:
            stmt = stmt.where(MCPTool.server_id == server_id)
        if store_id is not None:
            if include_org_wide_for_store:
                stmt = stmt.where(or_(MCPTool.store_id == store_id, MCPTool.store_id.is_(None)))
            else:
                stmt = stmt.where(MCPTool.store_id == store_id)
        if approval_status is not None:
            stmt = stmt.where(MCPTool.approval_status == approval_status)
        if is_active is not None:
            stmt = stmt.where(MCPTool.is_active.is_(is_active))
        if effective_classification is not None:
            stmt = stmt.where(MCPTool.effective_classification == effective_classification)
        if healthy_only:
            stmt = stmt.where(
                MCPTool.approval_status == "approved",
                MCPTool.is_active.is_(True),
                MCPTool.validation_status == "valid",
                MCPServer.is_active.is_(True),
                MCPServer.health_status == "healthy",
            )
        return list(db.scalars(stmt.limit(limit).offset(offset)).all())
