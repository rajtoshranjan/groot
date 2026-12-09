"""Reminders: when one comes due, it is sent to you, once.

No model is involved: the text is what you asked to be reminded of, which the
reminders server already stripped of links. Where the channel can speak (the
macos one), each reminder is also read aloud; mail and briefings never are.
Runs that find nothing due are quiet, so a check every minute does not fill
the request log.
"""

from datetime import datetime

from groot.core.jobs.base import JobResult
from groot.notify.base import Notifier
from groot.tools.hub import ToolHub

DUE_TOOL = "reminders__due_reminders"
DELIVERED_TOOL = "reminders__mark_delivered"


class ReminderJob:
    def __init__(self, *, hub: ToolHub, notifier: Notifier, aloud: bool = True) -> None:
        self._hub = hub
        self._notifier = notifier
        self._aloud = aloud

    async def run(self, now: datetime) -> JobResult:
        if not self._notifier.enabled:
            return JobResult(summary="No notification channel configured.", quiet=True)
        due = (await self._hub.call_internal_json(DUE_TOOL, {}))["reminders"]
        if not due:
            return JobResult(summary="Nothing due.", tools_called=[DUE_TOOL], quiet=True)
        sent: list[str] = []
        try:
            for reminder in due:
                await self._notifier.send("Reminder", reminder["text"])
                sent.append(reminder["id"])
                if self._aloud:
                    await self._notifier.announce(f"Reminder: {reminder['text']}")
        finally:
            # Whatever went out is recorded even if a later send failed, so
            # nothing arrives twice; the rest is retried on the next run.
            if sent:
                await self._hub.call_internal_json(DELIVERED_TOOL, {"reminder_ids": sent})
        return JobResult(
            summary=f"{len(sent)} reminder(s) sent.", tools_called=[DUE_TOOL, DELIVERED_TOOL]
        )
