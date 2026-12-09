"""Reminders and to-dos: when one comes due, it is sent to you, once.

No model is involved: the text is what you asked to be reminded of (or said you
would do), which its server already stripped of links. Where the channel can
speak (the macos one), each is also read aloud; mail and briefings never are.
A repeating reminder moves on to its next time when it is marked delivered.
Runs that find nothing due are quiet, so a check every minute does not fill the
request log.
"""

from dataclasses import dataclass
from datetime import datetime

from groot.core.jobs.base import JobResult
from groot.notify.base import Notifier
from groot.tools.hub import ToolHub


@dataclass(frozen=True)
class _Feed:
    """One list the job delivers from: its internal tools and how items are titled."""

    due_tool: str
    key: str
    done_tool: str
    ids_argument: str
    title: str


REMINDERS = _Feed(
    "reminders__due_reminders", "reminders", "reminders__mark_delivered", "reminder_ids", "Reminder"
)
TODOS = _Feed("todos__due_todos", "todos", "todos__mark_nudged", "todo_ids", "To-do")


class ReminderJob:
    def __init__(self, *, hub: ToolHub, notifier: Notifier, aloud: bool = True) -> None:
        self._hub = hub
        self._notifier = notifier
        self._aloud = aloud

    async def run(self, now: datetime) -> JobResult:
        if not self._notifier.enabled:
            return JobResult(summary="No notification channel configured.", quiet=True)
        tools = [REMINDERS.due_tool, TODOS.due_tool]
        reminders = await self._deliver(REMINDERS, tools)
        todos = await self._deliver(TODOS, tools)
        if not reminders and not todos:
            return JobResult(summary="Nothing due.", tools_called=tools, quiet=True)
        return JobResult(
            summary=f"{reminders} reminder(s), {todos} to-do(s) sent.", tools_called=tools
        )

    async def _deliver(self, feed: _Feed, tools: list[str]) -> int:
        due = (await self._hub.call_internal_json(feed.due_tool, {}))[feed.key]
        sent: list[str] = []
        try:
            for item in due:
                await self._notifier.send(feed.title, item["text"])
                sent.append(item["id"])
                if self._aloud:
                    await self._notifier.announce(f"{feed.title}: {item['text']}")
        finally:
            # Whatever went out is recorded even if a later send failed, so
            # nothing arrives twice; the rest is retried on the next run.
            if sent:
                await self._hub.call_internal_json(feed.done_tool, {feed.ids_argument: sent})
                tools.append(feed.done_tool)
        return len(sent)
