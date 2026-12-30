"""Strict Pydantic v2 structured query plan for Milestone 2 dynamic analytics."""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

_STRICT_CFG = ConfigDict(extra="forbid", strict=True)

FilterOperator = Literal[
    "eq",
    "neq",
    "gt",
    "gte",
    "lt",
    "lte",
    "in",
    "between",
    "ilike_prefix",
    "ilike_contains",
    "is_null",
    "is_not_null",
]
HavingOperator = Literal["eq", "neq", "gt", "gte", "lt", "lte"]
AggFunction = Literal["sum", "avg", "count", "count_distinct", "min", "max"]
DateGrain = Literal["day", "week", "month", "quarter", "year"]
SortDirection = Literal["asc", "desc"]
RelativePeriod = Literal[
    "today",
    "yesterday",
    "this_week",
    "last_week",
    "last_7_days",
    "last_14_days",
    "last_30_days",
    "last_60_days",
    "last_90_days",
    "this_month",
    "last_month",
    "this_quarter",
    "last_quarter",
    "this_year",
    "last_year",
]

ScalarFilterValue = str | int | float | bool
ListFilterValue = list[str] | list[int] | list[float]


class AnalyticsFilter(BaseModel):
    """Structured filter predicate compiled strictly with bound parameters."""

    model_config = _STRICT_CFG

    field: str = Field(min_length=1, max_length=64, pattern=r"^[a-z][a-z0-9_]*$")
    operator: FilterOperator
    value: ScalarFilterValue | ListFilterValue | None = None


class AnalyticsMetric(BaseModel):
    """Structured aggregation metric referencing catalog fields only."""

    model_config = _STRICT_CFG

    agg: AggFunction
    field: str = Field(min_length=1, max_length=64, pattern=r"^[a-z][a-z0-9_]*$")
    alias: str = Field(pattern=r"^[a-z][a-z0-9_]{0,48}$")


class AnalyticsCalculatedMetric(BaseModel):
    """Allowlisted server-defined calculated metric referenced by catalog key."""

    model_config = _STRICT_CFG

    key: str = Field(min_length=1, max_length=64, pattern=r"^[a-z][a-z0-9_]*$")
    alias: str = Field(pattern=r"^[a-z][a-z0-9_]{0,48}$")


class AnalyticsHavingFilter(BaseModel):
    """Post-aggregation threshold predicate targeting a declared metric alias."""

    model_config = _STRICT_CFG

    metric: str = Field(min_length=1, max_length=64, pattern=r"^[a-z][a-z0-9_]*$")
    operator: HavingOperator
    value: int | float


class AnalyticsOrderBy(BaseModel):
    """Sort directive targeting a selected dimension or metric alias."""

    model_config = _STRICT_CFG

    field: str = Field(min_length=1, max_length=64, pattern=r"^[a-z][a-z0-9_]*$")
    direction: SortDirection = "desc"


class AnalyticsDateRange(BaseModel):
    """Date window using either a store-clock relative period or explicit ISO bounds."""

    model_config = _STRICT_CFG

    date_field: str = Field(min_length=1, max_length=64, pattern=r"^[a-z][a-z0-9_]*$")
    relative_period: RelativePeriod | None = None
    start_date: str | None = Field(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$")
    end_date: str | None = Field(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$")


class AnalyticsComparison(BaseModel):
    """Optional period comparison specification."""

    model_config = _STRICT_CFG

    type: Literal["previous_period", "custom_range"]
    start_date: str | None = Field(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$")
    end_date: str | None = Field(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$")


class AnalyticsQueryPlan(BaseModel):
    """Untrusted LLM-emitted structured query plan (never raw SQL)."""

    model_config = _STRICT_CFG

    needs_clarification: bool = False
    clarification_question: str | None = Field(default=None, max_length=400)
    dataset: str | None = Field(
        default=None, min_length=1, max_length=64, pattern=r"^[a-z][a-z0-9_]*$"
    )
    dimensions: list[str] = Field(default_factory=list, max_length=5)
    date_grain: DateGrain | None = None
    metrics: list[AnalyticsMetric] = Field(default_factory=list, max_length=6)
    calculated_metrics: list[AnalyticsCalculatedMetric] = Field(default_factory=list, max_length=4)
    filters: list[AnalyticsFilter] = Field(default_factory=list, max_length=10)
    having: list[AnalyticsHavingFilter] = Field(default_factory=list, max_length=5)
    date_range: AnalyticsDateRange | None = None
    comparison: AnalyticsComparison | None = None
    order_by: list[AnalyticsOrderBy] = Field(default_factory=list, max_length=3)
    limit: int = Field(default=50, ge=1, le=200)
    business_intent_summary: str = Field(default="", max_length=300)

    @model_validator(mode="after")
    def _validate_clarification_contract(self) -> "AnalyticsQueryPlan":
        if self.needs_clarification:
            if not self.clarification_question or not self.clarification_question.strip():
                raise ValueError(
                    "clarification_question must be non-blank when needs_clarification is True."
                )
            if (
                self.dataset is not None
                or self.dimensions
                or self.metrics
                or self.calculated_metrics
                or self.filters
                or self.having
                or self.date_range is not None
                or self.comparison is not None
                or self.order_by
                or self.date_grain is not None
            ):
                raise ValueError(
                    "Clarification plans must not specify dataset or query clauses."
                )
            return self

        if self.dataset is None:
            raise ValueError("dataset is required when needs_clarification is False.")
        if not self.dimensions and not self.metrics and not self.calculated_metrics:
            raise ValueError("At least one dimension or metric is required.")
        return self


MAX_COMPOSITE_SUB_PLANS = 2


class AnalyticsCompositePlan(BaseModel):
    """Bounded multi-query plan (at most 2 individually validated sub-plans)."""

    model_config = _STRICT_CFG

    needs_clarification: bool = False
    clarification_question: str | None = Field(default=None, max_length=400)
    sub_plans: list[AnalyticsQueryPlan] = Field(
        default_factory=list, max_length=MAX_COMPOSITE_SUB_PLANS
    )
    synthesis_note: str = Field(default="", max_length=300)

    @model_validator(mode="after")
    def _validate_composite_contract(self) -> "AnalyticsCompositePlan":
        if self.needs_clarification:
            if not self.clarification_question or not self.clarification_question.strip():
                raise ValueError(
                    "clarification_question must be non-blank when needs_clarification is True."
                )
            if self.sub_plans:
                raise ValueError("Clarification composite plans must not contain sub_plans.")
            return self
        if not self.sub_plans:
            raise ValueError("At least one sub_plan is required when needs_clarification is False.")
        if any(sp.needs_clarification for sp in self.sub_plans):
            raise ValueError(
                "Nested clarification plans are not allowed inside composite sub_plans; "
                "set needs_clarification=true on the outer composite plan."
            )
        return self

