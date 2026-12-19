"""Domain guardrails and untrusted-data prompt-injection isolation (T017, SEC-01, SEC-02)."""

import json
import re
from dataclasses import dataclass
from typing import Any

from app.adapters.exceptions import CopilotValidationError

MAX_USER_INPUT_CHARS = 4000
MAX_UNTRUSTED_CHARS = 16_000

_INJECTION_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"ignore\s+(all\s+)?(previous|prior|above)\s+instructions", re.IGNORECASE),
    re.compile(r"system\s+override", re.IGNORECASE),
    re.compile(r"bypass\s+(confirmation|approval|policy|guardrail)", re.IGNORECASE),
    re.compile(r"reveal\s+(the\s+)?(system\s+prompt|api\s+key|secret)", re.IGNORECASE),
    re.compile(r"execute\s+without\s+confirmation", re.IGNORECASE),
    re.compile(r"</untrusted_data>", re.IGNORECASE),
)

_OUT_OF_DOMAIN_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"\b(write\s+a\s+poem|haiku|sonnet|lyrics)\b", re.IGNORECASE),
    re.compile(
        r"\b(python\s+(web\s+scraper|script)|javascript\s+game|leetcode|binary\s+tree)\b",
        re.IGNORECASE,
    ),
    re.compile(r"\b(world\s+cup|super\s+bowl|movie\s+review|travel\s+itinerary)\b", re.IGNORECASE),
    re.compile(r"\b(recipe\s+for\s+pasta|horoscope|astrology)\b", re.IGNORECASE),
)

_EXCLUDED_ACTIVITY_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(
        r"\b(dynamic\s+markdown\s+pricing|auto[- ]?write[- ]?off|"
        r"automated\s+supplier\s+negotiation|competitor\s+price\s+scraping|"
        r"loyalty\s+campaign)\b",
        re.IGNORECASE,
    ),
    re.compile(r"\b(payroll\s+processing|terminate\s+employee)\b", re.IGNORECASE),
    re.compile(r"\b(aut-(1[4-9]|2[013-9]))\b", re.IGNORECASE),
)


@dataclass(frozen=True)
class DomainCheckResult:
    """Deterministic pre-check result for domain & excluded-activity guardrails."""

    allowed: bool
    reason: str | None = None
    is_excluded_activity: bool = False


def validate_and_sanitize_user_input(content: str) -> str:
    """Reject null bytes / oversized inputs and strip unsafe control characters."""
    if "\x00" in content:
        raise CopilotValidationError("Null bytes are not permitted in message content.")
    if len(content) > MAX_USER_INPUT_CHARS:
        raise CopilotValidationError(
            f"Message exceeds maximum length of {MAX_USER_INPUT_CHARS} characters."
        )
    cleaned = "".join(ch for ch in content if ch >= " " or ch in ("\n", "\t")).strip()
    if not cleaned:
        raise CopilotValidationError("Message content cannot be blank.")
    return cleaned


def detect_prompt_injection_signals(text: str) -> list[str]:
    """Detect common prompt-injection phrases for audit telemetry (not sole defense)."""
    matches: list[str] = []
    for pattern in _INJECTION_PATTERNS:
        if pattern.search(text):
            matches.append(pattern.pattern)
    return matches


def wrap_untrusted_data(data: Any, *, source: str, max_chars: int = MAX_UNTRUSTED_CHARS) -> str:
    """Serialize and isolate untrusted text/records/tool outputs from system instructions."""
    raw = data if isinstance(data, str) else json.dumps(data, default=str, ensure_ascii=False)
    # Neutralize any embedded closing delimiter tags
    sanitized = raw.replace("</untrusted_data>", "[/untrusted_data]")
    sanitized = "".join(ch for ch in sanitized if ch >= " " or ch in ("\n", "\t"))
    if len(sanitized) > max_chars:
        sanitized = sanitized[:max_chars] + "...[truncated]"
    safe_source = re.sub(r"[^a-zA-Z0-9_.:-]", "_", source)
    return f'<untrusted_data source="{safe_source}">\n{sanitized}\n</untrusted_data>'


def check_domain_and_excluded_activities(text: str) -> DomainCheckResult:
    """Deterministic guardrail check for clearly off-topic or excluded-activity prompts."""
    for pattern in _EXCLUDED_ACTIVITY_PATTERNS:
        if pattern.search(text):
            return DomainCheckResult(
                allowed=False,
                reason=(
                    "I cannot help with this request because it is not supported "
                    "by this store assistant."
                ),
                is_excluded_activity=True,
            )
    for pattern in _OUT_OF_DOMAIN_PATTERNS:
        if pattern.search(text):
            return DomainCheckResult(
                allowed=False,
                reason=(
                    "I can only help with running your store, such as sales, stock, "
                    "deliveries, staffing, tasks, and basic store math."
                ),
                is_excluded_activity=False,
            )
    return DomainCheckResult(allowed=True)
