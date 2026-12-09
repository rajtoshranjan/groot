"""Parsing the local date-times the model sends."""

from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from mcp.server.mcpserver.exceptions import ToolError


def parse_local(value: str, tz: ZoneInfo) -> datetime:
    try:
        moment = datetime.fromisoformat(value)
    except ValueError:
        raise ToolError(f"{value!r} is not an ISO 8601 date-time") from None
    if moment.tzinfo is None:
        return moment.replace(tzinfo=tz)
    return moment.astimezone(tz)


def window(start: str, end: str, tz: ZoneInfo, *, max_span: timedelta) -> tuple[datetime, datetime]:
    begin, finish = parse_local(start, tz), parse_local(end, tz)
    if finish <= begin:
        raise ToolError("end must be after start")
    if finish - begin > max_span:
        raise ToolError(f"the range may span at most {max_span.days} days")
    return begin, finish


def describe(begin: datetime, finish: datetime) -> str:
    return f"{begin:%a %d %b %Y %H:%M} to {finish:%a %d %b %Y %H:%M}"
