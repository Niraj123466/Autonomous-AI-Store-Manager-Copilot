"""Deterministic MockLLMProvider for offline pytest suites (T012)."""

from collections import deque
from collections.abc import Callable
from typing import TypeVar

from pydantic import BaseModel

from app.adapters.exceptions import LLMProviderError
from app.adapters.llm.base import (
    LLMMessage,
    LLMProvider,
    LLMStructuredResult,
    LLMToolDefinition,
    LLMToolResult,
    LLMUsage,
)
from app.observability.langfuse_client import observe_operation

TModel = TypeVar("TModel", bound=BaseModel)


class MockLLMProvider(LLMProvider):
    """Deterministic queue/callback-driven LLMProvider for offline testing."""

    def __init__(
        self,
        *,
        structured_responses: list[BaseModel | Exception] | None = None,
        tool_responses: list[LLMToolResult | Exception] | None = None,
        structured_handler: Callable[
            [list[LLMMessage], type[BaseModel], str], BaseModel
        ]
        | None = None,
        tool_handler: Callable[
            [list[LLMMessage], list[LLMToolDefinition], str], LLMToolResult
        ]
        | None = None,
        model: str = "mock-llm",
    ) -> None:
        self._structured_queue: deque[BaseModel | Exception] = deque(structured_responses or [])
        self._tool_queue: deque[LLMToolResult | Exception] = deque(tool_responses or [])
        self._structured_handler = structured_handler
        self._tool_handler = tool_handler
        self._model = model
        self.calls: list[dict[str, object]] = []

    def generate_structured(
        self,
        messages: list[LLMMessage],
        response_schema: type[TModel],
        *,
        system_instruction: str,
        timeout_seconds: float | None = None,
    ) -> LLMStructuredResult:
        self.calls.append(
            {
                "method": "generate_structured",
                "messages": messages,
                "schema": response_schema.__name__,
                "system_instruction": system_instruction,
                "timeout_seconds": timeout_seconds,
            }
        )
        with observe_operation(
            "llm.mock.generate_structured",
            as_type="generation",
            input_data={"message_count": len(messages), "schema": response_schema.__name__},
            metadata={"provider": "mock", "operation": "generate_structured"},
            model=self._model,
        ) as obs:
            if self._structured_queue:
                item = self._structured_queue.popleft()
                if isinstance(item, Exception):
                    raise item
                usage = LLMUsage(input_tokens=10, output_tokens=10)
                obs.update(
                    model=self._model,
                    usage_details={"input": usage.input_tokens, "output": usage.output_tokens},
                    metadata={"status": "success"},
                )
                return LLMStructuredResult(
                    parsed=item,
                    raw_text=item.model_dump_json(),
                    model=self._model,
                    usage=usage,
                )
            if self._structured_handler is not None:
                parsed = self._structured_handler(messages, response_schema, system_instruction)
                usage = LLMUsage(input_tokens=10, output_tokens=10)
                obs.update(
                    model=self._model,
                    usage_details={"input": usage.input_tokens, "output": usage.output_tokens},
                    metadata={"status": "success"},
                )
                return LLMStructuredResult(
                    parsed=parsed,
                    raw_text=parsed.model_dump_json(),
                    model=self._model,
                    usage=usage,
                )
            raise LLMProviderError("MockLLMProvider has no structured response configured.")

    def generate_with_tools(
        self,
        messages: list[LLMMessage],
        tools: list[LLMToolDefinition],
        *,
        system_instruction: str,
        timeout_seconds: float | None = None,
    ) -> LLMToolResult:
        self.calls.append(
            {
                "method": "generate_with_tools",
                "messages": messages,
                "tool_names": [t.name for t in tools],
                "system_instruction": system_instruction,
                "timeout_seconds": timeout_seconds,
            }
        )
        with observe_operation(
            "llm.mock.generate_with_tools",
            as_type="generation",
            input_data={"message_count": len(messages), "tool_count": len(tools)},
            metadata={"provider": "mock", "operation": "generate_with_tools"},
            model=self._model,
        ) as obs:
            if self._tool_queue:
                item = self._tool_queue.popleft()
                if isinstance(item, Exception):
                    raise item
                obs.update(
                    model=self._model,
                    usage_details={
                        "input": item.usage.input_tokens,
                        "output": item.usage.output_tokens,
                    },
                    metadata={"status": "success", "tool_call_count": len(item.tool_calls)},
                )
                return item
            if self._tool_handler is not None:
                result = self._tool_handler(messages, tools, system_instruction)
                obs.update(
                    model=self._model,
                    usage_details={
                        "input": result.usage.input_tokens,
                        "output": result.usage.output_tokens,
                    },
                    metadata={"status": "success", "tool_call_count": len(result.tool_calls)},
                )
                return result
            raise LLMProviderError("MockLLMProvider has no tool response configured.")

