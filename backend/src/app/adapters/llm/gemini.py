"""Google Gemini adapter implementing LLMProvider via google-genai (T012)."""

import time
from typing import Any, TypeVar

from google import genai
from google.genai import errors as genai_errors
from google.genai import types
from pydantic import BaseModel, ValidationError

from app.adapters.exceptions import LLMProviderError
from app.adapters.llm.base import (
    LLMMessage,
    LLMProvider,
    LLMStructuredResult,
    LLMToolCall,
    LLMToolDefinition,
    LLMToolResult,
    LLMUsage,
)

TModel = TypeVar("TModel", bound=BaseModel)

_TRANSIENT_STATUS_CODES = frozenset({429, 500, 502, 503, 504})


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
                    time.sleep(0.2 * (attempt + 1))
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
            response_json_schema=response_schema.model_json_schema(),
            temperature=0.1,
        )
        response = self._call_with_retries(
            contents=self._to_contents(messages),
            config=config,
            timeout_seconds=timeout_seconds,
        )
        raw_text = str(getattr(response, "text", "") or "")
        try:
            parsed = response_schema.model_validate_json(raw_text)
        except ValidationError as exc:
            raise LLMProviderError(
                "Gemini returned malformed structured output.",
                code="COPILOT_LLM_UNAVAILABLE",
                status_code=502,
            ) from exc

        return LLMStructuredResult(
            parsed=parsed,
            raw_text=raw_text,
            model=self._model,
            usage=self._extract_usage(response),
        )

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

        return LLMToolResult(
            text=str(getattr(response, "text", "") or ""),
            tool_calls=extracted_calls,
            model=self._model,
            usage=self._extract_usage(response),
        )
