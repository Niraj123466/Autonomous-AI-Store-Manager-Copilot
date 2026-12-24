"""FastAPI router for Dynamic MCP Tool Registry (/api/v1/mcp)."""

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.orm import Session

from app.adapters.exceptions import MCPConnectionError, MissingSecretError
from app.core.deps import AuthenticatedContext, get_current_context, get_db, require_admin
from app.schemas.mcp import (
    MCPConfigSyncResponse,
    MCPDiscoveryResponse,
    MCPServerCreate,
    MCPServerDeleteResponse,
    MCPServerRead,
    MCPServerUpdate,
    MCPServerValidationResponse,
    MCPToolApproveRequest,
    MCPToolClassificationUpdate,
    MCPToolRead,
    MCPToolRejectRequest,
)
from app.services.mcp_config_sync_service import MCPConfigSyncService
from app.services.mcp_server_service import MCPServerService
from app.services.mcp_tool_service import MCPToolService

router = APIRouter(prefix="/mcp", tags=["mcp-registry"])


def get_mcp_server_service() -> MCPServerService:
    return MCPServerService()


def get_mcp_tool_service() -> MCPToolService:
    return MCPToolService()


def get_mcp_config_sync_service() -> MCPConfigSyncService:
    return MCPConfigSyncService()


@router.post(
    "/servers",
    response_model=MCPServerRead,
    status_code=status.HTTP_201_CREATED,
)
def register_mcp_server(
    payload: MCPServerCreate,
    ctx: Annotated[AuthenticatedContext, Depends(require_admin)],
    db: Annotated[Session, Depends(get_db)],
    service: Annotated[MCPServerService, Depends(get_mcp_server_service)],
) -> MCPServerRead:
    server = service.register_server(
        db,
        organization_id=ctx.organization_id,
        actor_user_id=ctx.user_id,
        actor_role=ctx.role,
        payload=payload,
    )
    db.flush()
    db.refresh(server)
    result = service.to_read_schema(server)
    db.commit()
    return result


@router.get("/servers", response_model=list[MCPServerRead])
def list_mcp_servers(
    ctx: Annotated[AuthenticatedContext, Depends(require_admin)],
    db: Annotated[Session, Depends(get_db)],
    service: Annotated[MCPServerService, Depends(get_mcp_server_service)],
    store_id: uuid.UUID | None = None,
    health_status: str | None = None,
    is_active: bool | None = None,
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
) -> list[MCPServerRead]:
    servers = service.list_servers(
        db,
        organization_id=ctx.organization_id,
        store_id=store_id,
        health_status=health_status,
        is_active=is_active,
        limit=limit,
        offset=offset,
    )
    return [service.to_read_schema(s) for s in servers]


@router.get("/servers/{server_id}", response_model=MCPServerRead)
def get_mcp_server(
    server_id: uuid.UUID,
    ctx: Annotated[AuthenticatedContext, Depends(require_admin)],
    db: Annotated[Session, Depends(get_db)],
    service: Annotated[MCPServerService, Depends(get_mcp_server_service)],
) -> MCPServerRead:
    server = service.get_server(db, server_id, organization_id=ctx.organization_id)
    return service.to_read_schema(server)


@router.patch("/servers/{server_id}", response_model=MCPServerRead)
def update_mcp_server(
    server_id: uuid.UUID,
    payload: MCPServerUpdate,
    ctx: Annotated[AuthenticatedContext, Depends(require_admin)],
    db: Annotated[Session, Depends(get_db)],
    service: Annotated[MCPServerService, Depends(get_mcp_server_service)],
) -> MCPServerRead:
    server = service.update_server(
        db,
        server_id=server_id,
        organization_id=ctx.organization_id,
        actor_user_id=ctx.user_id,
        actor_role=ctx.role,
        payload=payload,
    )
    db.flush()
    db.refresh(server)
    result = service.to_read_schema(server)
    db.commit()
    return result


