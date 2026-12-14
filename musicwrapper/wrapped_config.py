"""Recurring Wrapped counting windows and ready-notification timing.

A Wrapped year is defined by a start and stop date/time that repeat every
year (local time).  Dates are stored without a year, so a December start and a
November stop naturally form a window that ends in the labelled year.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

# (month, day, hour, minute)
DEFAULT_START = (1, 1, 0, 0)
DEFAULT_STOP = (1, 1, 0, 0)
DEFAULT_POPUP = (1, 1, 9, 0)
DEFAULT_PAUSE_START = (1, 1, 0, 0)
DEFAULT_PAUSE_STOP = (1, 1, 0, 0)
DEFAULT_START_TEXT = "01-01 00:00"
DEFAULT_STOP_TEXT = "01-01 00:00"
DEFAULT_POPUP_TEXT = "01-01 09:00"

# Every block of the Wrapped window and poster can be switched off separately.
COMPONENTS: tuple[tuple[str, str], ...] = (
    ("summary", "Year and minutes summary"),
    ("stats", "Statistics cards"),
    ("artists", "Top artists"),
    ("tracks", "Top tracks"),
    ("albums", "Top albums"),
    ("genres", "Top genres"),
    ("months", "Listening by month chart"),
    ("hours", "Most active hours chart"),
    ("highlights", "Highlights and busiest day"),
)
DEFAULT_COMPONENTS = {key: True for key, _label in COMPONENTS}


@dataclass(frozen=True)
class WrappedSettings:
    tracking_enabled: bool
    start_enabled: bool
    start: tuple[int, int, int, int]
    stop_enabled: bool
    stop: tuple[int, int, int, int]
    popup_enabled: bool
    popup: tuple[int, int, int, int]
    popup_last: int
    ignore_missing: bool
    pause_enabled: bool
    pause_start: tuple[int, int, int, int]
    pause_stop: tuple[int, int, int, int]
    show_tracking_note: bool
    components: dict[str, bool]


def _truthy(value: Any) -> bool:
    return str(value).strip().lower() in {"1", "true", "yes", "on"}


def parse_md(value: str | None, default: tuple[int, int, int, int]
             ) -> tuple[int, int, int, int]:
    """Parse ``MM-DD HH:MM`` (or ``M-D H:MM``), returning *default* if invalid."""
    try:
        date_part, time_part = str(value or "").strip().split()
        month_text, day_text = date_part.replace("/", "-").split("-")
        hour_text, minute_text = time_part.split(":")
        month, day = int(month_text), int(day_text)
        hour, minute = int(hour_text), int(minute_text)
        datetime(2000, month, day, hour, minute)
        return month, day, hour, minute
    except Exception:
        return default


def format_md(value: tuple[int, int, int, int], with_time: bool = True) -> str:
    month, day, hour, minute = value
    text = f"{month:02d}-{day:02d}"
    return f"{text} {hour:02d}:{minute:02d}" if with_time else text


def format_time(value: tuple[int, int, int, int]) -> str:
    return f"{value[2]:02d}:{value[3]:02d}"


def load(db: Any) -> WrappedSettings:
    return WrappedSettings(
        tracking_enabled=_truthy(
            db.get_setting("wrapped_tracking_enabled", "1")
        ),
        start_enabled=_truthy(db.get_setting("wrapped_start_enabled", "0")),
        start=parse_md(db.get_setting("wrapped_start"), DEFAULT_START),
        stop_enabled=_truthy(db.get_setting("wrapped_stop_enabled", "0")),
        stop=parse_md(db.get_setting("wrapped_stop"), DEFAULT_STOP),
        popup_enabled=_truthy(db.get_setting("wrapped_popup_enabled", "0")),
        popup=parse_md(db.get_setting("wrapped_popup"), DEFAULT_POPUP),
        popup_last=_int(db.get_setting("wrapped_popup_last", "0")),
        ignore_missing=_truthy(db.get_setting("wrapped_ignore_missing", "1")),
        pause_enabled=_truthy(db.get_setting("wrapped_pause_enabled", "0")),
        pause_start=parse_md(
            db.get_setting("wrapped_pause_start"), DEFAULT_PAUSE_START
        ),
        pause_stop=parse_md(
            db.get_setting("wrapped_pause_stop"), DEFAULT_PAUSE_STOP
        ),
        show_tracking_note=_truthy(
            db.get_setting("wrapped_show_tracking_note", "1")
        ),
        components={
            key: _truthy(db.get_setting(f"wrapped_show_{key}", "1"))
            for key, _label in COMPONENTS
        },
    )


def _int(value: Any) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return 0


def _dt(year: int, value: tuple[int, int, int, int]) -> datetime:
    month, day, hour, minute = value
    return datetime(year, month, 1, hour, minute) + timedelta(days=day - 1)


def bounds(year: int, settings: WrappedSettings) -> tuple[datetime, datetime]:
    """Return the start/stop datetimes for a labelled Wrapped year."""
    start_md = settings.start if settings.start_enabled else DEFAULT_START
    stop_md = settings.stop if settings.stop_enabled else DEFAULT_STOP
    start = _dt(year, start_md)
    stop = _dt(year, stop_md)
    if start_md > stop_md:
        # A December-to-November style window belongs to the year it ends in.
        start = _dt(year - 1, start_md)
    elif start_md == stop_md:
        # A full year starting on the configured date.
        stop = _dt(year + 1, stop_md)
    return start, stop


def pause_bounds(year: int, settings: WrappedSettings) -> tuple[datetime, datetime]:
    """The recurring no-tracking range that starts in *year*.

    The stop date is inclusive, so a start and stop on the same date exclude
    that one day.  A stop earlier than the start wraps into the next year.
    """
    start_md = settings.pause_start
    stop_md = settings.pause_stop
    start = _dt(year, start_md)
    if start_md > stop_md:
        stop = _dt(year + 1, stop_md) + timedelta(days=1)
    else:
        stop = _dt(year, stop_md) + timedelta(days=1)
    return start, stop


def exclusion_intervals(
    year: int, settings: WrappedSettings
) -> list[tuple[datetime, datetime]]:
    """No-tracking intervals clipped to the Wrapped year's counting window."""
    if not settings.pause_enabled:
        return []
    lower, upper = bounds(year, settings)
    intervals: list[tuple[datetime, datetime]] = []
    for pause_year in range(lower.year - 1, upper.year + 2):
        start, stop = pause_bounds(pause_year, settings)
        if stop <= lower or start >= upper:
            continue
        intervals.append((max(start, lower), min(stop, upper)))
    return intervals


