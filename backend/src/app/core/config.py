"""Typed application configuration loaded from environment variables."""

from functools import lru_cache
from typing import Literal

from pydantic import Field, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy.engine import URL, make_url


def _parse_postgres_url(raw_url: str, *, field_name: str) -> URL:
    """Validate a PostgreSQL SQLAlchemy URL without leaking credentials in errors."""
    cleaned = raw_url.strip()
    if not cleaned:
        raise ValueError(f"{field_name} must not be empty.")
    try:
        parsed = make_url(cleaned)
    except Exception as exc:
        raise ValueError(f"{field_name} is not a valid database URL.") from exc
    if not parsed.drivername.startswith("postgresql"):
        raise ValueError(f"{field_name} must use a postgresql driver.")
    if not parsed.host or not parsed.database or not parsed.username:
        raise ValueError(f"{field_name} must include username, host, and database name.")
    return parsed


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
    analytics_database_url: str | None = Field(default=None)

    @field_validator("migration_database_url", "database_url")
    @classmethod
    def _validate_required_db_urls(cls, value: str, info: object) -> str:
        field_name = getattr(info, "field_name", "database_url")
        _parse_postgres_url(value, field_name=str(field_name))
        return value.strip()

    @field_validator("analytics_database_url")
    @classmethod
    def _validate_optional_analytics_url(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        if not cleaned:
            return None
        _parse_postgres_url(cleaned, field_name="analytics_database_url")
        return cleaned

    @model_validator(mode="after")
    def _validate_role_url_separation(self) -> "Settings":
        """Ensure analytics_database_url never reuses runtime or migration role credentials."""
        if self.analytics_database_url is None:
            return self
        ana_url = _parse_postgres_url(
            self.analytics_database_url, field_name="analytics_database_url"
        )
        runtime_url = _parse_postgres_url(self.database_url, field_name="database_url")
        mig_url = _parse_postgres_url(
            self.migration_database_url, field_name="migration_database_url"
        )
        if ana_url.username and ana_url.username == runtime_url.username:
            raise ValueError(
                "analytics_database_url must use a dedicated role distinct from database_url."
            )
        if ana_url.username and ana_url.username == mig_url.username:
            raise ValueError(
                "analytics_database_url must use a dedicated role distinct from "
                "migration_database_url."
            )
        if self.app_env == "production" and self.analytics_min_group_size < 5:
            raise ValueError(
                "analytics_min_group_size must be at least 5 when APP_ENV=production."
            )
        return self

    def require_analytics_database_url(self) -> str:
        """Return configured analytics_database_url or fail closed without fallback."""
        if not self.analytics_database_url:
            raise ValueError(
                "ANALYTICS_DATABASE_URL is required and has no fallback to runtime credentials."
            )
        return self.analytics_database_url

    def validate_startup(self) -> None:
        """Validate critical security/configuration invariants before serving traffic."""
        if self.app_env == "production":
            secret_lower = self.jwt_secret_key.strip().lower()
            insecure_jwt_markers = (
                "dev-only-insecure",
                "change-me",
                "change_me",
                "changeme",
                "placeholder",
                "replace-with",
                "replace_with",
            )
            if (
                len(self.jwt_secret_key.strip()) < 32
                or any(marker in secret_lower for marker in insecure_jwt_markers)
            ):
                raise ValueError(
                    "JWT_SECRET_KEY must be set to a unique random secret of at least "
                    "32 characters when APP_ENV=production."
                )
            if not self.analytics_database_url:
                raise ValueError(
                    "ANALYTICS_DATABASE_URL must be configured when APP_ENV=production."
                )
            insecure_db_passwords = frozenset(
                {
                    "",
                    "postgres",
                    "app_runtime",
                    "analytics_readonly",
                    "postgres_local_dev",
                    "app_runtime_local_dev",
                    "analytics_readonly_local_dev",
                    "password",
                    "changeme",
                    "change_me",
                }
            )
            for field_name, raw_url in (
                ("MIGRATION_DATABASE_URL", self.migration_database_url),
                ("DATABASE_URL", self.database_url),
                ("ANALYTICS_DATABASE_URL", self.analytics_database_url),
            ):
                parsed = _parse_postgres_url(raw_url, field_name=field_name)
                pw = (parsed.password or "").strip().lower()
                if (
                    pw in insecure_db_passwords
                    or "change_me" in pw
                    or "change-me" in pw
                    or "local_dev" in pw
                ):
                    raise ValueError(
                        f"{field_name} must use a strong, non-default password "
                        "when APP_ENV=production."
                    )
        elif not self.jwt_secret_key.strip():
            raise ValueError("JWT_SECRET_KEY must not be empty.")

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

    # Dynamic Analytics Foundation (Milestone 1 — feature flag remains off)
    copilot_dynamic_analytics_enabled: bool = False
    analytics_pool_size: int = Field(default=3, ge=1, le=20)
    analytics_max_overflow: int = Field(default=2, ge=0, le=20)
    analytics_pool_timeout_seconds: float = Field(default=5.0, gt=0.0, le=60.0)
    analytics_statement_timeout_ms: int = Field(default=5000, ge=500, le=30000)
    analytics_min_group_size: int = Field(default=5, ge=1, le=50)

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

    # Observability — Structured Logging, OpenTelemetry, and optional Langfuse
    log_level: str = "INFO"
    log_format: Literal["json", "text"] = "json"
    otel_enabled: bool = True
    otel_service_name: str = "autonomous-store-manager-backend"
    otel_service_version: str = "0.1.0"
    otel_exporter_otlp_endpoint: str | None = None
    otel_exporter_otlp_headers: str = ""
    otel_exporter_timeout_ms: int = Field(default=5000, ge=500, le=60000)
    otel_metrics_enabled: bool = True
    otel_metrics_export_interval_ms: int = Field(default=30000, ge=1000, le=300000)
    otel_trace_sample_rate: float = Field(default=1.0, ge=0.0, le=1.0)
    langfuse_enabled: bool = False
    langfuse_public_key: str | None = None
    langfuse_secret_key: str | None = None
    langfuse_host: str = "https://cloud.langfuse.com"
    langfuse_tracing_environment: str | None = None
    observability_capture_ai_content: bool = False


@lru_cache
def get_settings() -> Settings:
    """Return cached Settings instance."""
    return Settings()

