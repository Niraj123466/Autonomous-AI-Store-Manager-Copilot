"""Unit tests for A.3 compatibility remediation before RLS."""

import json
import uuid
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.mock import MagicMock

import pytest
from fastapi import HTTPException

from app import cli
from app.core.config import Settings
from app.models.autonomous_execution import AutonomousExecutionJob
from app.services import auth_service
from app.services.autonomous_worker_service import AutonomousWorkerService
from app.services.mcp_config_sync_service import MCPConfigSyncService
from app.services.monitoring_service import MonitoringForbiddenError, MonitoringService


def test_scheduled_monitoring_sets_system_scheduler_context(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    org_id, store_id = uuid.uuid4(), uuid.uuid4()
    cfg = Settings(
        app_env="test",
        monitoring_schedule_token="sched-token-1234567890",
        monitoring_schedule_allowed_org_ids=str(org_id),
        monitoring_schedule_allowed_store_ids=str(store_id),
    )
    svc = MonitoringService(settings=cfg)
    set_ctx_mock = MagicMock()
    monkeypatch.setattr(
        "app.services.monitoring_service.security_context.set_security_context", set_ctx_mock
    )
    db: Any = MagicMock()
    db.scalar.return_value = SimpleNamespace(
        id=store_id, organization_id=org_id, is_active=True
    )
    monkeypatch.setattr(svc, "run_evaluation", lambda *a, **k: SimpleNamespace(id=uuid.uuid4()))

    svc.trigger_scheduled_run(
        db,
        organization_id=org_id,
        store_id=store_id,
        idempotency_key="sched-1",
        activities=None,
        ctx=None,
        schedule_token="sched-token-1234567890",
    )
    set_ctx_mock.assert_called_once_with(
        db,
        organization_id=org_id,
        store_id=store_id,
        actor_role="system_scheduler",
        scope_mode="store",
    )

    with pytest.raises(MonitoringForbiddenError):
        svc.trigger_scheduled_run(
            db,
            organization_id=uuid.uuid4(),
            store_id=store_id,
            idempotency_key="sched-2",
            activities=None,
            ctx=None,
            schedule_token="sched-token-1234567890",
        )


def test_worker_uses_security_ctx_claim_and_recovery(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    org_id, store_id, job_id = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    recover_mock = MagicMock(return_value=(1, 0, 0, 0))
    claim_mock = MagicMock(return_value=(job_id, org_id, store_id))
    set_ctx_mock = MagicMock()
    monkeypatch.setattr(
        "app.services.autonomous_worker_service.security_context.worker_recover_expired_leases",
        recover_mock,
    )
    monkeypatch.setattr(
        "app.services.autonomous_worker_service.security_context.worker_claim_next_job",
        claim_mock,
    )
    monkeypatch.setattr(
        "app.services.autonomous_worker_service.security_context.set_security_context",
        set_ctx_mock,
    )

    exec_svc = MagicMock()
    worker = AutonomousWorkerService(
        worker_id="w-test",
        execution_service=exec_svc,
        settings=Settings(app_env="test"),
    )
    db: Any = MagicMock()
    job_obj = AutonomousExecutionJob(
        id=job_id,
        organization_id=org_id,
        store_id=store_id,
        activity_code="AUT-11",
        lifecycle_stage="evaluation",
        status="evaluating",
        idempotency_key="k1",
        payload_json={},
    )
    db.get.return_value = job_obj

    res = worker.run_once(db, now=datetime.now(UTC), recover_leases=True)
    assert res is job_obj
    recover_mock.assert_called_once()
    claim_mock.assert_called_once()
    set_ctx_mock.assert_called_once_with(
        db,
        organization_id=org_id,
        store_id=store_id,
        actor_role="system_worker",
        scope_mode="store",
        actor_user_id=None,
        job_id=job_id,
    )
    exec_svc.process_claimed_job.assert_called_once()


def test_cli_routes_bootstrap_to_maintenance_and_sync_to_runtime(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    maint_engine = MagicMock()
    monkeypatch.setattr(cli, "create_db_engine", lambda *a, **k: maint_engine)
    monkeypatch.setattr(cli, "bootstrap_initial_admin", lambda db: None)
    assert cli.main(["bootstrap-admin"]) == 0
    maint_engine.dispose.assert_called_once()

    runtime_db = MagicMock()
    monkeypatch.setattr(cli, "SessionLocal", lambda: runtime_db)
    sync_svc = MagicMock()
    sync_svc.sync_from_file.return_value = SimpleNamespace(
        created=1, updated=0, unchanged=0, failed=0
    )
    monkeypatch.setattr(cli, "MCPConfigSyncService", lambda: sync_svc)
    assert cli.main(["sync-mcp-config"]) == 0
    runtime_db.commit.assert_called_once()


def test_mcp_startup_sync_establishes_per_entry_system_sync_context(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    org_id, store_id = uuid.uuid4(), uuid.uuid4()
    cfg_file = tmp_path / "mcp.json"
    cfg_file.write_text(
        json.dumps(
            {
                "servers": [
                    {
                        "organization_code": "org-1",
                        "store_code": "s-1",
                        "name": "srv-1",
                        "endpoint_url": "https://mcp.example.com/mcp",
                    }
                ]
            }
        ),
        encoding="utf-8",
    )

    monkeypatch.setattr(
        "app.services.mcp_config_sync_service.security_context.resolve_org_store_by_code",
        lambda *a, **k: (org_id, store_id),
    )
    set_ctx_mock = MagicMock()
    monkeypatch.setattr(
        "app.services.mcp_config_sync_service.security_context.set_security_context",
        set_ctx_mock,
    )
    server_repo = MagicMock()
    server_repo.get_by_config_key_in_scope.return_value = None
    server_repo.get_by_name_in_scope.return_value = None
    server_svc = MagicMock()
    monkeypatch.setattr(
        "app.services.mcp_config_sync_service.audit_service.record_event", MagicMock()
    )

    svc = MCPConfigSyncService(
        settings=Settings(app_env="test"),
        server_repo=server_repo,
        server_service=server_svc,
    )
    db: Any = MagicMock()
    res = svc.sync_from_file(db, config_path=str(cfg_file))
    assert res.created == 1
    set_ctx_mock.assert_called_once_with(
        db,
        organization_id=org_id,
        store_id=store_id,
        actor_role="system_sync",
        scope_mode="store",
    )
    db.commit.assert_called_once()


def test_preauth_failures_use_constrained_audit_helper(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    db: Any = MagicMock()
    preauth_mock = MagicMock()
    monkeypatch.setattr(
        auth_service.security_context, "record_preauth_security_event", preauth_mock
    )
    monkeypatch.setattr(auth_service.security_context, "authenticate_login", lambda *a, **k: None)
    monkeypatch.setattr(
        auth_service.security_context, "authenticate_refresh_token", lambda *a, **k: None
    )

    cfg = Settings(app_env="test", jwt_secret_key="test-secret-key-at-least-32-bytes-long")
    with pytest.raises(HTTPException):
        auth_service.login(db, email="unknown@example.com", password="pw", settings=cfg)
    with pytest.raises(HTTPException):
        auth_service.refresh(db, refresh_token="unknown-token", settings=cfg)

    assert preauth_mock.call_count == 2
    assert preauth_mock.call_args_list[0].kwargs["event_type"] == "auth.login_failed"
    assert preauth_mock.call_args_list[1].kwargs["event_type"] == "auth.refresh_failed"


def test_invalid_schedule_tokens_use_preauth_audit_without_unverified_tenant_ids(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.adapters.exceptions import AutonomousExecutionForbiddenError
    from app.api.v1.executions import trigger_scheduled_execution_scan
    from app.schemas.autonomous_execution import ScheduledExecutionRequest

    db: Any = MagicMock()
    preauth_mock = MagicMock()
    monkeypatch.setattr(
        "app.services.monitoring_service.security_context.record_preauth_security_event",
        preauth_mock,
    )
    monkeypatch.setattr(
        "app.api.v1.executions.security_context.record_preauth_security_event",
        preauth_mock,
    )

    mon_svc = MonitoringService(
        settings=Settings(app_env="test", monitoring_schedule_token="valid-mon-token")
    )
    with pytest.raises(MonitoringForbiddenError):
        mon_svc.trigger_scheduled_run(
            db,
            organization_id=uuid.uuid4(),
            store_id=uuid.uuid4(),
            idempotency_key="k-bad-mon",
            activities=None,
            ctx=None,
            schedule_token="wrong-token",
        )

    exec_req = ScheduledExecutionRequest(
        organization_id=uuid.uuid4(),
        store_id=uuid.uuid4(),
        idempotency_key="k-bad-exec",
    )
    with pytest.raises(AutonomousExecutionForbiddenError):
        trigger_scheduled_execution_scan(
            body=exec_req,
            db=db,
            x_execution_schedule_token="wrong-exec-token",
            credentials=None,
        )

    assert preauth_mock.call_count == 2
    for call in preauth_mock.call_args_list:
        assert call.kwargs["event_type"] == "auth.scheduled_token_denied"
        assert "organization_id" not in call.kwargs
        assert "store_id" not in call.kwargs
