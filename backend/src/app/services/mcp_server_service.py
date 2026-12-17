"""Service layer for MCP server registration, validation, discovery, and lifecycle."""

import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.adapters.exceptions import (
    MCPConflictError,
    MCPConnectionError,
    MCPNotFoundError,
    MCPValidationError,
    MissingSecretError,
)
from app.adapters.mcp import get_mcp_transport
from app.adapters.mcp.base import MCPConnectionParams, MCPTransport
from app.core.config import Settings, get_settings
from app.models.mcp_server import MCPServer
from app.models.mcp_tool import MCPTool
from app.models.store import Store
from app.repositories.mcp_server_repository import MCPServerRepository
from app.repositories.mcp_tool_repository import MCPToolRepository
from app.schemas.mcp import (
    MCPAuthConfigInput,
    MCPAuthSummary,
    MCPDiscoveryResponse,
    MCPServerCreate,
    MCPServerDeleteResponse,
    MCPServerRead,
    MCPServerUpdate,
    MCPServerValidationResponse,
    MCPToolRead,
)
from app.services import audit_service
from app.services.capability_registry_service import CapabilityRegistryService
from app.services.mcp_credentials import CredentialVault
from app.services.mcp_schema_validator import MCPSchemaValidator, sanitize_untrusted_text
from app.services.mcp_url_validator import MCPUrlValidator


