"""Unit tests for LLMProvider, GeminiLLMProvider, and MockLLMProvider (T012, T016)."""

from types import SimpleNamespace
from typing import Any

import pytest
from google.genai import errors as genai_errors
from pydantic import BaseModel

from app.adapters.exceptions import LLMProviderError
from app.adapters.llm import (
    GeminiLLMProvider,
    LLMMessage,
    LLMToolCall,
    LLMToolDefinition,
    LLMToolResult,
    MockLLMProvider,
)


class _IntentOut(BaseModel):
    intent: str
    confidence: float


class _FakeModels:
    def __init__(self, outcomes: list[Any]) -> None:
        self._outcomes = list(outcomes)
        self.call_count = 0

    def generate_content(self, **_kwargs: Any) -> Any:
        self.call_count += 1
        item = self._outcomes.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


class _FakeClient:
    def __init__(self, outcomes: list[Any]) -> None:
        self.models = _FakeModels(outcomes)


def test_mock_llm_provider_deterministic() -> None:
    """Verify MockLLMProvider returns queued structured and tool responses."""
    mock = MockLLMProvider(
        structured_responses=[_IntentOut(intent="analysis", confidence=0.95)],
        tool_responses=[
            LLMToolResult(
                text="",
                tool_calls=[LLMToolCall(name="sim.pos.summary", arguments={"days": 7})],
            )
        ],
    )
    res = mock.generate_structured(
        [LLMMessage(role="user", content="Compare sales")],
        _IntentOut,
        system_instruction="sys",
    )
    assert isinstance(res.parsed, _IntentOut)
    assert res.parsed.intent == "analysis"

    tool_res = mock.generate_with_tools(
        [LLMMessage(role="user", content="Compare sales")],
        [LLMToolDefinition(name="sim.pos.summary", description="POS", parameters_schema={})],
        system_instruction="sys",
    )
    assert len(tool_res.tool_calls) == 1
    assert tool_res.tool_calls[0].name == "sim.pos.summary"


def test_gemini_missing_api_key_raises_without_leaking_secret() -> None:
    """Verify GeminiLLMProvider fails safely when API key is missing."""
    provider = GeminiLLMProvider(api_key=None)
    with pytest.raises(LLMProviderError) as exc_info:
        provider.generate_structured(
            [LLMMessage(role="user", content="Hi")],
            _IntentOut,
            system_instruction="sys",
        )
    assert exc_info.value.status_code == 502
    assert "not configured" in exc_info.value.message.lower()


def test_gemini_structured_retry_and_malformed_json_handling() -> None:
    """Verify transient 503 retry succeeds and malformed JSON raises LLMProviderError."""
    transient_err = genai_errors.APIError(503, {"error": {"message": "unavailable"}})
    ok_resp = SimpleNamespace(
        text='{"intent": "information_retrieval", "confidence": 0.9}',
        usage_metadata=SimpleNamespace(prompt_token_count=12, candidates_token_count=8),
    )
    provider = GeminiLLMProvider(
        api_key="test-key",
        client=_FakeClient([transient_err, ok_resp]),
    )
    res = provider.generate_structured(
        [LLMMessage(role="user", content="Yesterday sales?")],
        _IntentOut,
        system_instruction="sys",
    )
    assert isinstance(res.parsed, _IntentOut)
    assert res.parsed.intent == "information_retrieval"
    assert res.usage.input_tokens == 12

    bad_provider = GeminiLLMProvider(
        api_key="test-key",
        client=_FakeClient([SimpleNamespace(text="not-json")]),
    )
    with pytest.raises(LLMProviderError, match="malformed"):
        bad_provider.generate_structured(
            [LLMMessage(role="user", content="Hi")],
            _IntentOut,
            system_instruction="sys",
        )


