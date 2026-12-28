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
    "is_null",
    "is_not_null",
]
AggFunction = Literal["sum", "avg", "count", "count_distinct", "min", "max"]
DateGrain = Literal["day", "week", "month"]
SortDirection = Literal["asc", "desc"]
RelativePeriod = Literal[
    "today",
    "yesterday",
    "last_7_days",
    "last_14_days",
    "last_30_days",
    "this_month",
    "last_month",
    "this_quarter",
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
    filters: list[AnalyticsFilter] = Field(default_factory=list, max_length=10)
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
                or self.filters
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
        if not self.dimensions and not self.metrics:
            raise ValueError("At least one dimension or metric is required.")
        return self

