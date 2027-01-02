"""Repeating reminders: the forms the model may use, and when the next one is due.

Forms: `daily`, `weekdays`, `weekly:mon,thu`, `every:30m`, `every:2h`. An
interval may carry a daily window (`between="09:00-18:00"`); one whose end is
before its start runs past midnight. Daily and weekly reminders keep their wall
-clock time across daylight-saving changes; intervals count real time.
"""

import re
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from typing import Literal, TypeAlias
from zoneinfo import ZoneInfo

from mcp.server.mcpserver.exceptions import ToolError

FORMS = "daily, weekdays, weekly:<days> (e.g. weekly:mon,thu), every:<N>m or every:<N>h"
MIN_INTERVAL = timedelta(minutes=15)
DAY_NAMES = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
_INTERVAL = re.compile(r"^every:(\d{1,4})([mh])$")
_WINDOW = re.compile(r"^(\d{2}):(\d{2})-(\d{2}):(\d{2})$")
# A window that started yesterday can still be open today, and a weekly rule
# finds its next day within a week.
_LOOKBACK = timedelta(days=1)
_HORIZON = 8

Kind: TypeAlias = Literal["daily", "weekdays", "weekly", "every"]


@dataclass(frozen=True)
class Repeat:
    kind: Kind
    days: frozenset[int] = frozenset()  # 0 is Monday
    interval: timedelta | None = None
    window: tuple[time, time] | None = None


def parse_repeat(repeat: str, between: str | None = None) -> Repeat:
    spec = repeat.strip().lower()
    if spec == "daily":
        parsed = Repeat("daily")
    elif spec == "weekdays":
        parsed = Repeat("weekdays", days=frozenset(range(5)))
    elif spec.startswith("weekly:"):
        parsed = Repeat("weekly", days=_parse_days(spec.removeprefix("weekly:")))
    elif match := _INTERVAL.match(spec):
        count, unit = int(match[1]), match[2]
        interval = timedelta(minutes=count) if unit == "m" else timedelta(hours=count)
        if interval < MIN_INTERVAL:
            raise ToolError("a repeating reminder can be at most every 15 minutes")
        parsed = Repeat("every", interval=interval)
    else:
        raise ToolError(f"repeat {repeat!r} is not one of: {FORMS}")
    if between is None:
        return parsed
    if parsed.kind != "every":
        raise ToolError("between applies only to every:<N>m or every:<N>h")
    return Repeat("every", interval=parsed.interval, window=_parse_window(between))


def next_occurrence(repeat: Repeat, first: datetime, after: datetime, tz: ZoneInfo) -> datetime:
    """The first occurrence strictly after `after`."""
    # Two moments of one zone are compared by their wall clocks, which go back once a year.
    after = after.astimezone(UTC)
    if after < first:
        return first
    if repeat.kind == "every":
        return _next_interval(repeat, first, after, tz)
    at = first.astimezone(tz).timetz().replace(tzinfo=None)
    start = after.astimezone(tz).date()
    for offset in range(_HORIZON):
        day = start + timedelta(days=offset)
        if repeat.kind != "daily" and day.weekday() not in repeat.days:
            continue
        moment = datetime.combine(day, at, tzinfo=tz)
        if moment > after:
            return moment
    raise ToolError("no next occurrence found")  # unreachable: every rule has a day a week


def next_in_series(
    repeat: str | None,
    between: str | None,
    first: datetime,
    until: date | None,
    after: datetime,
    tz: ZoneInfo,
) -> datetime | None:
    """When something that may repeat is next due, or None when it doesn't or its series is
    over. Each is as it was kept."""
    if not repeat:
        return None
    moment = next_occurrence(parse_repeat(repeat, between), first, after, tz)
    return None if until and moment.astimezone(tz).date() > until else moment


def describe_repeat(repeat: Repeat, first: datetime, tz: ZoneInfo) -> str:
    at = f"{first.astimezone(tz):%H:%M}"
    match repeat.kind:
        case "daily":
            return f"every day at {at}"
        case "weekdays":
            return f"every weekday at {at}"
        case "weekly":
            days = ", ".join(DAY_NAMES[d].title() for d in sorted(repeat.days))
            return f"every {days} at {at}"
        case "every":
            text = f"every {_describe_interval(repeat.interval or MIN_INTERVAL)}"
            if repeat.window:
                begin, end = repeat.window
                text += f" from {begin:%H:%M} to {end:%H:%M}"
            return text


def _next_interval(repeat: Repeat, first: datetime, after: datetime, tz: ZoneInfo) -> datetime:
    interval = repeat.interval or MIN_INTERVAL
    if repeat.window is None:
        # Real time, in UTC: an interval is not stretched by a DST change.
        start = first.astimezone(UTC)
        return (start + ((after - start) // interval + 1) * interval).astimezone(tz)
    begin, end = repeat.window
    length = _window_length(begin, end)
    day = after.astimezone(tz).date() - _LOOKBACK
    for offset in range(_HORIZON):
        start = datetime.combine(day + timedelta(days=offset), begin, tzinfo=tz).astimezone(UTC)
        close = start + length
        if close <= after:
            continue
        steps = 0 if start > after else (after - start) // interval + 1
        moment = start + steps * interval
        if moment <= close:
            return moment.astimezone(tz)
    raise ToolError("no next occurrence found")  # unreachable: windows recur daily


def _window_length(begin: time, end: time) -> timedelta:
    today = date.min
    span = datetime.combine(today, end) - datetime.combine(today, begin)
    return span if span > timedelta(0) else span + timedelta(days=1)


def _parse_days(text: str) -> frozenset[int]:
    names = [n.strip() for n in text.split(",") if n.strip()]
    if not names or any(n[:3] not in DAY_NAMES for n in names):
        raise ToolError(f"weekly needs days such as weekly:mon,thu; use: {FORMS}")
    return frozenset(DAY_NAMES.index(n[:3]) for n in names)


def _parse_window(text: str) -> tuple[time, time]:
    match = _WINDOW.match(text.strip())
    if not match:
        raise ToolError(f"between {text!r} must look like 09:00-18:00")
    try:
        begin = time(int(match[1]), int(match[2]))
        end = time(int(match[3]), int(match[4]))
    except ValueError:
        raise ToolError(f"between {text!r} has an invalid time") from None
    if begin == end:
        raise ToolError("between needs a window, not a single time")
    return begin, end


def _describe_interval(interval: timedelta) -> str:
    minutes = int(interval.total_seconds() // 60)
    if minutes % 60:
        return f"{minutes} minutes"
    hours = minutes // 60
    return "hour" if hours == 1 else f"{hours} hours"
