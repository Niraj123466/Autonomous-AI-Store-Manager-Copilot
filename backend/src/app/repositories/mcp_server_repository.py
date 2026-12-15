"""Repository for MCPServer persistence and tenant-scoped queries."""

import uuid
from datetime import UTC, datetime

from sqlalchemy import Select, select
from sqlalchemy.orm import Session

from app.models.mcp_server import MCPServer


class MCPServerRepository:
    """Data-access layer for mcp_servers."""

    def create(self, db: Session, server: MCPServer) -> MCPServer:
        db.add(server)
        db.flush()
        return server

    def get_active_by_id(
        self,
        db: Session,
        server_id: uuid.UUID,
        *,
        organization_id: uuid.UUID,
    ) -> MCPServer | None:
        stmt = select(MCPServer).where(
            MCPServer.id == server_id,
            MCPServer.organization_id == organization_id,
            MCPServer.deleted_at.is_(None),
        )
        return db.scalar(stmt)

    def get_by_name_in_scope(
        self,
        db: Session,
        *,
        organization_id: uuid.UUID,
        store_id: uuid.UUID | None,
        name: str,
    ) -> MCPServer | None:
        stmt = select(MCPServer).where(
            MCPServer.organization_id == organization_id,
            MCPServer.name == name,
            MCPServer.deleted_at.is_(None),
        )
        if store_id is None:
            stmt = stmt.where(MCPServer.store_id.is_(None))
        else:
            stmt = stmt.where(MCPServer.store_id == store_id)
        return db.scalar(stmt)

    def get_by_config_key_in_scope(
        self,
        db: Session,
        *,
        organization_id: uuid.UUID,
        store_id: uuid.UUID | None,
        config_key: str,
    ) -> MCPServer | None:
        stmt = select(MCPServer).where(
            MCPServer.organization_id == organization_id,
            MCPServer.config_key == config_key,
            MCPServer.deleted_at.is_(None),
        )
        if store_id is None:
            stmt = stmt.where(MCPServer.store_id.is_(None))
        else:
            stmt = stmt.where(MCPServer.store_id == store_id)
        return db.scalar(stmt)

    def list_servers(
        self,
        db: Session,
        *,
        organization_id: uuid.UUID,
        store_id: uuid.UUID | None = None,
        health_status: str | None = None,
        is_active: bool | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> list[MCPServer]:
        stmt: Select[tuple[MCPServer]] = (
            select(MCPServer)
            .where(
                MCPServer.organization_id == organization_id,
                MCPServer.deleted_at.is_(None),
            )
            .order_by(MCPServer.created_at.desc())
        )
        if store_id is not None:
            stmt = stmt.where(MCPServer.store_id == store_id)
        if health_status is not None:
            stmt = stmt.where(MCPServer.health_status == health_status)
        if is_active is not None:
            stmt = stmt.where(MCPServer.is_active.is_(is_active))
        return list(db.scalars(stmt.limit(limit).offset(offset)).all())

    def list_all_non_deleted(self, db: Session) -> list[MCPServer]:
        stmt = select(MCPServer).where(MCPServer.deleted_at.is_(None))
        return list(db.scalars(stmt).all())

    def soft_delete(self, db: Session, server: MCPServer) -> MCPServer:
        server.deleted_at = datetime.now(UTC)
        server.is_active = False
        db.flush()
        return server

