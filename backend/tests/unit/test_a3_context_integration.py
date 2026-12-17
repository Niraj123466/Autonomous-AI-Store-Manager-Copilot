"""Unit tests for Milestone A.3 auth, deps, and worker security_context integration."""

import uuid
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from typing import Any
from unittest.mock import MagicMock

import pytest
from fastapi import HTTPException
from fastapi.security import HTTPAuthorizationCredentials

from app.core.config import Settings
from app.core.deps import get_current_context
from app.core.security import create_access_token, hash_password
from app.db.security_context import (
    LoginBootstrapIdentity,
    RefreshBootstrapIdentity,
    SessionBootstrapIdentity,
)
from app.services import auth_service
from app.services.autonomous_worker_service import AutonomousWorkerService


def _settings() -> Settings:
    return Settings(
        app_env="test",
        jwt_secret_key="test-secret-key-at-least-32-bytes-long",
    )


def test_login_unknown_email_fails_without_setting_context(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    db: Any = MagicMock()
    monkeypatch.setattr(auth_service.security_context, "authenticate_login", lambda *a, **k: None)
    set_ctx_mock = MagicMock()
    monkeypatch.setattr(auth_service.security_context, "set_security_context", set_ctx_mock)
    monkeypatch.setattr(auth_service.audit_service, "record_event", MagicMock())

    with pytest.raises(HTTPException) as exc:
        auth_service.login(db, email="nobody@example.com", password="pw", settings=_settings())
    assert exc.value.status_code == 401
    set_ctx_mock.assert_not_called()


def test_login_inactive_user_rejected_without_setting_context(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    uid, org_id, store_id = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    db: Any = MagicMock()
    monkeypatch.setattr(
        auth_service.security_context,
        "authenticate_login",
        lambda *a, **k: LoginBootstrapIdentity(
            user_id=uid, organization_id=org_id, store_id=store_id, role="Manager", is_active=False
        ),
    )
    set_ctx_mock = MagicMock()
    monkeypatch.setattr(auth_service.security_context, "set_security_context", set_ctx_mock)
    monkeypatch.setattr(auth_service.audit_service, "record_event", MagicMock())

    with pytest.raises(HTTPException) as exc:
        auth_service.login(db, email="inactive@example.com", password="pw", settings=_settings())
    assert exc.value.status_code == 403
    set_ctx_mock.assert_not_called()


def test_login_invalid_password_never_authenticates(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    uid, org_id, store_id = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    db: Any = MagicMock()
    monkeypatch.setattr(
        auth_service.security_context,
        "authenticate_login",
        lambda *a, **k: LoginBootstrapIdentity(
            user_id=uid, organization_id=org_id, store_id=store_id, role="Manager", is_active=True
        ),
    )
    set_ctx_mock = MagicMock()
    monkeypatch.setattr(auth_service.security_context, "set_security_context", set_ctx_mock)
    monkeypatch.setattr(
        auth_service.user_repository,
        "get_user_by_id",
        lambda *a, **k: SimpleNamespace(
            id=uid,
            organization_id=org_id,
            store_id=store_id,
            role="Manager",
            password_hash=hash_password("CorrectPassword!123"),
        ),
    )
    monkeypatch.setattr(auth_service.audit_service, "record_event", MagicMock())

    with pytest.raises(HTTPException) as exc:
        auth_service.login(
            db, email="mgr@example.com", password="WrongPassword", settings=_settings()
        )
    assert exc.value.status_code == 401
    set_ctx_mock.assert_called_once()


def test_refresh_uses_lock_for_update_and_detects_replay(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    tid, sid, uid, org_id = uuid.uuid4(), uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    now = datetime.now(UTC)
    db: Any = MagicMock()
    monkeypatch.setattr(
        auth_service.security_context,
        "authenticate_refresh_token",
        lambda *a, **k: RefreshBootstrapIdentity(
            token_id=tid,
            session_id=sid,
            user_id=uid,
            organization_id=org_id,
            store_id=None,
            role="Administrator",
            is_active=True,
            token_expires_at=now + timedelta(days=1),
            token_used_at=now - timedelta(seconds=5),
            token_revoked_at=None,
            session_expires_at=now + timedelta(days=1),
            session_revoked_at=None,
        ),
    )
    monkeypatch.setattr(auth_service.security_context, "set_security_context", MagicMock())
    get_ctx_mock = MagicMock(
        return_value=(
            SimpleNamespace(id=tid, used_at=now - timedelta(seconds=5), revoked_at=None),
            SimpleNamespace(id=sid, revoked_at=None, expires_at=now + timedelta(days=1)),
            SimpleNamespace(
                id=uid, organization_id=org_id, store_id=None, role="Administrator", is_active=True
            ),
        )
    )
    monkeypatch.setattr(auth_service.session_repository, "get_refresh_token_context", get_ctx_mock)
    revoke_mock = MagicMock()
    monkeypatch.setattr(
        auth_service.session_repository, "revoke_session_and_tokens", revoke_mock
    )
    monkeypatch.setattr(auth_service.audit_service, "record_event", MagicMock())

    with pytest.raises(HTTPException) as exc:
        auth_service.refresh(db, refresh_token="replayed-token", settings=_settings())
    assert exc.value.status_code == 401
    assert get_ctx_mock.call_args.kwargs["lock_for_update"] is True
    revoke_mock.assert_called_once()


def test_get_current_context_establishes_db_verified_context(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    uid, sid, org_id, store_id = uuid.uuid4(), uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    cfg = _settings()
    token = create_access_token(
        user_id=uid,
        session_id=sid,
        role="Manager",
        organization_id=org_id,
        store_id=store_id,
        settings=cfg,
    )
    monkeypatch.setattr(
        "app.core.deps.decode_access_token",
        lambda t: {"sub": str(uid), "sid": str(sid)},
    )
    monkeypatch.setattr(
        "app.core.deps.security_context.authenticate_session",
        lambda *a, **k: SessionBootstrapIdentity(
            user_id=uid,
            organization_id=org_id,
            store_id=store_id,
            role="Manager",
            session_expires_at=datetime.now(UTC) + timedelta(minutes=15),
        ),
    )
    set_ctx_mock = MagicMock()
    monkeypatch.setattr("app.core.deps.security_context.set_security_context", set_ctx_mock)

    db: Any = MagicMock()
    sess_obj = SimpleNamespace(
        id=sid, revoked_at=None, expires_at=datetime.now(UTC) + timedelta(minutes=15)
    )
    user_obj = SimpleNamespace(
        id=uid, organization_id=org_id, store_id=store_id, role="Manager", is_active=True
    )
    db.execute.return_value.first.return_value = (sess_obj, user_obj)

    creds = HTTPAuthorizationCredentials(scheme="Bearer", credentials=token)
    ctx = get_current_context(credentials=creds, db=db)
    assert ctx.user_id == uid
    set_ctx_mock.assert_called_once_with(
        db,
        organization_id=org_id,
        store_id=store_id,
        actor_role="Manager",
        scope_mode="store",
        actor_user_id=uid,
    )


def test_worker_run_once_sets_system_worker_context_and_rolls_back_on_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    org_id, store_id, job_id = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    claimed_job = SimpleNamespace(id=job_id, organization_id=org_id, store_id=store_id)
    monkeypatch.setattr(
        "app.services.autonomous_worker_service.security_context.worker_claim_next_job",
        lambda *a, **k: (job_id, org_id, store_id),
    )
    exec_svc = MagicMock()
    exec_svc.process_claimed_job.side_effect = RuntimeError("boom")
    set_ctx_mock = MagicMock()
    monkeypatch.setattr(
        "app.services.autonomous_worker_service.security_context.set_security_context",
        set_ctx_mock,
    )

    worker = AutonomousWorkerService(
        worker_id="w1", execution_service=exec_svc, settings=_settings()
    )
    db: Any = MagicMock()
    db.get.return_value = claimed_job
    with pytest.raises(RuntimeError, match="boom"):
        worker.run_once(db, recover_leases=False)

    set_ctx_mock.assert_called_once_with(
        db,
        organization_id=org_id,
        store_id=store_id,
        actor_role="system_worker",
        scope_mode="store",
        actor_user_id=None,
        job_id=job_id,
    )
    db.rollback.assert_called_once()