class MCPServerService:
    """Orchestrates MCP server lifecycle, SSRF validation, connection checks, and discovery."""

    def __init__(
        self,
        *,
        settings: Settings | None = None,
        server_repo: MCPServerRepository | None = None,
        tool_repo: MCPToolRepository | None = None,
        vault: CredentialVault | None = None,
        url_validator: MCPUrlValidator | None = None,
        schema_validator: MCPSchemaValidator | None = None,
        transport_override: MCPTransport | None = None,
    ) -> None:
        self._settings = settings or get_settings()
        self._server_repo = server_repo or MCPServerRepository()
        self._tool_repo = tool_repo or MCPToolRepository()
        self._vault = vault or CredentialVault(self._settings)
        self._url_validator = url_validator or MCPUrlValidator(self._settings)
        self._schema_validator = schema_validator or MCPSchemaValidator()
        self._transport_override = transport_override

    def _get_transport(self, transport_type: str) -> MCPTransport:
        if self._transport_override is not None:
            return self._transport_override
        return get_mcp_transport(transport_type)

    def _verify_store_in_org(
        self, db: Session, *, organization_id: uuid.UUID, store_id: uuid.UUID | None
    ) -> None:
        if store_id is None:
            return
        store = db.scalar(
            select(Store).where(Store.id == store_id, Store.organization_id == organization_id)
        )
        if store is None:
            raise MCPValidationError(
                "Referenced store does not exist within the caller's organization."
            )

    def to_read_schema(self, server: MCPServer) -> MCPServerRead:
        summary = MCPAuthSummary.model_validate(self._vault.redact(server.auth_config_json))
        return MCPServerRead(
            id=server.id,
            organization_id=server.organization_id,
            store_id=server.store_id,
            name=server.name,
            config_key=server.config_key,
            description=server.description,
            transport_type=server.transport_type,
            endpoint_url=server.endpoint_url,
            auth_summary=summary,
            timeout_seconds=server.timeout_seconds,
            connect_timeout_seconds=server.connect_timeout_seconds,
            max_retries=server.max_retries,
            registration_source=server.registration_source,
            health_status=server.health_status,
            health_message=server.health_message,
            is_active=server.is_active,
            last_validated_at=server.last_validated_at,
            last_discovered_at=server.last_discovered_at,
            server_capabilities_json=server.server_capabilities_json,
            created_at=server.created_at,
            updated_at=server.updated_at,
        )

    def register_server(
        self,
        db: Session,
        *,
        organization_id: uuid.UUID,
        actor_user_id: uuid.UUID | None,
        actor_role: str | None,
        payload: MCPServerCreate,
        registration_source: str = "api",
        config_key: str | None = None,
    ) -> MCPServer:
        self._verify_store_in_org(db, organization_id=organization_id, store_id=payload.store_id)
        existing = self._server_repo.get_by_name_in_scope(
            db, organization_id=organization_id, store_id=payload.store_id, name=payload.name
        )
        if existing is not None:
            raise MCPConflictError(f"MCP server '{payload.name}' already exists in this scope.")

        validated_ep = self._url_validator.validate_and_resolve(str(payload.endpoint_url))
        sealed_auth = self._vault.validate_and_seal(
            auth_type=payload.auth_config.auth_type,
            secret_mode=payload.auth_config.secret_mode,
            secret_value=payload.auth_config.secret_value,
            env_var_name=payload.auth_config.env_var_name,
            header_name=payload.auth_config.header_name,
            allow_encrypted_db=(registration_source == "api"),
        )

        server = MCPServer(
            organization_id=organization_id,
            store_id=payload.store_id,
            name=payload.name,
            config_key=config_key,
            description=sanitize_untrusted_text(payload.description, max_len=1000),
            transport_type=payload.transport_type,
            endpoint_url=validated_ep.url,
            auth_config_json=sealed_auth,
            timeout_seconds=payload.timeout_seconds,
            connect_timeout_seconds=payload.connect_timeout_seconds,
            max_retries=payload.max_retries,
            registration_source=registration_source,
            health_status="pending",
            is_active=True,
            created_by_user_id=actor_user_id,
        )
        self._server_repo.create(db, server)
        audit_service.record_event(
            db,
            event_type="mcp.server.registered",
            outcome="success",
            visibility_scope="admin_only",
            organization_id=organization_id,
            store_id=payload.store_id,
            actor_user_id=actor_user_id,
            actor_role=actor_role,
            target_type="mcp_server",
            target_id=str(server.id),
            details={
                "name": server.name,
                "transport_type": server.transport_type,
                "registration_source": registration_source,
            },
        )
        return server

    def get_server(
        self, db: Session, server_id: uuid.UUID, *, organization_id: uuid.UUID
    ) -> MCPServer:
        server = self._server_repo.get_active_by_id(
            db, server_id, organization_id=organization_id
        )
        if server is None:
            raise MCPNotFoundError("MCP server not found.")
        return server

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
        return self._server_repo.list_servers(
            db,
            organization_id=organization_id,
            store_id=store_id,
            health_status=health_status,
            is_active=is_active,
            limit=limit,
            offset=offset,
        )

    def _reset_trust_for_identity_change(
        self,
        db: Session,
        server: MCPServer,
        *,
        actor_user_id: uuid.UUID | None,
        actor_role: str | None,
    ) -> None:
        server.health_status = "pending"
        server.health_message = "Connection identity changed; re-validation required."
        server.last_validated_at = None
        server.server_capabilities_json = None

        tools = self._tool_repo.get_by_server_id(db, server.id)
        for tool in tools:
            tool.is_active = False
            if tool.approval_status == "approved":
                tool.approval_status = "pending_approval"
                tool.approved_by_user_id = None
                tool.approved_at = None

        audit_service.record_event(
            db,
            event_type="mcp.server.identity_changed",
            outcome="success",
            visibility_scope="admin_only",
            organization_id=server.organization_id,
            store_id=server.store_id,
            actor_user_id=actor_user_id,
            actor_role=actor_role,
            target_type="mcp_server",
            target_id=str(server.id),
            details={"tools_reset_count": len(tools)},
        )

    def update_server(
        self,
        db: Session,
        *,
        server_id: uuid.UUID,
        organization_id: uuid.UUID,
        actor_user_id: uuid.UUID | None,
        actor_role: str | None,
        payload: MCPServerUpdate,
        allow_encrypted_db: bool = True,
    ) -> MCPServer:
        server = self.get_server(db, server_id, organization_id=organization_id)
        identity_changed = False

        if payload.name is not None and payload.name != server.name:
            dup = self._server_repo.get_by_name_in_scope(
                db,
                organization_id=server.organization_id,
                store_id=server.store_id,
                name=payload.name,
            )
            if dup is not None and dup.id != server.id:
                raise MCPConflictError(f"MCP server '{payload.name}' already exists in this scope.")
            server.name = payload.name

        if payload.description is not None:
            server.description = sanitize_untrusted_text(payload.description, max_len=1000)

        if payload.transport_type is not None and payload.transport_type != server.transport_type:
            server.transport_type = payload.transport_type
            identity_changed = True

        if payload.endpoint_url is not None:
            validated_ep = self._url_validator.validate_and_resolve(str(payload.endpoint_url))
            if validated_ep.url != server.endpoint_url:
                server.endpoint_url = validated_ep.url
                identity_changed = True

        if payload.auth_config is not None:
            server.auth_config_json = self._vault.validate_and_seal(
                auth_type=payload.auth_config.auth_type,
                secret_mode=payload.auth_config.secret_mode,
                secret_value=payload.auth_config.secret_value,
                env_var_name=payload.auth_config.env_var_name,
                header_name=payload.auth_config.header_name,
                allow_encrypted_db=allow_encrypted_db,
            )

        if payload.connect_timeout_seconds is not None:
            server.connect_timeout_seconds = payload.connect_timeout_seconds
        if payload.timeout_seconds is not None:
            server.timeout_seconds = payload.timeout_seconds
        if payload.max_retries is not None:
            server.max_retries = payload.max_retries

        if payload.is_active is not None and payload.is_active != server.is_active:
            server.is_active = payload.is_active
            if not payload.is_active:
                self._tool_repo.deactivate_all_for_server(db, server.id)

        if identity_changed:
            self._reset_trust_for_identity_change(
                db, server, actor_user_id=actor_user_id, actor_role=actor_role
            )

        db.flush()
        audit_service.record_event(
            db,
            event_type="mcp.server.updated",
            outcome="success",
            visibility_scope="admin_only",
            organization_id=server.organization_id,
            store_id=server.store_id,
            actor_user_id=actor_user_id,
            actor_role=actor_role,
            target_type="mcp_server",
            target_id=str(server.id),
            details={"identity_changed": identity_changed, "is_active": server.is_active},
        )
        return server

    def soft_delete_server(
        self,
        db: Session,
        *,
        server_id: uuid.UUID,
        organization_id: uuid.UUID,
        actor_user_id: uuid.UUID,
        actor_role: str,
    ) -> MCPServerDeleteResponse:
        server = self.get_server(db, server_id, organization_id=organization_id)
        deactivated_count = self._tool_repo.deactivate_all_for_server(db, server.id)
        self._server_repo.soft_delete(db, server)
        audit_service.record_event(
            db,
            event_type="mcp.server.deleted",
            outcome="success",
            visibility_scope="admin_only",
            organization_id=server.organization_id,
            store_id=server.store_id,
            actor_user_id=actor_user_id,
            actor_role=actor_role,
            target_type="mcp_server",
            target_id=str(server.id),
            details={"deactivated_tools_count": deactivated_count},
        )
        assert server.deleted_at is not None
        return MCPServerDeleteResponse(
            id=server.id,
            deleted_at=server.deleted_at,
            deactivated_tools_count=deactivated_count,
        )

    def _build_connection_params(self, server: MCPServer) -> MCPConnectionParams:
        if not server.endpoint_url:
            raise MCPValidationError("MCP server endpoint_url is not configured.")
        validated_ep = self._url_validator.validate_and_resolve(server.endpoint_url)
        headers = self._vault.resolve_headers(server.auth_config_json)
        return MCPConnectionParams(
            endpoint_url=validated_ep.url,
            headers=headers,
            connect_timeout_seconds=server.connect_timeout_seconds,
            timeout_seconds=server.timeout_seconds,
            max_retries=server.max_retries,
            pinned_ips=validated_ep.resolved_ips,
        )

    def validate_connection(
        self,
        db: Session,
        *,
        server_id: uuid.UUID,
        organization_id: uuid.UUID,
        actor_user_id: uuid.UUID,
        actor_role: str,
    ) -> MCPServerValidationResponse:
        server = self.get_server(db, server_id, organization_id=organization_id)
        now = datetime.now(UTC)
        transport = self._get_transport(server.transport_type)

        try:
            params = self._build_connection_params(server)
            caps = transport.validate_connection(params)
            server.health_status = "healthy"
            server.health_message = "Connection validated."
            server.last_validated_at = now
            server.server_capabilities_json = {
                "protocol_version": caps.protocol_version,
                "server_info": caps.server_info,
                "capabilities": caps.capabilities,
            }
            outcome = "success"
        except MissingSecretError as exc:
            server.health_status = "degraded"
            server.health_message = exc.message[:512]
            server.last_validated_at = now
            outcome = "failure"
        except MCPConnectionError as exc:
            server.health_status = exc.health_status
            server.health_message = exc.message[:512]
            server.last_validated_at = now
            outcome = "failure"
        except MCPValidationError as exc:
            server.health_status = "degraded"
            server.health_message = exc.message[:512]
            server.last_validated_at = now
            outcome = "failure"

        db.flush()
        audit_service.record_event(
            db,
            event_type="mcp.server.validated",
            outcome=outcome,
            visibility_scope="admin_only",
            organization_id=server.organization_id,
            store_id=server.store_id,
            actor_user_id=actor_user_id,
            actor_role=actor_role,
            target_type="mcp_server",
            target_id=str(server.id),
            details={
                "health_status": server.health_status,
                "health_message": server.health_message,
            },
        )
        return MCPServerValidationResponse(
            server_id=server.id,
            health_status=server.health_status,
            health_message=server.health_message,
            last_validated_at=now,
            server_capabilities_json=server.server_capabilities_json,
        )

    def discover_tools(
        self,
        db: Session,
        *,
        server_id: uuid.UUID,
        organization_id: uuid.UUID,
        actor_user_id: uuid.UUID,
        actor_role: str,
    ) -> MCPDiscoveryResponse:
        server = self.get_server(db, server_id, organization_id=organization_id)
        now = datetime.now(UTC)
        transport = self._get_transport(server.transport_type)

        try:
            params = self._build_connection_params(server)
            raw_tools = transport.list_tools(params)
        except MissingSecretError as exc:
            server.health_status = "degraded"
            server.health_message = exc.message[:512]
            db.flush()
            audit_service.record_event(
                db,
                event_type="mcp.server.discovered",
                outcome="failure",
                visibility_scope="admin_only",
                organization_id=server.organization_id,
                store_id=server.store_id,
                actor_user_id=actor_user_id,
                actor_role=actor_role,
                target_type="mcp_server",
                target_id=str(server.id),
                details={"error": server.health_message},
            )
            raise
        except MCPConnectionError as exc:
            server.health_status = exc.health_status
            server.health_message = exc.message[:512]
            db.flush()
            audit_service.record_event(
                db,
                event_type="mcp.server.discovered",
                outcome="failure",
                visibility_scope="admin_only",
                organization_id=server.organization_id,
                store_id=server.store_id,
                actor_user_id=actor_user_id,
                actor_role=actor_role,
                target_type="mcp_server",
                target_id=str(server.id),
                details={"error": server.health_message},
            )
            raise

        registry = CapabilityRegistryService(db)
        existing_by_name = {t.name: t for t in self._tool_repo.get_by_server_id(db, server.id)}
        seen_names: set[str] = set()
        new_count = 0
        drifted_count = 0
        invalid_count = 0
        unavailable_count = 0
        rediscovered_count = 0

        for raw in raw_tools:
            validated = self._schema_validator.validate_tool(raw)
            if validated.name in seen_names:
                continue
            seen_names.add(validated.name)
            if validated.validation_status == "invalid_schema":
                invalid_count += 1

            existing = existing_by_name.get(validated.name)
            if existing is None:
                new_tool = MCPTool(
                    server_id=server.id,
                    organization_id=server.organization_id,
                    store_id=server.store_id,
                    name=validated.name,
                    description=validated.description,
                    input_schema_json=validated.input_schema,
                    output_schema_json=validated.output_schema,
                    schema_hash=validated.schema_hash,
                    discovered_classification=validated.discovered_classification,
                    effective_classification="write",  # Default-deny: Admin must confirm read_only
                    validation_status=validated.validation_status,
                    validation_error=validated.validation_error,
                    approval_status="pending_approval",
                    is_active=False,
                    last_discovered_at=now,
                )
                self._tool_repo.add(db, new_tool)
                db.flush()
                registry.register_mcp_tool_capability(
                    server=server,
                    tool=new_tool,
                    actor_user_id=actor_user_id,
                    actor_role=actor_role,
                )
                new_count += 1
            else:
                was_unavailable = existing.validation_status == "unavailable"
                schema_changed = existing.schema_hash != validated.schema_hash
                cls_changed = (
                    existing.discovered_classification != validated.discovered_classification
                )

                existing.description = validated.description
                existing.input_schema_json = validated.input_schema
                existing.output_schema_json = validated.output_schema
                existing.schema_hash = validated.schema_hash
                existing.discovered_classification = validated.discovered_classification
                existing.validation_status = validated.validation_status
                existing.validation_error = validated.validation_error
                existing.last_discovered_at = now

                if (
                    validated.validation_status == "invalid_schema"
                    or schema_changed
                    or cls_changed
                ):
                    if existing.approval_status == "approved" or existing.is_active:
                        drifted_count += 1
                    existing.approval_status = "pending_approval"
                    existing.is_active = False
                    existing.approved_by_user_id = None
                    existing.approved_at = None
                    if validated.discovered_classification == "write":
                        existing.effective_classification = "write"

                    existing_cap = registry.repo.get_definition_by_mcp_tool_id(existing.id)
                    if validated.validation_status == "invalid_schema":
                        if existing_cap is not None:
                            if existing_cap.lifecycle_status in {"enabled", "authorized"}:
                                existing_cap.lifecycle_status = "disabled"
                            existing_cap.is_enabled = False
                            audit_service.record_event(
                                db,
                                event_type="capability.invalid_schema_discovered",
                                outcome="failure",
                                visibility_scope="admin_only",
                                organization_id=server.organization_id,
                                store_id=server.store_id,
                                actor_user_id=actor_user_id,
                                actor_role=actor_role,
                                target_type="capability_definition",
                                target_id=str(existing_cap.id),
                                details={
                                    "capability_key": existing_cap.capability_key,
                                    "validation_error": validated.validation_error,
                                },
                            )
                    elif existing_cap is not None and schema_changed:
                        registry.handle_schema_drift(
                            existing_cap.id,
                            new_input_schema=validated.input_schema,
                            new_output_schema=validated.output_schema,
                            actor_user_id=actor_user_id,
                            actor_role=actor_role,
                        )
                    elif existing_cap is None:
                        registry.register_mcp_tool_capability(
                            server=server,
                            tool=existing,
                            actor_user_id=actor_user_id,
                            actor_role=actor_role,
                        )
                elif was_unavailable:
                    existing.is_active = False
                    rediscovered_count += 1
                    existing_cap = registry.repo.get_definition_by_mcp_tool_id(existing.id)
                    if existing_cap is not None and validated.validation_status == "valid":
                        registry.record_execution_success(
                            existing_cap.id,
                            organization_id=existing_cap.organization_id,
                            store_id=existing_cap.store_id,
                        )

        for name, tool in existing_by_name.items():
            if name not in seen_names and tool.validation_status != "unavailable":
                tool.validation_status = "unavailable"
                tool.is_active = False
                unavailable_count += 1
                existing_cap = registry.repo.get_definition_by_mcp_tool_id(tool.id)
                if existing_cap is not None:
                    registry.mark_unavailable(
                        existing_cap.id,
                        error_code="MCP_TOOL_MISSING",
                        organization_id=existing_cap.organization_id,
                        store_id=existing_cap.store_id,
                    )

        server.last_discovered_at = now
        db.flush()

        all_tools = self._tool_repo.get_by_server_id(db, server.id)
        audit_service.record_event(
            db,
            event_type="mcp.server.discovered",
            outcome="success",
            visibility_scope="admin_only",
            organization_id=server.organization_id,
            store_id=server.store_id,
            actor_user_id=actor_user_id,
            actor_role=actor_role,
            target_type="mcp_server",
            target_id=str(server.id),
            details={
                "discovered_count": len(seen_names),
                "new_count": new_count,
                "drifted_count": drifted_count,
                "invalid_count": invalid_count,
                "unavailable_count": unavailable_count,
                "rediscovered_count": rediscovered_count,
            },
        )
        return MCPDiscoveryResponse(
            server_id=server.id,
            discovered_count=len(seen_names),
            new_count=new_count,
            drifted_count=drifted_count,
            invalid_count=invalid_count,
            unavailable_count=unavailable_count,
            rediscovered_count=rediscovered_count,
            tools=[MCPToolRead.model_validate(t) for t in all_tools],
        )


def build_auth_input_from_dict(raw: dict[str, Any]) -> MCPAuthConfigInput:
    """Helper to parse auth_config dict safely."""
    return MCPAuthConfigInput.model_validate(raw)
