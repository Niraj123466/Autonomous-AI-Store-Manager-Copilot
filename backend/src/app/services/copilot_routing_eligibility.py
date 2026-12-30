"""Deterministic server-side routing eligibility gate for Milestone 3 Copilot analytics."""

import re
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Literal

RouteTarget = Literal[
    "clarify_or_decline_node",
    "propose_action_node",
    "plan_node",
    "retrieve_or_analyze",
    "dynamic_analytics_node",
]

_SUPPLIER_CODE_RE = re.compile(r"\bSUP[-_]?\d{2,}\b", re.IGNORECASE)
_NUMBER_RE = re.compile(r"\b\d+(?:\.\d+)?\b")

_WEATHER_RE = re.compile(r"\b(weather|forecast|rain|temperature|storm|humidity)\b", re.IGNORECASE)
_COMPETITOR_RE = re.compile(
    r"\b(competitor|competitors|rival\s+price|price\s+match)\b", re.IGNORECASE
)
_ETA_RE = re.compile(r"\b(eta|carrier|delivery\s+eta|delay\s+risk|shipment\s+eta)\b", re.IGNORECASE)
_REORDER_CALC_RE = re.compile(
    r"\b(calculate|compute|recommended)\b.*\b(reorder|safety\s+stock|lead\s+time)\b",
    re.IGNORECASE,
)
_EVENTS_RE = re.compile(
    r"\b(local\s+events?|community\s+events?|upcoming\s+holidays?|events?\s+calendar)\b",
    re.IGNORECASE,
)

# Novel analytical intent signals (grouping, comparison, ranking, multi-period trends).
_ANALYTICAL_SHAPE_RE = re.compile(
    r"\b("
    r"compare|comparison|versus|vs\.?|decline|growth|trend|trends|trending|"
    r"by\s+category|by\s+supplier|by\s+warehouse|by\s+status|by\s+resolution\s+status|"
    r"by\s+priority|by\s+queue|by\s+role|by\s+day|by\s+week|by\s+month|"
    r"by\s+quarter|by\s+year|per\s+(?:day|week|month|quarter|year)|"
    r"quarterly|yearly|annually|wtd|mtd|qtd|ytd|"
    r"week[\s-]to[\s-]date|month[\s-]to[\s-]date|quarter[\s-]to[\s-]date|year[\s-]to[\s-]date|"
    r"top\s+\d+|bottom\s+\d+|top\s+(?:one|two|three|four|five|ten)|"
    r"bottom\s+(?:one|two|three|four|five|ten)|"
    r"highest|lowest|largest|smallest|most\s+common|"
    r"group\s+by|group\s+(?:\w+\s+){1,4}by|breakdown|distribution|previous\s+period|"
    r"this\s+week|last\s+week|last\s+month|last\s+quarter|this\s+quarter|"
    r"this\s+year|last\s+year|last\s+14\s+days|last\s+30\s+days|last\s+60\s+days|last\s+90\s+days|"
    r"combined\s+with|sales\s+and\s+inventory|stock\s+and\s+sales|"
    r"against\s+targets?|target\s+attainment|sales\s+vs\.?\s+target|"
    r"purchase[\s-]order\s+spend(?:ing)?|po\s+spend|"
    r"how\s+much\b.*\b(?:spent|spend|spending)\b.*\bpurchase[\s-]orders?|"
    r"spent\s+on\s+purchase[\s-]orders?|"
    r"total\s+(?:purchase[\s-]order|po)\s+(?:spend|spending|cost)|"
    r"staffing\s+gap|staffing\s+coverage\s+together|"
    r"(?:staffing|shift)\s+(?:coverage\s+)?gaps?\s+(?:(?:for|in)\s+)?(?:this|last)\s+(?:week|month|quarter|year)|"
    r"(?:this|last)\s+(?:week|month|quarter|year)'?s?\s+(?:staffing|shift)\s+(?:coverage|gaps?)|"
    r"high\s+sales.*low\s+stock|low\s+stock.*high\s+sales|"
    r"sales\s+performance.*(?:targets?|inventory|staffing|purchase)|"
    r"average\s+\w+\s+by|total\s+\w+\s+by|count\s+\w+\s+by"
    r")\b",
    re.IGNORECASE,
)

# Concise analytical follow-up signals (active ONLY when prior analytics context exists).
_FOLLOW_UP_ANALYTICS_RE = re.compile(
    r"\b("
    r"what\s+about|how\s+about|now\s+show|show\s+only|only\s+[a-z0-9_-]+|"
    r"filter\s+(?:by|to)|exclude|without|"
    r"break\s+(?:that|it|them)\s+down|group\s+(?:that|it|them)\s+by|"
    r"sort\s+(?:that|it|them)\s+by|order\s+(?:that|it|them)\s+by|"
    r"compare\s+(?:that|it|them)|same\s+(?:for|by|with)|instead|"
    r"and\s+by\s+\w+|top\s+(?:one|two|three|four|five|six|seven|eight|nine|ten|\d+)|"
    r"bottom\s+(?:one|two|three|four|five|six|seven|eight|nine|ten|\d+)"
    r")\b",
    re.IGNORECASE,
)

