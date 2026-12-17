"""Unit tests for Milestone A.2 security_context Python helpers."""

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any
from unittest.mock import MagicMock

from app.db.security_context import (
    authenticate_login,
    authenticate_refresh_token,
    authenticate_session,
    cleanup_stale_contexts,
    set_security_context,
)


def test_authenticate_login_maps_minimum_identity_without_credentials() -> None:
    uid, org_id, store_id = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    db: Any = MagicMock()
    db.execute.return_value.first.return_value = (uid, org_id, store_id, "Manager", True)

    res = authenticate_login(db, email="manager@example.com")
    assert res is not None
    assert res.user_id == uid
    assert res.organization_id == org_id
    assert res.store_id == store_id
    assert res.role == "Manager"
    assert res.is_active is True
    assert not hasattr(res, "password_hash")


def test_authenticate_login_returns_none_for_unknown_user() -> None:
    db: Any = MagicMock()
    db.execute.return_value.first.return_value = None
    assert authenticate_login(db, email="nobody@example.com") is None


def test_authenticate_session_maps_identity() -> None:
    uid, sid, org_id = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    exp = datetime.now(UTC) + timedelta(minutes=15)
    db: Any = MagicMock()
    db.execute.return_value.first.return_value = (uid, org_id, None, "Administrator", exp)

    res = authenticate_session(db, session_id=sid, user_id=uid)
    assert res is not None
    assert res.user_id == uid
    assert res.organization_id == org_id
    assert res.store_id is None
    assert res.role == "Administrator"
    assert res.session_expires_at == exp


def test_authenticate_refresh_token_maps_identity_without_hash() -> None:
    tid, sid, uid, org_id = uuid.uuid4(), uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    exp = datetime.now(UTC) + timedelta(days=7)
    db: Any = MagicMock()
    db.execute.return_value.first.return_value = (
        tid,
        sid,
        uid,
        org_id,
        None,
        "Administrator",
        True,
        exp,
        None,
        None,
        exp,
        None,
    )

    res = authenticate_refresh_token(db, token_hash="sha256_hash")
    assert res is not None
    assert res.token_id == tid
    assert res.session_id == sid
    assert res.user_id == uid
    assert not hasattr(res, "token_hash")
    assert not hasattr(res, "password_hash")


def test_set_security_context_passes_bound_parameters() -> None:
    org_id, store_id, uid = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    db: Any = MagicMock()
    set_security_context(
        db,
        organization_id=org_id,
        store_id=store_id,
        actor_role="Manager",
        scope_mode="store",
        actor_user_id=uid,
        job_id=None,
    )
    db.execute.assert_called_once()
    params = db.execute.call_args.args[1]
    assert params["organization_id"] == org_id
    assert params["store_id"] == store_id
    assert params["actor_role"] == "Manager"
    assert params["scope_mode"] == "store"
    assert params["actor_user_id"] == uid
    assert params["job_id"] is None


def test_cleanup_stale_contexts_returns_integer_count() -> None:
    db: Any = MagicMock()
    db.execute.return_value.scalar.return_value = 42
    assert cleanup_stale_contexts(db, batch_limit=500) == 42

