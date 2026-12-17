"""Unit tests for Milestone A.1 database role configuration and fixture guards."""

import sys
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock

import pytest
from pydantic import ValidationError

from app.core.config import Settings

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from conftest import _assert_safe_test_target, assert_non_superuser_role  # noqa: E402


def test_settings_accepts_distinct_runtime_and_analytics_urls() -> None:
    settings = Settings(
        migration_database_url="postgresql+psycopg://postgres:mig_pw@localhost:5432/store_manager",
        database_url="postgresql+psycopg://app_runtime:run_pw@localhost:5432/store_manager",
        analytics_database_url="postgresql+psycopg://analytics_readonly:ana_pw@localhost:5432/store_manager",
    )
    assert settings.require_analytics_database_url().startswith("postgresql+psycopg://")


def test_settings_rejects_malformed_database_url_without_leaking_secret() -> None:
    secret = "SuperSecretPassword123!"
    with pytest.raises(ValidationError) as exc_info:
        Settings(database_url=f"mysql+pymysql://app_runtime:{secret}@localhost:5432/store_manager")
    assert secret not in str(exc_info.value)


def test_settings_rejects_analytics_reusing_runtime_or_migration_role() -> None:
    with pytest.raises(ValidationError) as exc_runtime:
        Settings(
            database_url="postgresql+psycopg://app_runtime:pw1@localhost:5432/store_manager",
            analytics_database_url="postgresql+psycopg://app_runtime:pw2@localhost:5432/store_manager",
        )
    assert "pw1" not in str(exc_runtime.value)
    assert "pw2" not in str(exc_runtime.value)

    with pytest.raises(ValidationError) as exc_mig:
        Settings(
            migration_database_url="postgresql+psycopg://postgres:migpw@localhost:5432/store_manager",
            analytics_database_url="postgresql+psycopg://postgres:anapw@localhost:5432/store_manager",
        )
    assert "migpw" not in str(exc_mig.value)
    assert "anapw" not in str(exc_mig.value)


def test_missing_analytics_url_fails_closed_without_fallback() -> None:
    settings = Settings(
        database_url="postgresql+psycopg://app_runtime:run_pw@localhost:5432/store_manager",
        analytics_database_url=None,
    )
    with pytest.raises(ValueError, match="ANALYTICS_DATABASE_URL is required") as exc_info:
        settings.require_analytics_database_url()
    assert "run_pw" not in str(exc_info.value)


def _mock_role_session(
    *,
    role_name: str,
    is_super: bool,
    is_bypassrls: bool,
    member_of_app_runtime: bool = False,
) -> MagicMock:
    session = MagicMock()
    first_res = MagicMock()
    first_res.first.return_value = (role_name, is_super, is_bypassrls)
    second_res = MagicMock()
    second_res.scalar.return_value = member_of_app_runtime
    session.execute.side_effect = [first_res, second_res]
    return session


def test_assert_non_superuser_role_rejects_superuser_and_bypassrls() -> None:
    super_sess: Any = _mock_role_session(
        role_name="postgres", is_super=True, is_bypassrls=False
    )
    with pytest.raises(PermissionError, match="must not be a PostgreSQL superuser"):
        assert_non_superuser_role(super_sess)

    bypass_sess: Any = _mock_role_session(
        role_name="custom_admin", is_super=False, is_bypassrls=True
    )
    with pytest.raises(PermissionError, match="NOBYPASSRLS"):
        assert_non_superuser_role(bypass_sess)


def test_assert_non_superuser_role_rejects_analytics_membership_in_app_runtime() -> None:
    analytics_bad: Any = _mock_role_session(
        role_name="analytics_readonly",
        is_super=False,
        is_bypassrls=False,
        member_of_app_runtime=True,
    )
    with pytest.raises(PermissionError, match="must not be a member of app_runtime"):
        assert_non_superuser_role(analytics_bad, forbid_app_runtime_membership=True)

    analytics_as_runtime: Any = _mock_role_session(
        role_name="app_runtime",
        is_super=False,
        is_bypassrls=False,
        member_of_app_runtime=False,
    )
    with pytest.raises(PermissionError, match="must not be app_runtime"):
        assert_non_superuser_role(analytics_as_runtime, forbid_app_runtime_membership=True)


def test_assert_non_superuser_role_accepts_valid_isolated_roles() -> None:
    runtime_ok: Any = _mock_role_session(
        role_name="app_runtime", is_super=False, is_bypassrls=False
    )
    assert assert_non_superuser_role(runtime_ok) == "app_runtime"

    analytics_ok: Any = _mock_role_session(
        role_name="analytics_readonly",
        is_super=False,
        is_bypassrls=False,
        member_of_app_runtime=False,
    )
    assert (
        assert_non_superuser_role(analytics_ok, forbid_app_runtime_membership=True)
        == "analytics_readonly"
    )


def test_assert_safe_test_target_rejects_production_and_bad_url(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("APP_ENV", "production")
    with pytest.raises(RuntimeError, match="APP_ENV=production"):
        _assert_safe_test_target(
            "postgresql+psycopg://app_runtime:pw@localhost:5432/store_manager_test",
            env_var_name="TEST_RUNTIME_DATABASE_URL",
        )

    monkeypatch.setenv("APP_ENV", "test")
    secret = "TestSecret999!"
    with pytest.raises(ValueError) as exc_info:
        _assert_safe_test_target(
            f"sqlite:///tmp/{secret}.db",
            env_var_name="TEST_RUNTIME_DATABASE_URL",
        )
    assert secret not in str(exc_info.value)

    with pytest.raises(RuntimeError, match="local PostgreSQL host"):
        _assert_safe_test_target(
            "postgresql+psycopg://app_runtime:pw@prod-db.internal:5432/store_manager_test",
            env_var_name="TEST_RUNTIME_DATABASE_URL",
        )

    with pytest.raises(RuntimeError, match="designated '\\*test\\*' database"):
        _assert_safe_test_target(
            "postgresql+psycopg://app_runtime:pw@localhost:5432/store_manager",
            env_var_name="TEST_RUNTIME_DATABASE_URL",
        )
