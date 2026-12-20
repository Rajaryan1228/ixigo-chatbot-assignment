"""India-local date arithmetic. Never substitute a wall clock."""
from datetime import date, datetime, timedelta, timezone

DateInput = date | str | None
INDIA = timezone(timedelta(hours=5, minutes=30))


def local_date(value: DateInput) -> date | None:
    try:
        if isinstance(value, str):
            value = datetime.fromisoformat(value) if ":" in value else date.fromisoformat(value)
        if isinstance(value, datetime):
            return value.astimezone(INDIA).date() if value.utcoffset() is not None else None
        return value if isinstance(value, date) else None
    except (ValueError, OverflowError):
        return None


def calendar_days(start: DateInput, reference: DateInput) -> int | None:
    a, b = local_date(start), local_date(reference)
    return (b - a).days if a and b and b >= a else None


def days_past_promised(promised: DateInput, reference: DateInput) -> int | None:
    """A deadline may legitimately be in the future, unlike a completed event."""
    a, b = local_date(promised), local_date(reference)
    return (b - a).days if a and b else None


def business_days(issued: DateInput, reference: DateInput) -> int | None:
    """Count weekdays after issuance through the reference date, excluding the issue date."""
    start = local_date(issued)
    days = calendar_days(start, reference)
    if days is None or start is None:
        return None
    weeks, rest = divmod(days, 7)
    return weeks * 5 + sum((start.weekday() + i) % 7 < 5 for i in range(1, rest + 1))