# Simple single-capability internal questions that must stay on Path A.
_DIRECT_INTERNAL_RE = re.compile(
    r"^\s*(what\s+(were|is|are)|show|list|get|check)\s+"
    r"(today'?s?\s+sales|yesterday'?s?\s+sales|current\s+stock|"
    r"(pending|open|overdue)\s+(purchase\s+orders?|po|deliveries|tasks)|"
    r"low[\s-]stock|open\s+monitoring|monitoring\s+(findings|status)|"
    r"staffing\s+coverage|shift\s+coverage|employees?|suppliers?|complaints?)\b",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class RouteDecision:
    """Deterministic server-side route choice and audit-safe reason code."""

    target: RouteTarget
    reason: str


def _has_active_mcp(read_tools: Mapping[str, object], short_name: str) -> bool:
    return f"mcp.{short_name}" in read_tools


def decide_copilot_route(
    *,
    intent: str,
    in_domain: bool,
    user_message: str,
    read_tools: Mapping[str, object],
    dynamic_analytics_enabled: bool,
    has_prior_analytics_context: bool = False,
) -> RouteDecision:
    """Select CopilotGraph route deterministically on the server.

    Precedence:
      1. Out-of-domain / excluded / clarification -> clarify_or_decline_node
      2. Action requests -> propose_action_node
      3. Planning requests -> plan_node
      4. Dynamic analytics disabled -> retrieve_or_analyze (Path A unchanged)
      5. Parameter-aware active approved MCP tool match -> retrieve_or_analyze
      6. Simple direct internal capability match -> retrieve_or_analyze
      7. Eligible novel analytical question -> dynamic_analytics_node (Path B)
      8. Default fallback -> retrieve_or_analyze (Path A)
    """
    if not in_domain or intent in ("out_of_domain", "clarification"):
        return RouteDecision("clarify_or_decline_node", "guardrail_or_clarification")
    if intent == "action":
        return RouteDecision("propose_action_node", "supported_action_path")
    if intent == "planning":
        return RouteDecision("plan_node", "planning_path")
    if not dynamic_analytics_enabled:
        return RouteDecision("retrieve_or_analyze", "dynamic_analytics_disabled")

    msg = user_message.strip()

    # 5. Parameter-aware active approved MCP tool precedence (Path A)
    if _has_active_mcp(read_tools, "check_store_weather") and _WEATHER_RE.search(msg):
        return RouteDecision("retrieve_or_analyze", "mcp_weather_precedence")
    if _has_active_mcp(read_tools, "check_competitor_prices") and _COMPETITOR_RE.search(msg):
        return RouteDecision("retrieve_or_analyze", "mcp_competitor_prices_precedence")
    if _has_active_mcp(read_tools, "get_local_events_calendar") and _EVENTS_RE.search(msg):
        return RouteDecision("retrieve_or_analyze", "mcp_local_events_precedence")
    # get_supplier_delivery_eta requires a valid supplier_code; generic POs stay on Path A ERP.
    if (
        _has_active_mcp(read_tools, "get_supplier_delivery_eta")
        and _ETA_RE.search(msg)
        and _SUPPLIER_CODE_RE.search(msg)
    ):
        return RouteDecision("retrieve_or_analyze", "mcp_supplier_eta_precedence")
    # calculate_reorder_quantity requires numeric stock/rate/lead-time inputs.
    if (
        _has_active_mcp(read_tools, "calculate_reorder_quantity")
        and _REORDER_CALC_RE.search(msg)
        and len(_NUMBER_RE.findall(msg)) >= 3
    ):
        return RouteDecision("retrieve_or_analyze", "mcp_reorder_calc_precedence")

    # 6. Eligible novel analytical question / follow-up vs. direct single-tool internal lookup
    has_analytical_shape = bool(_ANALYTICAL_SHAPE_RE.search(msg))
    is_analytics_follow_up = has_prior_analytics_context and bool(
        _FOLLOW_UP_ANALYTICS_RE.search(msg)
    )
    if _DIRECT_INTERNAL_RE.search(msg) and not (has_analytical_shape or is_analytics_follow_up):
        return RouteDecision("retrieve_or_analyze", "direct_internal_capability")

    if has_analytical_shape and intent in ("information_retrieval", "analysis"):
        return RouteDecision("dynamic_analytics_node", "eligible_novel_analytics")

    if is_analytics_follow_up and intent in ("information_retrieval", "analysis"):
        return RouteDecision("dynamic_analytics_node", "analytics_follow_up")

    return RouteDecision("retrieve_or_analyze", "default_path_a")


_COMPOSITE_DOMAIN_RES: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("sales", re.compile(r"\b(sales|revenue|units?\s+sold)\b", re.IGNORECASE)),
    ("targets", re.compile(r"\b(targets?|attainment|variance)\b", re.IGNORECASE)),
    ("inventory", re.compile(r"\b(inventory|stock|available\s+stock|reorder)\b", re.IGNORECASE)),
    (
        "procurement",
        re.compile(r"\b(purchase[\s-]orders?|po\s+spend|supplier\s+spend)\b", re.IGNORECASE),
    ),
    ("staffing", re.compile(r"\b(staffing|shifts?|coverage\s+gap|headcount)\b", re.IGNORECASE)),
)


def is_composite_analytics_question(user_message: str) -> bool:
    """Detect multi-domain analytical questions suited for a bounded 2-query composite plan.

    Pairs already pre-joined in a single curated view/function (`sales_inventory` and
    `sales_vs_targets`) stay on the single-query path unless a third domain is requested.
    """
    matched = {name for name, pat in _COMPOSITE_DOMAIN_RES if pat.search(user_message)}
    if len(matched) < 2:
        return False
    return matched not in ({"sales", "inventory"}, {"sales", "targets"})
