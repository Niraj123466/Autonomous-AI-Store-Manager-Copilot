"""Pydantic v2 request and response schemas for Dynamic MCP Tool Registry."""

import uuid
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, HttpUrl


class MCPAuthConfigInput(BaseModel):
    """Write-only authentication configuration for registering/updating an MCP server."""

    auth_type: Literal["none", "bearer", "api_key", "custom_headers"] = "none"
    secret_mode: Literal["none", "encrypted_db", "env_ref"] = "none"
    secret_value: str | None = Field(default=None, min_length=1, max_length=4096)
    env_var_name: str | None = Field(default=None, min_length=2, max_length=128)
    header_name: str | None = Field(default=None, min_length=1, max_length=128)


class MCPAuthSummary(BaseModel):
    """Redacted authentication summary safe for API responses and audit logs."""

    auth_type: str
    secret_mode: str
    key_version: str | None = None
    env_var_name: str | None = None
    header_name: str | None = None
    has_secret: bool


class MCPServerCreate(BaseModel):
    """Request payload to register an external MCP server."""

    name: str = Field(min_length=1, max_length=128)
    store_id: uuid.UUID | None = None
    description: str | None = Field(default=None, max_length=1000)
    transport_type: Literal["streamable_http"] = "streamable_http"
    endpoint_url: HttpUrl
    auth_config: MCPAuthConfigInput = Field(default_factory=MCPAuthConfigInput)
    connect_timeout_seconds: float = Field(default=5.0, ge=1.0, le=30.0)
    timeout_seconds: float = Field(default=15.0, ge=1.0, le=60.0)
    max_retries: int = Field(default=2, ge=0, le=3)


class MCPServerUpdate(BaseModel):
    """Request payload to update an MCP server."""

    name: str | None = Field(default=None, min_length=1, max_length=128)
    description: str | None = Field(default=None, max_length=1000)
    transport_type: Literal["streamable_http"] | None = None
    endpoint_url: HttpUrl | None = None
    auth_config: MCPAuthConfigInput | None = None
    connect_timeout_seconds: float | None = Field(default=None, ge=1.0, le=30.0)
    timeout_seconds: float | None = Field(default=None, ge=1.0, le=60.0)
    max_retries: int | None = Field(default=None, ge=0, le=3)
    is_active: bool | None = None


class MCPServerRead(BaseModel):
    """Redacted MCPServer representation."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    organization_id: uuid.UUID
    store_id: uuid.UUID | None
    name: str
    server_slug: str | None = None
    tenant_context_mode: str = "unconfigured"
    config_key: str | None
    description: str | None
    transport_type: str
    endpoint_url: str | None
    auth_summary: MCPAuthSummary
    timeout_seconds: float
    connect_timeout_seconds: float
    max_retries: int
    registration_source: str
    health_status: str
    health_message: str | None
    is_active: bool
    last_validated_at: datetime | None
    last_discovered_at: datetime | None
    server_capabilities_json: dict[str, Any] | None
    created_at: datetime
    updated_at: datetime


class MCPServerValidationResponse(BaseModel):
    """Result of on-demand MCP server connection validation."""

    server_id: uuid.UUID
    health_status: str
    health_message: str | None
    last_validated_at: datetime
    server_capabilities_json: dict[str, Any] | None = None


class MCPServerDeleteResponse(BaseModel):
    """Result of soft-deleting an MCP server."""

    id: uuid.UUID
    deleted_at: datetime
    deactivated_tools_count: int


class MCPConfigSyncResponse(BaseModel):
    """Summary of declarative MCP server configuration synchronization."""

    created: int
    updated: int
    unchanged: int
    failed: int
    errors: list[str] = Field(default_factory=list)


class MCPToolRead(BaseModel):
    """Discovered and governed MCP tool representation."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    server_id: uuid.UUID
    organization_id: uuid.UUID
    store_id: uuid.UUID | None
    name: str
    description: str | None
    input_schema_json: dict[str, Any]
    output_schema_json: dict[str, Any] | None
    schema_hash: str
    discovered_classification: str
    effective_classification: str
    classification_override_reason: str | None
    validation_status: str
    validation_error: str | None
    approval_status: str
    is_active: bool
    action_policy_json: dict[str, Any]
    approved_by_user_id: uuid.UUID | None
    approved_at: datetime | None
    last_discovered_at: datetime
    created_at: datetime
    updated_at: datetime


class MCPDiscoveryResponse(BaseModel):
    """Summary and discovered tools from an MCP discovery run."""

    server_id: uuid.UUID
    discovered_count: int
    new_count: int
    drifted_count: int
    invalid_count: int
    unavailable_count: int
    rediscovered_count: int
    tools: list[MCPToolRead]


def _default_allowed_roles() -> list[Literal["Administrator", "Manager"]]:
    return ["Administrator"]


class MCPActionPolicyInput(BaseModel):
    """Action policy bound to an approved MCP tool."""

    allowed_roles: list[Literal["Administrator", "Manager"]] = Field(
        default_factory=_default_allowed_roles
    )
    require_confirmation: bool = True
    requires_h_approval: bool = False
    notes: str | None = Field(default=None, max_length=500)


class MCPToolApproveRequest(BaseModel):
    """Administrator approval request for a discovered MCP tool."""

    action_policy: MCPActionPolicyInput = Field(default_factory=MCPActionPolicyInput)
    effective_classification: Literal["read_only", "write"] | None = None
    classification_reason: str | None = Field(default=None, max_length=512)


class MCPToolRejectRequest(BaseModel):
    """Administrator rejection request for a discovered MCP tool."""

    reason: str = Field(min_length=1, max_length=512)


class MCPToolClassificationUpdate(BaseModel):
    """Administrator classification update request (triggers re-approval if approved)."""

    effective_classification: Literal["read_only", "write"]
    reason: str = Field(min_length=1, max_length=512)