def is_excluded(timestamp: float, settings: WrappedSettings) -> bool:
    """Return whether *timestamp* falls inside the no-tracking period."""
    if not settings.pause_enabled:
        return False
    moment = datetime.fromtimestamp(timestamp)
    for year in (moment.year - 1, moment.year, moment.year + 1):
        start, stop = pause_bounds(year, settings)
        if start <= moment < stop:
            return True
    return False


def describe_pause(settings: WrappedSettings) -> str:
    start = format_md(settings.pause_start, False)
    stop = format_md(settings.pause_stop, False)
    if settings.pause_start == settings.pause_stop:
        return start
    return f"{start} to {stop}"


def year_for(timestamp: float, settings: WrappedSettings) -> int | None:
    """Return the Wrapped year containing *timestamp*, or None if it falls outside."""
    moment = datetime.fromtimestamp(timestamp)
    for year in (moment.year - 1, moment.year, moment.year + 1):
        start, stop = bounds(year, settings)
        if start <= moment < stop:
            return year
    return None


def current_year(now: datetime, settings: WrappedSettings) -> int:
    """The Wrapped year being counted, or the most recent completed one."""
    label = year_for(now.timestamp(), settings)
    if label is not None:
        return label
    # Between a stop and the next start, show the year that just finished
    # instead of an empty upcoming Wrapped.
    for year in range(now.year, now.year - 4, -1):
        _, stop = bounds(year, settings)
        if stop <= now:
            return year
    for year in range(now.year, now.year + 3):
        start, _ = bounds(year, settings)
        if start > now:
            return year
    return now.year


def describe(year: int, settings: WrappedSettings) -> str:
    start, stop = bounds(year, settings)
    return f"{_label(start)} \u2192 {_label(stop)}"


def _label(value: datetime) -> str:
    return f"{value.strftime('%b')} {value.day}, {value.year} at {value:%H:%M}"


def popup_datetime(year: int, settings: WrappedSettings) -> datetime:
    """The configured notification time on/after the end of *year*."""
    _, stop = bounds(year, settings)
    popup_md = settings.popup if settings.popup_enabled else DEFAULT_POPUP
    moment = _dt(stop.year, popup_md)
    if moment < stop:
        moment = _dt(stop.year + 1, popup_md)
    return moment


def popup_target(now: datetime, settings: WrappedSettings) -> int | None:
    """The most recently completed Wrapped year as of *now*."""
    for year in range(now.year + 1, now.year - 6, -1):
        if popup_datetime(year, settings) <= now:
            return year
    return None


def popup_due(now: datetime, settings: WrappedSettings
              ) -> tuple[int, datetime] | None:
    """Return a target year when its notification is due within the last week."""
    year = popup_target(now, settings)
    if year is None:
        return None
    when = popup_datetime(year, settings)
    if when <= now <= when + timedelta(days=7):
        return year, when
    return None


def next_popup(now: datetime, settings: WrappedSettings) -> tuple[int, datetime] | None:
    for year in range(now.year - 1, now.year + 3):
        when = popup_datetime(year, settings)
        if when >= now:
            return year, when
    return None
