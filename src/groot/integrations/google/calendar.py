"""Google Calendar through Google's official Calendar MCP server.

Swappable: if the MCP server ever rejects your account type, a Workspace CLI
implementation of CalendarSource replaces this file and nothing else changes.
"""

from datetime import date, datetime
from typing import Any
from zoneinfo import ZoneInfo

from groot.domain.calendar import HOLD_MARKER, HOLD_PREFIX, Attendee, CalendarEvent
from groot.errors import ToolError
from groot.integrations.google.mcp import GoogleMCP, GoogleSession

PAGE_SIZE = 250
MAX_PAGES = 4


class GoogleCalendarSource:
    def __init__(self, mcp: GoogleMCP, calendar_id: str, tz: ZoneInfo) -> None:
        self._mcp = mcp
        self._calendar_id = calendar_id
        self._tz = tz

    async def list_events(
        self, start: datetime, end: datetime, query: str | None = None
    ) -> list[CalendarEvent]:
        async with self._mcp.session() as session:
            raw = await list_raw_events(session, self._calendar_id, start, end, self._tz, query)
        return [parse_event(item, self._tz) for item in raw]


class GoogleHoldCalendar:
    """Holds on the assistant account's own calendar, which is shared with you."""

    def __init__(self, mcp: GoogleMCP, calendar_id: str, tz: ZoneInfo) -> None:
        self._mcp = mcp
        self._calendar_id = calendar_id
        self._tz = tz

    async def create_hold(self, title: str, start: datetime, end: datetime) -> CalendarEvent:
        async with self._mcp.session() as session:
            created = await session.call(
                "create_event",
                {
                    "calendarId": self._calendar_id,
                    "summary": f"{HOLD_PREFIX}{title}",
                    "startTime": local_iso(start),
                    "endTime": local_iso(end),
                    "timeZone": self._tz.key,
                    "description": HOLD_MARKER,
                    "notificationLevel": "NONE",
                },
            )
        return parse_event(created, self._tz)

    async def delete_hold(self, event_id: str) -> None:
        async with self._mcp.session() as session:
            event = await session.call(
                "get_event", {"calendarId": self._calendar_id, "eventId": event_id}
            )
            # Only ever delete what Groot created.
            if HOLD_MARKER not in (event.get("description") or ""):
                raise ToolError(f"event {event_id} is not a Groot hold")
            await session.call(
                "delete_event",
                {"calendarId": self._calendar_id, "eventId": event_id, "notificationLevel": "NONE"},
            )

    async def list_holds(self, start: datetime, end: datetime) -> list[CalendarEvent]:
        async with self._mcp.session() as session:
            raw = await list_raw_events(session, self._calendar_id, start, end, self._tz, None)
        return [
            parse_event(item, self._tz)
            for item in raw
            if HOLD_MARKER in (item.get("description") or "")
        ]


async def list_raw_events(
    session: GoogleSession,
    calendar_id: str,
    start: datetime,
    end: datetime,
    tz: ZoneInfo,
    query: str | None,
) -> list[dict[str, Any]]:
    events: list[dict[str, Any]] = []
    page_token: str | None = None
    for _ in range(MAX_PAGES):
        # Google wants local times with no offset, plus the zone they are in.
        arguments: dict[str, Any] = {
            "calendarId": calendar_id,
            "startTime": local_iso(start),
            "endTime": local_iso(end),
            "timeZone": tz.key,
            "orderBy": "startTime",
            "pageSize": PAGE_SIZE,
        }
        if query:
            arguments["fullText"] = query
        if page_token:
            arguments["pageToken"] = page_token
        page = await session.call("list_events", arguments)
        events.extend(page.get("events", []))
        page_token = page.get("nextPageToken")
        if not page_token:
            break
    return events


def local_iso(moment: datetime) -> str:
    return moment.strftime("%Y-%m-%dT%H:%M:%S")


def parse_event(raw: dict[str, Any], tz: ZoneInfo) -> CalendarEvent:
    """Map one Google event to CalendarEvent, keeping only what the model may see."""
    return CalendarEvent(
        id=raw["id"],
        title=raw.get("summary") or "(no title)",
        start=_parse_when(raw["start"], tz),
        end=_parse_when(raw["end"], tz),
        status=raw.get("status", "confirmed"),
        location=raw.get("location"),
        attendees=[
            Attendee(
                email=a["email"],
                name=a.get("displayName"),
                response=a.get("responseStatus"),
                organizer=a.get("organizer", False),
                is_me=a.get("self", False),
            )
            for a in raw.get("attendees", [])
        ],
    )


def _parse_when(value: dict[str, Any], tz: ZoneInfo) -> datetime | date:
    if "dateTime" not in value:
        return date.fromisoformat(value["date"])
    moment = datetime.fromisoformat(value["dateTime"])
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=ZoneInfo(value["timeZone"]) if "timeZone" in value else tz)
    return moment.astimezone(tz)
