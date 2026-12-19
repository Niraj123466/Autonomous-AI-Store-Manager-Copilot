"""Regression tests for QA Fix Batch 4 (SYS-BUG-003): secrets & Compose safety."""

from pathlib import Path

import pytest

from app.core.config import Settings

REPO_ROOT = Path(__file__).resolve().parents[3]
STRONG_JWT = "x" * 40
STRONG_MIG_URL = "postgresql+psycopg://migrator:S3cure-Mig-P@ss!@db.internal:5432/store_manager"
STRONG_RUN_URL = "postgresql+psycopg://runtime:S3cure-Run-P@ss!@db.internal:5432/store_manager"
STRONG_ANA_URL = "postgresql+psycopg://analytics:S3cure-Ana-P@ss!@db.internal:5432/store_manager"


def _prod_settings(**overrides: object) -> Settings:
    data: dict[str, object] = {
        "app_env": "production",
        "jwt_secret_key": STRONG_JWT,
        "migration_database_url": STRONG_MIG_URL,
        "database_url": STRONG_RUN_URL,
        "analytics_database_url": STRONG_ANA_URL,
    }
    data.update(overrides)
    return Settings(_env_file=None, **data)  # type: ignore[arg-type,call-arg]


def test_prod_rejects_default_placeholder_and_weak_jwt_secrets() -> None:
    """Tests 1-3: Production fails on missing, default, placeholder, or short JWT secret."""
    for bad_secret in (
        "",
        "short-secret",
        "dev-only-insecure-change-me-32-bytes-minimum",
        "CHANGE_ME_GENERATE_RANDOM_32_BYTE_SECRET_VALUE",
        "placeholder-secret-value-at-least-32-chars",
        "replace-with-real-random-key-32-bytes-min",
    ):
        cfg = _prod_settings(jwt_secret_key=bad_secret)
        with pytest.raises(ValueError, match="JWT_SECRET_KEY") as exc_info:
            cfg.validate_startup()
        if bad_secret:
            assert bad_secret not in str(exc_info.value)


def test_prod_accepts_valid_configuration() -> None:
    """Test 4: Valid production settings pass startup validation cleanly."""
    cfg = _prod_settings()
    cfg.validate_startup()


def test_development_defaults_remain_usable() -> None:
    """Test 5: Development configuration still works as documented."""
    cfg = Settings(_env_file=None, app_env="development")  # type: ignore[call-arg]
    cfg.validate_startup()


def test_prod_rejects_missing_analytics_and_default_db_passwords() -> None:
    """Test 6: Missing/default DB credentials fail safely without leaking passwords."""
    with pytest.raises(ValueError, match="ANALYTICS_DATABASE_URL"):
        _prod_settings(analytics_database_url=None).validate_startup()

    for bad_url in (
        "postgresql+psycopg://app_runtime:app_runtime@db:5432/store_manager",
        "postgresql+psycopg://app_runtime:app_runtime_local_dev@db:5432/store_manager",
        "postgresql+psycopg://app_runtime:CHANGE_ME_PASSWORD@db:5432/store_manager",
        "postgresql+psycopg://app_runtime@db:5432/store_manager",
    ):
        cfg = _prod_settings(database_url=bad_url)
        with pytest.raises(ValueError, match="DATABASE_URL") as exc_info:
            cfg.validate_startup()
        assert "app_runtime_local_dev" not in str(exc_info.value)
        assert "CHANGE_ME_PASSWORD" not in str(exc_info.value)


def test_docker_compose_has_no_hardcoded_fallback_credentials() -> None:
    """Tests 7-8: docker-compose.yml requires secrets and contains zero dev fallbacks."""
    compose = (REPO_ROOT / "docker-compose.yml").read_text(encoding="utf-8")
    for forbidden in (
        "postgres_local_dev",
        "app_runtime_local_dev",
        "analytics_readonly_local_dev",
        "dev-only-insecure-change-me-32-bytes-minimum",
    ):
        assert forbidden not in compose
    assert "${POSTGRES_PASSWORD:?" in compose
    assert "${APP_RUNTIME_PASSWORD:?" in compose
    assert "${ANALYTICS_READONLY_PASSWORD:?" in compose
    assert "${JWT_SECRET_KEY:?" in compose


def test_gitignore_and_env_example_safety() -> None:
    """Verify .env is ignored by Git and .env.example contains placeholders only."""
    gitignore = (REPO_ROOT / ".gitignore").read_text(encoding="utf-8")
    assert ".env" in gitignore
    assert "!.env.example" in gitignore

    env_example = (REPO_ROOT / ".env.example").read_text(encoding="utf-8")
    assert "CHANGE_ME_POSTGRES_PASSWORD" in env_example
    assert "CHANGE_ME_APP_RUNTIME_PASSWORD" in env_example
    assert "CHANGE_ME_ANALYTICS_READONLY_PASSWORD" in env_example
    assert "CHANGE_ME_GENERATE_RANDOM_32_BYTE_SECRET" in env_example

