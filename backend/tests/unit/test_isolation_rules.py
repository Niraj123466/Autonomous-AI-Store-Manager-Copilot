"""Unit tests for shared-store vs. manager-private isolation rules."""

import uuid
from datetime import UTC, datetime, timedelta

from app.api.v1.users import can_access_user_preferences
from app.core.deps import AuthenticatedContext
from app.models.session import UserSession
from app.models.user import User


def _make_context(*, role: str, store_id: uuid.UUID | None) -> AuthenticatedContext:
    org_id = uuid.uuid4()
    user = User(
        id=uuid.uuid4(),
        organization_id=org_id,
        store_id=store_id,
        email=f"{role.lower()}@example.com",
        full_name=role,
        password_hash="hash",
        role=role,
        is_active=True,
    )
    session = UserSession(
        id=uuid.uuid4(),
        user_id=user.id,
        expires_at=datetime.now(UTC) + timedelta(days=1),
    )
    return AuthenticatedContext(user=user, session=session)


def test_manager_can_access_own_preferences_only() -> None:
    store_id = uuid.uuid4()
    manager_ctx = _make_context(role="Manager", store_id=store_id)
    other_manager_id = uuid.uuid4()

    assert can_access_user_preferences(ctx=manager_ctx, target_user_id=manager_ctx.user_id) is True
    assert can_access_user_preferences(ctx=manager_ctx, target_user_id=other_manager_id) is False


def test_administrator_can_access_manager_preferences_for_oversight() -> None:
    admin_ctx = _make_context(role="Administrator", store_id=None)
    any_manager_id = uuid.uuid4()
    assert can_access_user_preferences(ctx=admin_ctx, target_user_id=any_manager_id) is True