def test_gemini_timeout_and_tool_call_extraction() -> None:
    """Verify timeout maps to 504 LLMProviderError and function_calls are extracted."""
    timeout_provider = GeminiLLMProvider(
        api_key="test-key",
        max_retries=0,
        client=_FakeClient([TimeoutError("timed out")]),
    )
    with pytest.raises(LLMProviderError) as exc_info:
        timeout_provider.generate_with_tools(
            [LLMMessage(role="user", content="Check stock")],
            [],
            system_instruction="sys",
        )
    assert exc_info.value.status_code == 504

    tool_resp = SimpleNamespace(
        text="",
        function_calls=[SimpleNamespace(name="sim.wms.list_inventory", args={"sku": "SKU-01"})],
        usage_metadata=None,
    )
    tool_provider = GeminiLLMProvider(api_key="test-key", client=_FakeClient([tool_resp]))
    result = tool_provider.generate_with_tools(
        [LLMMessage(role="user", content="Check stock")],
        [
            LLMToolDefinition(
                name="sim.wms.list_inventory",
                description="List inventory",
                parameters_schema={"type": "object"},
            )
        ],
        system_instruction="sys",
    )
    assert len(result.tool_calls) == 1
    assert result.tool_calls[0].arguments == {"sku": "SKU-01"}


def test_gemini_structured_output_uses_response_json_schema_for_dict_fields() -> None:
    """Verify dict[str, Any] models use response_json_schema cleanly."""

    class _DraftWithDict(BaseModel):
        tool_name: str
        arguments: dict[str, Any]

    captured_configs: list[Any] = []

    class _CaptureModels:
        def generate_content(self, *, model: str, contents: Any, config: Any) -> Any:
            captured_configs.append(config)
            return SimpleNamespace(
                text='{"tool_name": "desk.create_task", "arguments": {"priority": "high"}}',
                usage_metadata=None,
            )

    provider = GeminiLLMProvider(
        api_key="test-key",
        client=SimpleNamespace(models=_CaptureModels()),
    )
    res = provider.generate_structured(
        [LLMMessage(role="user", content="Create a task")],
        _DraftWithDict,
        system_instruction="sys",
    )
    assert isinstance(res.parsed, _DraftWithDict)
    assert res.parsed.arguments == {"priority": "high"}
    assert captured_configs[0].response_json_schema is not None
    assert captured_configs[0].response_schema is None


def test_gemini_429_retry_respects_delay_cap_and_bounds(monkeypatch: pytest.MonkeyPatch) -> None:
    """Verify HTTP 429 retries at most twice, honors retryDelay capped at 10s, no 400 retry."""
    sleeps: list[float] = []
    monkeypatch.setattr("app.adapters.llm.gemini.time.sleep", lambda s: sleeps.append(s))

    err_429_hint = genai_errors.APIError(
        429, {"error": {"message": "Rate limited. Please retry in 45s."}}
    )
    ok_resp = SimpleNamespace(
        text='{"intent": "analysis", "confidence": 0.9}',
        usage_metadata=SimpleNamespace(prompt_token_count=5, candidates_token_count=5),
    )
    fake = _FakeClient([err_429_hint, ok_resp])
    provider = GeminiLLMProvider(api_key="test-key", max_retries=5, client=fake)
    res = provider.generate_structured(
        [LLMMessage(role="user", content="Compare sales")],
        _IntentOut,
        system_instruction="sys",
    )
    assert res.parsed.intent == "analysis"
    assert fake.models.call_count == 2
    assert sleeps == [10.0]  # Capped at _MAX_RATE_LIMIT_DELAY_SECONDS

    # Non-retryable 400 fails immediately without sleeping or retrying
    sleeps.clear()
    err_400 = genai_errors.APIError(400, {"error": {"message": "bad request"}})
    fake_400 = _FakeClient([err_400])
    p_400 = GeminiLLMProvider(api_key="test-key", max_retries=2, client=fake_400)
    with pytest.raises(LLMProviderError):
        p_400.generate_structured(
            [LLMMessage(role="user", content="Hi")],
            _IntentOut,
            system_instruction="sys",
        )
    assert fake_400.models.call_count == 1
    assert sleeps == []

    # Exhausted 429 retries stop strictly at max 2 retries (3 total calls)
    sleeps.clear()
    err_429 = genai_errors.APIError(429, {"error": {"message": "quota exceeded"}})
    fake_exhaust = _FakeClient([err_429, err_429, err_429, ok_resp])
    p_exhaust = GeminiLLMProvider(api_key="test-key", max_retries=2, client=fake_exhaust)
    with pytest.raises(LLMProviderError):
        p_exhaust.generate_structured(
            [LLMMessage(role="user", content="Hi")],
            _IntentOut,
            system_instruction="sys",
        )
    assert fake_exhaust.models.call_count == 3
    assert sleeps == [2.0, 4.0]

