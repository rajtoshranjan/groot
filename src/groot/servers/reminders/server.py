"""The reminders server: "remind me to send the budget on Friday at 5".

Creating and cancelling change only Groot's own list, so the registry marks them
private_write and they run without a confirmation step. `due_reminders` and `mark_delivered` are
internal: Groot's reminders job calls them, the model never sees them.
"""

from datetime import datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError

from groot.domain.text import strip_links, truncate
from groot.servers.reminders.store import Reminder, ReminderStore
from groot.servers.timeutil import parse_local

TEXT_LIMIT = 200
MAX_AHEAD = timedelta(days=366)
GRACE = timedelta(minutes=1)


def build_server(store: ReminderStore, *, tz: ZoneInfo, retention: timedelta) -> MCPServer:
    server = MCPServer("reminders", instructions="Reminders the user asked for.")

    def shown(reminder: Reminder) -> dict[str, Any]:
        return {
            "id": reminder.id,
            "text": reminder.text,
            "at": f"{reminder.due_at.astimezone(tz):%a %d %b %Y %H:%M}",
        }

    @server.tool()
    def create_reminder(text: str, at: str) -> dict[str, Any]:
        """Remind the user of something at a local date-time. Needs their confirmation.

        `text` is what they will be reminded of, in their words ("send the budget
        to Ariel"). `at` is a local ISO 8601 date-time with no offset, within a
        year from now.
        """
        clean = truncate(strip_links(" ".join(text.split())), TEXT_LIMIT)
        if not clean:
            raise ToolError("text must not be empty")
        now = datetime.now(tz)
        moment = parse_local(at, tz)
        if moment < now - GRACE:
            raise ToolError("a reminder cannot be in the past")
        if moment > now + MAX_AHEAD:
            raise ToolError("a reminder can be at most a year ahead")
        return {"created": shown(store.add(clean, moment, now))}

    @server.tool()
    def list_reminders() -> dict[str, Any]:
        """List the user's upcoming reminders, soonest first, with their ids."""
        return {"reminders": [shown(r) for r in store.upcoming()]}

    @server.tool()
    def cancel_reminder(reminder_id: str) -> dict[str, Any]:
        """Cancel an upcoming reminder by id. Needs the user's confirmation."""
        if not store.cancel(reminder_id):
            raise ToolError(f"no upcoming reminder {reminder_id!r}")
        return {"cancelled": reminder_id}

    @server.tool()
    def due_reminders() -> dict[str, Any]:
        """Internal: reminders whose time has come and that were not delivered yet."""
        return {"reminders": [shown(r) for r in store.due(datetime.now(tz))]}

    @server.tool()
    def mark_delivered(reminder_ids: list[str]) -> dict[str, Any]:
        """Internal: record that these reminders reached the user."""
        now = datetime.now(tz)
        store.mark_delivered(reminder_ids, now, keep_until=now - retention)
        return {"delivered": reminder_ids}

    return server
