"""Google Gemini adapter implementing LLMProvider via google-genai (T012)."""

import logging
import re
import time
from typing import Any, TypeVar

from google import genai
from google.genai import errors as genai_errors
from google.genai import types
from pydantic import BaseModel, ValidationError

from app.adapters.exceptions import LLMProviderError, LLMStructuredValidationError
from app.adapters.llm.base import (
    LLMMessage,
    LLMProvider,
    LLMStructuredResult,
    LLMToolCall,
    LLMToolDefinition,
    LLMToolResult,
    LLMUsage,
)
from app.observability.langfuse_client import observe_operation
from app.observability.telemetry import get_metrics

logger = logging.getLogger(__name__)
TModel = TypeVar("TModel", bound=BaseModel)

_TRANSIENT_STATUS_CODES = frozenset({429, 500, 502, 503, 504})
_MAX_RATE_LIMIT_DELAY_SECONDS = 10.0
_GEMINI_COMPLEX_SCHEMA_KEYS = frozenset(
    {"maxLength", "minLength", "maxItems", "minItems", "minimum", "maximum", "pattern"}
)


def _simplify_schema_for_gemini(node: Any) -> Any:
    """Strip regex/length/bounds keywords that blow up Gemini's serving state limit.

    All constraints remain strictly enforced locally by Pydantic `model_validate_json()`.
    """
    if isinstance(node, dict):
        return {
            k: _simplify_schema_for_gemini(v)
            for k, v in node.items()
            if k not in _GEMINI_COMPLEX_SCHEMA_KEYS
        }
    if isinstance(node, list):
        return [_simplify_schema_for_gemini(item) for item in node]
    return node
_RETRY_DELAY_RE = re.compile(r"(\d+(?:\.\d+)?)\s*s\b", re.IGNORECASE)


def _extract_retry_delay_seconds(exc: Any, *, attempt: int, status_code: Any) -> float:
    """Compute bounded retry delay, honoring Retry-After / retryDelay on HTTP 429."""
    if status_code != 429:
        return 0.2 * (attempt + 1)

    # Check HTTP response Retry-After header when available
    resp = getattr(exc, "response", None)
    headers = getattr(resp, "headers", None)
    if headers is not None:
        raw_after = headers.get("retry-after") or headers.get("Retry-After")
        if raw_after is not None:
            try:
                parsed = float(str(raw_after).strip())
                if parsed > 0:
                    return min(parsed, _MAX_RATE_LIMIT_DELAY_SECONDS)
            except ValueError:
                pass

    # Check Gemini error details/message for retryDelay (e.g. "retryDelay": "4s")
    raw_msg = str(getattr(exc, "message", "") or exc)
    if "retry" in raw_msg.lower():
        m = _RETRY_DELAY_RE.search(raw_msg)
        if m:
            try:
                parsed = float(m.group(1))
                if parsed > 0:
                    return min(parsed, _MAX_RATE_LIMIT_DELAY_SECONDS)
            except ValueError:
                pass

    # Bounded exponential backoff for 429 without explicit provider hint
    return float(min(2.0 * (2**attempt), _MAX_RATE_LIMIT_DELAY_SECONDS))


def _record_llm_metrics(
    *,
    provider: str,
    model: str,
    operation: str,
    duration_ms: float,
    usage: LLMUsage | None = None,
    error_type: str | None = None,
) -> None:
    metrics = get_metrics()
    if metrics is None:
        return
    try:
        attrs = {
            "llm.provider": provider,
            "llm.model": model,
            "llm.operation": operation,
        }
        metrics.llm_requests_total.add(1, attrs)
        metrics.llm_request_duration_ms.record(duration_ms, attrs)
        if usage is not None:
            if usage.input_tokens > 0:
                metrics.llm_tokens_total.add(usage.input_tokens, {**attrs, "token.type": "input"})
            if usage.output_tokens > 0:
                metrics.llm_tokens_total.add(usage.output_tokens, {**attrs, "token.type": "output"})
        if error_type is not None:
            metrics.llm_errors_total.add(1, {**attrs, "error.type": error_type})
    except Exception:
        pass


