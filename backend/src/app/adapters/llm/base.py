"""Provider-agnostic LLM abstraction for Feature 004 (ADR-020)."""

from dataclasses import dataclass, field
from typing import Any, Literal, Protocol, TypeVar

from pydantic import BaseModel

TModel = TypeVar("TModel", bound=BaseModel)


@dataclass(frozen=True)
class LLMMessage:
    """Provider-agnostic chat message."""

    role: Literal["user", "assistant", "tool"]
    content: str


@dataclass(frozen=True)
class LLMToolDefinition:
    """Provider-agnostic tool schema passed to an LLM."""

    name: str
    description: str
    parameters_schema: dict[str, Any]


@dataclass(frozen=True)
class LLMToolCall:
    """Untrusted tool-call proposal emitted by an LLM."""

    name: str
    arguments: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class LLMUsage:
    """Token usage metadata."""

    input_tokens: int = 0
    output_tokens: int = 0


@dataclass(frozen=True)
class LLMStructuredResult:
    """Result from generate_structured."""

    parsed: BaseModel
    raw_text: str
    model: str
    usage: LLMUsage = field(default_factory=LLMUsage)


@dataclass(frozen=True)
class LLMToolResult:
    """Result from generate_with_tools."""

    text: str
    tool_calls: list[LLMToolCall] = field(default_factory=list)
    model: str = ""
    usage: LLMUsage = field(default_factory=LLMUsage)


class LLMProvider(Protocol):
    """Replaceable LLM provider interface (Gemini primary, extensible to others)."""

    def generate_structured(
        self,
        messages: list[LLMMessage],
        response_schema: type[TModel],
        *,
        system_instruction: str,
        timeout_seconds: float | None = None,
    ) -> LLMStructuredResult:
        """Generate a response validated against a Pydantic response_schema."""
        ...

    def generate_with_tools(
        self,
        messages: list[LLMMessage],
        tools: list[LLMToolDefinition],
        *,
        system_instruction: str,
        timeout_seconds: float | None = None,
    ) -> LLMToolResult:
        """Generate text and/or untrusted tool-call proposals."""
        ...

