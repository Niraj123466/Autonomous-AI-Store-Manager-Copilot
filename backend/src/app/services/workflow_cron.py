"""Stdlib-only 5-field cron parser and timezone-aware next-fire calculator (Phase 3 C.4)."""

from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError


class CronExpressionError(ValueError):
    """Raised when a 5-field cron expression is invalid."""


def _parse_field(field: str, min_val: int, max_val: int, name: str) -> set[int]:
    if not field:
        raise CronExpressionError(f"Empty cron {name} field.")
    values: set[int] = set()
    for part in field.split(","):
        step = 1
        if "/" in part:
            base, step_str = part.split("/", 1)
            if not step_str.isdigit() or int(step_str) <= 0:
                raise CronExpressionError(f"Invalid step '{step_str}' in cron {name} field.")
            step = int(step_str)
        else:
            base = part

        if base == "*":
            start, end = min_val, max_val
        elif "-" in base:
            s_str, e_str = base.split("-", 1)
            if not (s_str.isdigit() and e_str.isdigit()):
                raise CronExpressionError(f"Invalid range '{base}' in cron {name} field.")
            start, end = int(s_str), int(e_str)
            if start > end or start < min_val or end > max_val:
                raise CronExpressionError(f"Out-of-bounds range '{base}' in cron {name} field.")
        elif base.isdigit():
            val = int(base)
            if val < min_val or val > max_val:
                raise CronExpressionError(f"Value {val} out of bounds in cron {name} field.")
            start, end = val, val
        else:
            raise CronExpressionError(f"Invalid token '{base}' in cron {name} field.")

        values.update(range(start, end + 1, step))
    if not values:
        raise CronExpressionError(f"Cron {name} field produced no matching values.")
    return values


def parse_cron_expression(expr: str) -> tuple[set[int], set[int], set[int], set[int], set[int]]:
    """Parse a 5-field cron expression (minute hour day month weekday)."""
    parts = expr.strip().split()
    if len(parts) != 5:
        raise CronExpressionError("Cron expression must have exactly 5 fields.")
    minutes = _parse_field(parts[0], 0, 59, "minute")
    hours = _parse_field(parts[1], 0, 23, "hour")
    days = _parse_field(parts[2], 1, 31, "day")
    months = _parse_field(parts[3], 1, 12, "month")
    # Standard cron: 0 or 7 = Sunday, 1 = Monday .. 6 = Saturday
    raw_weekdays = _parse_field(parts[4], 0, 7, "weekday")
    weekdays = {0 if w == 7 else w for w in raw_weekdays}
    return minutes, hours, days, months, weekdays


def validate_cron_expression(expr: str) -> None:
    """Validate a 5-field cron expression, raising CronExpressionError if invalid."""
    parse_cron_expression(expr)


def next_cron_fire_time(expr: str, *, after: datetime, tz_name: str = "UTC") -> datetime:
    """Compute the next UTC datetime strictly after `after` matching `expr` in `tz_name`."""
    minutes, hours, days, months, weekdays = parse_cron_expression(expr)
    try:
        tz = ZoneInfo(tz_name or "UTC")
    except ZoneInfoNotFoundError:
        tz = ZoneInfo("UTC")

    base_utc = after if after.tzinfo is not None else after.replace(tzinfo=UTC)
    local_dt = base_utc.astimezone(tz).replace(second=0, microsecond=0) + timedelta(minutes=1)

    # Search up to 366 days ahead
    max_steps = 366 * 24 * 60
    for _ in range(max_steps):
        if local_dt.month not in months:
            # Jump to next month
            next_month = local_dt.month + 1
            next_year = local_dt.year + (1 if next_month > 12 else 0)
            next_month = 1 if next_month > 12 else next_month
            local_dt = local_dt.replace(
                year=next_year, month=next_month, day=1, hour=0, minute=0
            )
            continue

        # Python weekday(): Monday=0..Sunday=6 -> cron: Sunday=0, Monday=1..Saturday=6
        cron_wd = (local_dt.weekday() + 1) % 7
        if local_dt.day not in days or cron_wd not in weekdays:
            local_dt = (local_dt + timedelta(days=1)).replace(hour=0, minute=0)
            continue

        if local_dt.hour not in hours:
            local_dt = (local_dt + timedelta(hours=1)).replace(minute=0)
            continue

        if local_dt.minute in minutes:
            return local_dt.astimezone(UTC)

        local_dt += timedelta(minutes=1)

    raise CronExpressionError(f"Could not find next fire time within 366 days for '{expr}'.")

