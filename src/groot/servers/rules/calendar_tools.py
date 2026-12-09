"""Calendar read tools: your calendar, filtered through the rulebook."""

from datetime import datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError

from groot.domain.calendar import CalendarEvent, CalendarSource
from groot.servers.rules.rulebook.calendar import apply_rules
from groot.servers.rules.timeutil import describe, window

MAX_RANGE = timedelta(days=62)


def register_calendar_tools(server: MCPServer, source: CalendarSource, tz: ZoneInfo) -> None:
    @server.tool()
    async def schedule(start: str, end: str) -> dict[str, Any]:
        """List the user's events that overlap a time range.

        Use for questions like "what's on tomorrow" or "am I free Thursday 3-5".
        `start` and `end` are local ISO 8601 date-times with no offset, for
        example 2026-12-10T00:00:00. The range may span at most 62 days.
        """
        span = window(start, end, tz, max_span=MAX_RANGE)
        return _respond(await source.list_events(*span), span)

    @server.tool()
    async def find_events(query: str, start: str, end: str) -> dict[str, Any]:
        """Find events in a time range that mention a person, title word or place.

        Use for questions like "when is my next meeting with Ariel": search
        forward from now. `query` matches titles, attendees and locations.
        `start` and `end` are local ISO 8601 date-times with no offset. The
        range may span at most 62 days.
        """
        if not query.strip():
            raise ToolError("query must not be empty")
        span = window(start, end, tz, max_span=MAX_RANGE)
        return _respond(await source.list_events(*span, query=query.strip()), span)


def _respond(events: list[CalendarEvent], span: tuple[datetime, datetime]) -> dict[str, Any]:
    result = apply_rules(events)
    response: dict[str, Any] = {
        "range": describe(*span),
        "events": [event.for_model() for event in result.kept],
    }
    if result.dropped:
        response["hidden_by_rules"] = result.dropped
    return response
