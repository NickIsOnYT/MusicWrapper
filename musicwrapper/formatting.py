"""Small formatting helpers used across the UI and poster export."""
from __future__ import annotations

from datetime import datetime


def _total_seconds(seconds: float | int | None) -> int:
    try:
        return max(0, int(round(float(seconds or 0))))
    except (TypeError, ValueError, OverflowError):
        return 0


def duration(seconds: float | int | None) -> str:
    total = _total_seconds(seconds)
    return f"{total // 60}:{total % 60:02d}"


def duration_long(seconds: float | int | None) -> str:
    total = _total_seconds(seconds)
    if total < 60:
        return f"{total} sec"
    minutes = total / 60
    if minutes < 90:
        return f"{minutes:.1f} min"
    hours = minutes / 60
    if hours < 24:
        return f"{hours:.1f} hours"
    days = hours / 24
    return f"{days:.1f} days"


def number(value: float | int | None) -> str:
    try:
        return f"{int(value or 0):,}"
    except (TypeError, ValueError, OverflowError):
        return "0"


def minutes(seconds: float | int | None) -> str:
    return f"{int(round(_total_seconds(seconds) / 60)):,}"


def plays_label(count: int) -> str:
    return f"{count:,} play" if count == 1 else f"{count:,} plays"


def hour_label(hour: int) -> str:
    if hour == 0:
        return "12 AM"
    if hour < 12:
        return f"{hour} AM"
    if hour == 12:
        return "12 PM"
    return f"{hour - 12} PM"


def date_label(raw: str | None) -> str:
    if not raw:
        return ""
    try:
        value = datetime.strptime(raw, "%Y-%m-%d")
    except ValueError:
        return raw
    return f"{value.strftime('%B')} {value.day}"


def month_name(index: int) -> str:
    return ["Jan", "Feb", "Mar", "Apr", "May", "Jun",
            "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"][index % 12]