class GeminiLLMProvider(LLMProvider):
    """Google Gemini LLMProvider adapter with bounded timeouts and transient retries."""

    def __init__(
        self,
        *,
        api_key: str | None,
        model: str = "gemini-3.5-flash-lite",
        timeout_seconds: float = 30.0,
        max_retries: int = 2,
        client: Any | None = None,
    ) -> None:
        self._api_key = api_key
        self._model = model
        self._timeout_seconds = timeout_seconds
        self._max_retries = max(0, min(max_retries, 2))
        self._client = client

    def _get_client(self, timeout_seconds: float | None) -> Any:
        if self._client is not None:
            return self._client
        if not self._api_key or not self._api_key.strip():
            raise LLMProviderError(
                "Gemini API key is not configured.",
                code="COPILOT_LLM_UNAVAILABLE",
                status_code=502,
            )
        effective_timeout = timeout_seconds or self._timeout_seconds
        return genai.Client(
            api_key=self._api_key,
            http_options=types.HttpOptions(timeout=max(1000, int(effective_timeout * 1000))),
        )

    @staticmethod
    def _to_contents(messages: list[LLMMessage]) -> list[types.Content]:
        contents: list[types.Content] = []
        for msg in messages:
            role = "model" if msg.role == "assistant" else "user"
            part = types.Part.from_text(text=msg.content)
            contents.append(types.Content(role=role, parts=[part]))
        return contents

    @staticmethod
    def _extract_usage(response: Any) -> LLMUsage:
        meta = getattr(response, "usage_metadata", None)
        if meta is None:
            return LLMUsage()
        return LLMUsage(
            input_tokens=int(getattr(meta, "prompt_token_count", 0) or 0),
            output_tokens=int(getattr(meta, "candidates_token_count", 0) or 0),
        )

    def _call_with_retries(
        self,
        *,
        contents: list[types.Content],
        config: types.GenerateContentConfig,
        timeout_seconds: float | None,
    ) -> Any:
        client = self._get_client(timeout_seconds)
        attempts = self._max_retries + 1
        for attempt in range(attempts):
            try:
                return client.models.generate_content(
                    model=self._model,
                    contents=contents,
                    config=config,
                )
            except genai_errors.APIError as exc:
                status_code = getattr(exc, "code", None)
                if status_code in _TRANSIENT_STATUS_CODES and attempt + 1 < attempts:
                    delay = _extract_retry_delay_seconds(
                        exc, attempt=attempt, status_code=status_code
                    )
                    time.sleep(delay)
                    continue
                raise LLMProviderError(
                    "Gemini API request failed.",
                    code="COPILOT_LLM_UNAVAILABLE",
                    status_code=504 if status_code == 504 else 502,
                ) from exc
            except TimeoutError as exc:
                if attempt + 1 < attempts:
                    time.sleep(0.2 * (attempt + 1))
                    continue
                raise LLMProviderError(
                    "Gemini API request timed out.",
                    code="COPILOT_LLM_UNAVAILABLE",
                    status_code=504,
                ) from exc
            except Exception as exc:
                raise LLMProviderError(
                    "Unexpected error communicating with Gemini provider.",
                    code="COPILOT_LLM_UNAVAILABLE",
                    status_code=502,
                ) from exc
        raise LLMProviderError("Gemini API request exhausted retries.", status_code=502)

    def generate_structured(
        self,
        messages: list[LLMMessage],
        response_schema: type[TModel],
        *,
        system_instruction: str,
        timeout_seconds: float | None = None,
    ) -> LLMStructuredResult:
        config = types.GenerateContentConfig(
            system_instruction=system_instruction,
            response_mime_type="application/json",
            response_json_schema=_simplify_schema_for_gemini(response_schema.model_json_schema()),
            temperature=0.1,
        )
        start = time.perf_counter()
        with observe_operation(
            "llm.gemini.generate_structured",
            as_type="generation",
            input_data={"message_count": len(messages), "schema": response_schema.__name__},
            metadata={"provider": "gemini", "operation": "generate_structured"},
            model=self._model,
        ) as obs:
            try:
                response = self._call_with_retries(
                    contents=self._to_contents(messages),
                    config=config,
                    timeout_seconds=timeout_seconds,
                )
                raw_text = str(getattr(response, "text", "") or "")
                try:
                    parsed = response_schema.model_validate_json(raw_text)
                except ValidationError as exc:
                    err_parts = [
                        (
                            f"{'.'.join(str(p) for p in err.get('loc', ()))}: "
                            f"{err.get('msg', 'invalid')}"
                        )
                        for err in exc.errors(include_input=False)[:5]
                    ]
                    summary = "; ".join(err_parts)[:400] or "Schema validation failed."
                    raise LLMStructuredValidationError(
                        "Gemini returned structured output that failed schema validation.",
                        validation_summary=summary,
                    ) from exc

                usage = self._extract_usage(response)
                obs.update(
                    output=raw_text,
                    model=self._model,
                    usage_details={
                        "input": usage.input_tokens,
                        "output": usage.output_tokens,
                    },
                    metadata={"status": "success"},
                )
                _record_llm_metrics(
                    provider="gemini",
                    model=self._model,
                    operation="generate_structured",
                    duration_ms=(time.perf_counter() - start) * 1000.0,
                    usage=usage,
                )
                return LLMStructuredResult(
                    parsed=parsed,
                    raw_text=raw_text,
                    model=self._model,
                    usage=usage,
                )
            except Exception as exc:
                _record_llm_metrics(
                    provider="gemini",
                    model=self._model,
                    operation="generate_structured",
                    duration_ms=(time.perf_counter() - start) * 1000.0,
                    error_type=type(exc).__name__,
                )
                raise

    def generate_with_tools(
        self,
        messages: list[LLMMessage],
        tools: list[LLMToolDefinition],
        *,
        system_instruction: str,
        timeout_seconds: float | None = None,
    ) -> LLMToolResult:
        tool_decls: types.ToolListUnion | None = None
        if tools:
            declarations = [
                types.FunctionDeclaration(
                    name=tool.name,
                    description=tool.description,
                    parameters_json_schema=tool.parameters_schema,
                )
                for tool in tools
            ]
            tool_decls = [types.Tool(function_declarations=declarations)]

        config = types.GenerateContentConfig(
            system_instruction=system_instruction,
            tools=tool_decls,
            temperature=0.2,
        )
        start = time.perf_counter()
        with observe_operation(
            "llm.gemini.generate_with_tools",
            as_type="generation",
            input_data={
                "message_count": len(messages),
                "tool_count": len(tools),
                "tool_names": [t.name for t in tools[:30]],
            },
            metadata={"provider": "gemini", "operation": "generate_with_tools"},
            model=self._model,
        ) as obs:
            try:
                response = self._call_with_retries(
                    contents=self._to_contents(messages),
                    config=config,
                    timeout_seconds=timeout_seconds,
                )

                extracted_calls: list[LLMToolCall] = []
                raw_calls = getattr(response, "function_calls", None) or []
                for fc in raw_calls:
                    name = str(getattr(fc, "name", "") or "")
                    args = getattr(fc, "args", None)
                    extracted_calls.append(
                        LLMToolCall(
                            name=name,
                            arguments=dict(args) if isinstance(args, dict) else {},
                        )
                    )

                text = str(getattr(response, "text", "") or "")
                usage = self._extract_usage(response)
                obs.update(
                    output={
                        "text_length": len(text),
                        "tool_calls": [c.name for c in extracted_calls],
                    },
                    model=self._model,
                    usage_details={
                        "input": usage.input_tokens,
                        "output": usage.output_tokens,
                    },
                    metadata={"status": "success", "tool_call_count": len(extracted_calls)},
                )
                _record_llm_metrics(
                    provider="gemini",
                    model=self._model,
                    operation="generate_with_tools",
                    duration_ms=(time.perf_counter() - start) * 1000.0,
                    usage=usage,
                )
                return LLMToolResult(
                    text=text,
                    tool_calls=extracted_calls,
                    model=self._model,
                    usage=usage,
                )
            except Exception as exc:
                _record_llm_metrics(
                    provider="gemini",
                    model=self._model,
                    operation="generate_with_tools",
                    duration_ms=(time.perf_counter() - start) * 1000.0,
                    error_type=type(exc).__name__,
                )
                raise
