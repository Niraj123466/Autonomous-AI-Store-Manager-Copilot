"""Typed application configuration loaded from environment variables."""

from functools import lru_cache
from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Application settings sourced from environment variables or .env."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_env: Literal["development", "demo", "test", "production"] = "development"

    migration_database_url: str = Field(
        default="postgresql+psycopg://postgres:postgres@localhost:5432/store_manager"
    )
    database_url: str = Field(
        default="postgresql+psycopg://app_runtime:app_runtime@localhost:5432/store_manager"
    )

    jwt_secret_key: str = Field(default="dev-only-insecure-change-me-32-bytes-minimum")
    jwt_algorithm: str = "HS256"

    # Configurable token lifetimes (ADR-035)
    access_token_ttl_minutes: int = Field(default=15, ge=1)
    refresh_token_ttl_days: int = Field(default=7, ge=1)

    # Initial Administrator bootstrap configuration (independent of seed-demo)
    bootstrap_org_code: str = "org-primary"
    bootstrap_org_name: str = "Primary Retail Organization"
    bootstrap_admin_email: str | None = None
    bootstrap_admin_password: str | None = None

    # Demo Manager password (development/demo/test only)
    demo_manager_password: str | None = None

    # Dynamic MCP Tool Registry (Feature 003)
    mcp_credentials_encryption_key: str | None = None
    mcp_credentials_previous_keys: str | None = None
    mcp_servers_config_path: str | None = None
    mcp_sync_on_startup: bool = False
    mcp_allowed_hosts: str = ""
    mcp_allowed_cidrs: str = ""
    mcp_allow_private_networks: bool = False

    # Conversational Copilot (Feature 004) - fallback/bootstrap defaults
    # PolicyRecord remains authoritative for organization/store-scoped TTLs.
    gemini_api_key: str | None = None
    gemini_model: str = "gemini-3.5-flash-lite"
    llm_timeout_seconds: float = Field(default=30.0, gt=0.0)
    conversation_retention_days: int = Field(default=30, ge=1)
    action_proposal_ttl_minutes: int = Field(default=15, ge=1)
    h_approval_ttl_minutes: int = Field(default=1440, ge=1)

    # Proactive Monitoring (Feature 005) - scheduled-trigger machine auth
    monitoring_schedule_token: str | None = None
    monitoring_schedule_previous_token: str | None = None
    monitoring_schedule_allowed_org_ids: str = ""
    monitoring_schedule_allowed_store_ids: str = ""

    # Autonomous Execution (Feature 006) - scheduled-trigger auth & worker defaults
    execution_schedule_token: str | None = None
    execution_schedule_previous_token: str | None = None
    execution_schedule_allowed_org_ids: str = ""
    execution_schedule_allowed_store_ids: str = ""
    execution_worker_lease_seconds: int = Field(default=120, ge=10, le=3600)
    execution_worker_max_retries: int = Field(default=3, ge=0, le=10)
    execution_worker_backoff_base_seconds: int = Field(default=15, ge=1, le=600)


@lru_cache
def get_settings() -> Settings:
    """Return cached Settings instance."""
    return Settings()