@router.delete("/servers/{server_id}", response_model=MCPServerDeleteResponse)
def delete_mcp_server(
    server_id: uuid.UUID,
    ctx: Annotated[AuthenticatedContext, Depends(require_admin)],
    db: Annotated[Session, Depends(get_db)],
    service: Annotated[MCPServerService, Depends(get_mcp_server_service)],
) -> MCPServerDeleteResponse:
    result = service.soft_delete_server(
        db,
        server_id=server_id,
        organization_id=ctx.organization_id,
        actor_user_id=ctx.user_id,
        actor_role=ctx.role,
    )
    db.commit()
    return result


@router.post("/servers/{server_id}/validate", response_model=MCPServerValidationResponse)
def validate_mcp_server(
    server_id: uuid.UUID,
    ctx: Annotated[AuthenticatedContext, Depends(require_admin)],
    db: Annotated[Session, Depends(get_db)],
    service: Annotated[MCPServerService, Depends(get_mcp_server_service)],
) -> MCPServerValidationResponse:
    result = service.validate_connection(
        db,
        server_id=server_id,
        organization_id=ctx.organization_id,
        actor_user_id=ctx.user_id,
        actor_role=ctx.role,
    )
    db.commit()
    return result


@router.post("/servers/{server_id}/discover", response_model=MCPDiscoveryResponse)
def discover_mcp_tools(
    server_id: uuid.UUID,
    ctx: Annotated[AuthenticatedContext, Depends(require_admin)],
    db: Annotated[Session, Depends(get_db)],
    service: Annotated[MCPServerService, Depends(get_mcp_server_service)],
) -> MCPDiscoveryResponse:
    try:
        result = service.discover_tools(
            db,
            server_id=server_id,
            organization_id=ctx.organization_id,
            actor_user_id=ctx.user_id,
            actor_role=ctx.role,
        )
    except (MCPConnectionError, MissingSecretError):
        db.commit()
        raise
    db.commit()
    return result


@router.post("/config/sync", response_model=MCPConfigSyncResponse)
def sync_mcp_config(
    ctx: Annotated[AuthenticatedContext, Depends(require_admin)],
    db: Annotated[Session, Depends(get_db)],
    sync_service: Annotated[MCPConfigSyncService, Depends(get_mcp_config_sync_service)],
) -> MCPConfigSyncResponse:
    result = sync_service.sync_from_file(
        db,
        actor_user_id=ctx.user_id,
        actor_role=ctx.role,
        restrict_organization_id=ctx.organization_id,
    )
    db.commit()
    return result


@router.get("/tools", response_model=list[MCPToolRead])
def list_mcp_tools(
    ctx: Annotated[AuthenticatedContext, Depends(get_current_context)],
    db: Annotated[Session, Depends(get_db)],
    service: Annotated[MCPToolService, Depends(get_mcp_tool_service)],
    server_id: uuid.UUID | None = None,
    store_id: uuid.UUID | None = None,
    approval_status: str | None = None,
    is_active: bool | None = None,
    effective_classification: str | None = None,
    healthy_only: bool = False,
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
) -> list[MCPToolRead]:
    tools = service.list_tools(
        db,
        organization_id=ctx.organization_id,
        caller_role=ctx.role,
        caller_user_id=ctx.user_id,
        caller_store_id=ctx.store_id,
        server_id=server_id,
        filter_store_id=store_id,
        approval_status=approval_status,
        is_active=is_active,
        effective_classification=effective_classification,
        healthy_only=healthy_only,
        limit=limit,
        offset=offset,
    )
    return [MCPToolRead.model_validate(t) for t in tools]


@router.get("/tools/{tool_id}", response_model=MCPToolRead)
def get_mcp_tool(
    tool_id: uuid.UUID,
    ctx: Annotated[AuthenticatedContext, Depends(get_current_context)],
    db: Annotated[Session, Depends(get_db)],
    service: Annotated[MCPToolService, Depends(get_mcp_tool_service)],
) -> MCPToolRead:
    tool = service.get_tool(
        db,
        tool_id=tool_id,
        organization_id=ctx.organization_id,
        caller_role=ctx.role,
        caller_user_id=ctx.user_id,
        caller_store_id=ctx.store_id,
    )
    return MCPToolRead.model_validate(tool)


