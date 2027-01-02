"""The reminders still to come as the user's clients see them: list, and cancel one.

These are the user's own clicks, so they go through the hub's direct-call path,
which allows only read and private_write tools.
"""

from datetime import datetime
from typing import Any

from groot.tools.hub import ToolHub

LIST_TOOL = "reminders__list_reminders"
CANCEL_TOOL = "reminders__cancel_reminder"
DATED_TODOS = "todos__dated_todos"
# After every to-do there can be.
FAR_OFF = "2999-12-31T00:00:00"


class ReminderList:
    def __init__(self, hub: ToolHub) -> None:
        self._hub = hub

    async def upcoming(self) -> list[dict[str, Any]]:
        listed: list[dict[str, Any]] = (await self._hub.call_user_json(LIST_TOOL, {}))["reminders"]
        return listed

    async def next_at(self) -> datetime | None:
        """When Groot next has something to say that a time was set for: a reminder, or a
        to-do that is due."""
        times = []
        if self._hub.lookup(LIST_TOOL) is not None:
            times += [reminder["due_at"] for reminder in await self.upcoming()]
        if self._hub.lookup(DATED_TODOS) is not None:
            before: dict[str, object] = {"before": FAR_OFF}
            found = await self._hub.call_internal_json(DATED_TODOS, before)
            times += [todo["due"] for todo in found["todos"] if not todo["nudged"]]
        return min(map(datetime.fromisoformat, times), default=None)

    async def cancel(self, reminder_id: str) -> None:
        """Cancel one, and with it every time it would repeat. Raises ToolError when
        there is no such reminder to come."""
        await self._hub.call_user_json(CANCEL_TOOL, {"reminder_id": reminder_id})
