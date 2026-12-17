"""Idempotent declarative JSON/YAML configuration sync for MCP servers."""

import json
import uuid
from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel, Field, HttpUrl, ValidationError
from sqlalchemy.orm import Session

from app.adapters.exceptions import MCPRegistryError
from app.core.config import Settings, get_settings
from app.db import security_context
from app.repositories.mcp_server_repository import MCPServerRepository
from app.schemas.mcp import (
    MCPAuthConfigInput,
    MCPConfigSyncResponse,
    MCPServerCreate,
    MCPServerUpdate,
)
from app.services import audit_service
from app.services.mcp_server_service import MCPServerService


class DeclarativeMCPServerEntry(BaseModel):
    """Schema for a single server entry in declarative JSON/YAML config."""

    organization_code: str = Field(min_length=1, max_length=64)
    store_code: str | None = Field(default=None, max_length=64)
    config_key: str | None = Field(default=None, min_length=1, max_length=128)
    name: str = Field(min_length=1, max_length=128)
    description: str | None = Field(default=None, max_length=1000)
    transport_type: str = "streamable_http"
    endpoint_url: HttpUrl
    auth_config: MCPAuthConfigInput = Field(default_factory=MCPAuthConfigInput)
    connect_timeout_seconds: float = Field(default=5.0, ge=1.0, le=30.0)
    timeout_seconds: float = Field(default=15.0, ge=1.0, le=60.0)
    max_retries: int = Field(default=2, ge=0, le=3)