@router.post("/tools/{tool_id}/approve", response_model=MCPToolRead)
def approve_mcp_tool(
    tool_id: uuid.UUID,
    payload: MCPToolApproveRequest,
    ctx: Annotated[AuthenticatedContext, Depends(require_admin)],
    db: Annotated[Session, Depends(get_db)],
    service: Annotated[MCPToolService, Depends(get_mcp_tool_service)],
) -> MCPToolRead:
    tool = service.approve_tool(
        db,
        tool_id=tool_id,
        organization_id=ctx.organization_id,
        actor_user_id=ctx.user_id,
        actor_role=ctx.role,
        payload=payload,
    )
    db.flush()
    db.refresh(tool)
    result = MCPToolRead.model_validate(tool)
    db.commit()
    return result


@router.post("/tools/{tool_id}/reject", response_model=MCPToolRead)
def reject_mcp_tool(
    tool_id: uuid.UUID,
    payload: MCPToolRejectRequest,
    ctx: Annotated[AuthenticatedContext, Depends(require_admin)],
    db: Annotated[Session, Depends(get_db)],
    service: Annotated[MCPToolService, Depends(get_mcp_tool_service)],
) -> MCPToolRead:
    tool = service.reject_tool(
        db,
        tool_id=tool_id,
        organization_id=ctx.organization_id,
        actor_user_id=ctx.user_id,
        actor_role=ctx.role,
        payload=payload,
    )
    db.flush()
    db.refresh(tool)
    result = MCPToolRead.model_validate(tool)
    db.commit()
    return result


@router.patch("/tools/{tool_id}/classification", response_model=MCPToolRead)
def update_mcp_tool_classification(
    tool_id: uuid.UUID,
    payload: MCPToolClassificationUpdate,
    ctx: Annotated[AuthenticatedContext, Depends(require_admin)],
    db: Annotated[Session, Depends(get_db)],
    service: Annotated[MCPToolService, Depends(get_mcp_tool_service)],
) -> MCPToolRead:
    tool = service.update_classification(
        db,
        tool_id=tool_id,
        organization_id=ctx.organization_id,
        actor_user_id=ctx.user_id,
        actor_role=ctx.role,
        payload=payload,
    )
    db.flush()
    db.refresh(tool)
    result = MCPToolRead.model_validate(tool)
    db.commit()
    return result


@router.post("/tools/{tool_id}/activate", response_model=MCPToolRead)
def activate_mcp_tool(
    tool_id: uuid.UUID,
    ctx: Annotated[AuthenticatedContext, Depends(require_admin)],
    db: Annotated[Session, Depends(get_db)],
    service: Annotated[MCPToolService, Depends(get_mcp_tool_service)],
) -> MCPToolRead:
    tool = service.activate_tool(
        db,
        tool_id=tool_id,
        organization_id=ctx.organization_id,
        actor_user_id=ctx.user_id,
        actor_role=ctx.role,
    )
    db.flush()
    db.refresh(tool)
    result = MCPToolRead.model_validate(tool)
    db.commit()
    return result


@router.post("/tools/{tool_id}/deactivate", response_model=MCPToolRead)
def deactivate_mcp_tool(
    tool_id: uuid.UUID,
    ctx: Annotated[AuthenticatedContext, Depends(require_admin)],
    db: Annotated[Session, Depends(get_db)],
    service: Annotated[MCPToolService, Depends(get_mcp_tool_service)],
) -> MCPToolRead:
    tool = service.deactivate_tool(
        db,
        tool_id=tool_id,
        organization_id=ctx.organization_id,
        actor_user_id=ctx.user_id,
        actor_role=ctx.role,
    )
    db.flush()
    db.refresh(tool)
    result = MCPToolRead.model_validate(tool)
    db.commit()
    return result

