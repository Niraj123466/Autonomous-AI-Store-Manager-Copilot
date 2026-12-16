"""Unit tests for Feature 004 setup, configuration defaults, and copilot exceptions (T001-T003)."""

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.adapters.exceptions import (
    CopilotConflictError,
    CopilotError,
    CopilotForbiddenError,
    CopilotNotFoundError,
    CopilotValidationError,
    HApprovalConflictError,
    LLMProviderError,
    SimulatedSystemError,
)
from app.core.config import Settings
from app.main import create_app


def test_copilot_dependencies_importable() -> None:
    """Verify langgraph and google-genai packages installed in T001 are importable."""
    from google import genai
    from langgraph.graph import StateGraph

    assert StateGraph is not None
    assert genai is not None


def test_copilot_settings_defaults_and_bounds() -> None:
    """Verify Feature 004 fallback/bootstrap defaults and positive validation bounds (T002)."""
    settings = Settings(_env_file=None)
    assert settings.gemini_api_key is None
    assert settings.gemini_model == "gemini-3.5-flash-lite"
    assert settings.llm_timeout_seconds == 30.0
    assert settings.conversation_retention_days == 30
    assert settings.action_proposal_ttl_minutes == 15
    assert settings.h_approval_ttl_minutes == 1440

    with pytest.raises(ValidationError):
        Settings(_env_file=None, llm_timeout_seconds=0.0)
    with pytest.raises(ValidationError):
        Settings(_env_file=None, conversation_retention_days=0)
    with pytest.raises(ValidationError):
        Settings(_env_file=None, action_proposal_ttl_minutes=0)
    with pytest.raises(ValidationError):
        Settings(_env_file=None, h_approval_ttl_minutes=0)


def test_copilot_exception_hierarchy_attributes() -> None:
    """Verify CopilotError subclasses map to expected HTTP status codes and error codes (T003)."""
    assert issubclass(CopilotError, SimulatedSystemError)

    cases: list[tuple[CopilotError, int, str]] = [
        (CopilotNotFoundError(), 404, "COPILOT_NOT_FOUND"),
        (CopilotForbiddenError(), 403, "AUTHZ_FORBIDDEN"),
        (CopilotConflictError("Proposal expired."), 409, "COPILOT_PROPOSAL_STATE_CONFLICT"),
        (HApprovalConflictError("Already decided."), 409, "H_APPROVAL_STATE_CONFLICT"),
        (CopilotValidationError("Invalid input."), 422, "VALIDATION_ERROR"),
        (LLMProviderError(), 502, "COPILOT_LLM_UNAVAILABLE"),
    ]
    for exc, expected_status, expected_code in cases:
        assert exc.status_code == expected_status
        assert exc.code == expected_code


def test_fastapi_handles_copilot_errors_with_structured_envelope() -> None:
    """Verify FastAPI global handler serializes CopilotError into standard error JSON (T003)."""
    app = create_app()

    @app.get("/_test/copilot-error")
    def _raise_copilot_error() -> None:
        raise CopilotConflictError("Proposal already executed.", code="COPILOT_PROPOSAL_EXPIRED")

    client = TestClient(app, raise_server_exceptions=False)
    response = client.get("/_test/copilot-error")
    assert response.status_code == 409
    body = response.json()
    assert body["error"]["code"] == "COPILOT_PROPOSAL_EXPIRED"
    assert body["error"]["message"] == "Proposal already executed."

