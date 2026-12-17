"""Integration tests for Milestone A.1 non-superuser test fixtures and compatibility."""

from sqlalchemy import text
from sqlalchemy.orm import Session


def test_runtime_db_session_is_non_superuser_and_cleans_up(
    runtime_db_session: Session,
) -> None:
    row = runtime_db_session.execute(
        text(
            "SELECT current_user, rolsuper, rolbypassrls "
            "FROM pg_roles WHERE rolname = current_user"
        )
    ).one()
    assert row[1] is False
    assert row[2] is False
    assert runtime_db_session.execute(text("SELECT 1")).scalar() == 1


def test_analytics_db_session_is_isolated_from_app_runtime(
    analytics_db_session: Session,
) -> None:
    row = analytics_db_session.execute(
        text(
            "SELECT current_user, rolsuper, rolbypassrls, "
            "CASE WHEN EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'app_runtime') "
            "THEN pg_has_role(current_user, 'app_runtime', 'MEMBER') ELSE false END "
            "FROM pg_roles WHERE rolname = current_user"
        )
    ).one()
    assert row[1] is False
    assert row[2] is False
    assert row[3] is False
    assert analytics_db_session.execute(text("SELECT 1")).scalar() == 1


def test_legacy_db_session_remains_backward_compatible(db_session: Session) -> None:
    assert db_session.execute(text("SELECT 1")).scalar() == 1