class MCPConfigSyncService:
    """Loads declarative JSON/YAML MCP server configs and syncs them idempotently."""

    def __init__(
        self,
        *,
        settings: Settings | None = None,
        server_repo: MCPServerRepository | None = None,
        server_service: MCPServerService | None = None,
    ) -> None:
        self._settings = settings or get_settings()
        self._server_repo = server_repo or MCPServerRepository()
        self._server_service = server_service or MCPServerService(settings=self._settings)

    def _load_entries(self, path: Path) -> list[dict[str, Any]]:
        raw_text = path.read_text(encoding="utf-8")
        if path.suffix.lower() == ".json":
            parsed = json.loads(raw_text)
        else:
            parsed = yaml.safe_load(raw_text)

        if isinstance(parsed, dict) and "servers" in parsed:
            entries = parsed["servers"]
        elif isinstance(parsed, list):
            entries = parsed
        else:
            raise ValueError("MCP config file must be a list or an object with a 'servers' list.")

        if not isinstance(entries, list):
            raise ValueError("'servers' in MCP config file must be a list.")
        return [e for e in entries if isinstance(e, dict)]

    def sync_from_file(
        self,
        db: Session,
        *,
        config_path: str | None = None,
        actor_user_id: uuid.UUID | None = None,
        actor_role: str | None = "System",
        restrict_organization_id: uuid.UUID | None = None,
    ) -> MCPConfigSyncResponse:
        target_path = config_path or self._settings.mcp_servers_config_path
        if not target_path:
            return MCPConfigSyncResponse(created=0, updated=0, unchanged=0, failed=0, errors=[])

        path_obj = Path(target_path)
        if not path_obj.is_file():
            err_msg = f"MCP config file not found: {target_path}"
            audit_service.record_event(
                db,
                event_type="mcp.config.sync",
                outcome="failure",
                visibility_scope="admin_only",
                organization_id=restrict_organization_id,
                actor_user_id=actor_user_id,
                actor_role=actor_role,
                target_type="mcp_config",
                details={"error": err_msg},
            )
            return MCPConfigSyncResponse(
                created=0, updated=0, unchanged=0, failed=1, errors=[err_msg]
            )

        try:
            raw_entries = self._load_entries(path_obj)
        except Exception as exc:
            err_msg = f"Failed to parse MCP config file: {type(exc).__name__}"
            audit_service.record_event(
                db,
                event_type="mcp.config.sync",
                outcome="failure",
                visibility_scope="admin_only",
                organization_id=restrict_organization_id,
                actor_user_id=actor_user_id,
                actor_role=actor_role,
                target_type="mcp_config",
                details={"error": err_msg},
            )
            return MCPConfigSyncResponse(
                created=0, updated=0, unchanged=0, failed=1, errors=[err_msg]
            )

        created = 0
        updated = 0
        unchanged = 0
        failed = 0
        errors: list[str] = []

        for idx, raw_entry in enumerate(raw_entries):
            try:
                entry = DeclarativeMCPServerEntry.model_validate(raw_entry)
                if entry.transport_type != "streamable_http":
                    raise ValueError(f"Unsupported transport_type '{entry.transport_type}'.")

                resolved = security_context.resolve_org_store_by_code(
                    db, org_code=entry.organization_code, store_code=entry.store_code
                )
                if resolved is None:
                    raise ValueError(
                        "MCP_CONFIG_INVALID_SCOPE: unknown or unauthorized "
                        f"organization_code '{entry.organization_code}' / "
                        f"store_code '{entry.store_code}'."
                    )
                org_id, store_id = resolved
                if restrict_organization_id is not None and org_id != restrict_organization_id:
                    raise ValueError(
                        "MCP_CONFIG_INVALID_SCOPE: unknown or unauthorized "
                        f"organization_code '{entry.organization_code}'."
                    )
                if restrict_organization_id is None:
                    security_context.set_security_context(
                        db,
                        organization_id=org_id,
                        store_id=store_id,
                        actor_role="system_sync",
                        scope_mode="store" if store_id is not None else "org_wide",
                    )

                cfg_key = entry.config_key or entry.name
                existing = self._server_repo.get_by_config_key_in_scope(
                    db, organization_id=org_id, store_id=store_id, config_key=cfg_key
                )
                if existing is None:
                    existing = self._server_repo.get_by_name_in_scope(
                        db, organization_id=org_id, store_id=store_id, name=entry.name
                    )

                if existing is None:
                    create_payload = MCPServerCreate(
                        name=entry.name,
                        store_id=store_id,
                        description=entry.description,
                        transport_type="streamable_http",
                        endpoint_url=entry.endpoint_url,
                        auth_config=entry.auth_config,
                        connect_timeout_seconds=entry.connect_timeout_seconds,
                        timeout_seconds=entry.timeout_seconds,
                        max_retries=entry.max_retries,
                    )
                    self._server_service.register_server(
                        db,
                        organization_id=org_id,
                        actor_user_id=actor_user_id,
                        actor_role=actor_role,
                        payload=create_payload,
                        registration_source="config",
                        config_key=cfg_key,
                    )
                    created += 1
                else:
                    # Preserve manual Admin is_active, deleted_at, and tool approvals
                    update_payload = MCPServerUpdate(
                        name=entry.name,
                        description=entry.description,
                        transport_type="streamable_http",
                        endpoint_url=entry.endpoint_url,
                        auth_config=entry.auth_config,
                        connect_timeout_seconds=entry.connect_timeout_seconds,
                        timeout_seconds=entry.timeout_seconds,
                        max_retries=entry.max_retries,
                    )
                    self._server_service.update_server(
                        db,
                        server_id=existing.id,
                        organization_id=org_id,
                        actor_user_id=actor_user_id,
                        actor_role=actor_role,
                        payload=update_payload,
                        allow_encrypted_db=False,
                    )
                    updated += 1
                if restrict_organization_id is None:
                    db.commit()
            except (ValidationError, MCPRegistryError, ValueError) as exc:
                if restrict_organization_id is None:
                    db.rollback()
                failed += 1
                err_text = f"Entry #{idx}: {str(exc)[:200]}"
                errors.append(err_text)
                audit_service.record_event(
                    db,
                    event_type="mcp.config.sync_entry",
                    outcome="failure",
                    visibility_scope="admin_only",
                    organization_id=restrict_organization_id,
                    actor_user_id=actor_user_id,
                    actor_role=actor_role,
                    target_type="mcp_config",
                    details={"entry_index": idx, "error": err_text},
                )

        audit_service.record_event(
            db,
            event_type="mcp.config.sync",
            outcome="success" if failed == 0 else "partial_failure",
            visibility_scope="admin_only",
            organization_id=restrict_organization_id,
            actor_user_id=actor_user_id,
            actor_role=actor_role,
            target_type="mcp_config",
            details={
                "created": created,
                "updated": updated,
                "unchanged": unchanged,
                "failed": failed,
            },
        )
        return MCPConfigSyncResponse(
            created=created,
            updated=updated,
            unchanged=unchanged,
            failed=failed,
            errors=errors,
        )
