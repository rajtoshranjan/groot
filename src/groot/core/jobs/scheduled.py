"""What the user asked Groot to do later: each is done when its time has come, and they are
told how it went (docs/scheduled-tasks.md).

Each goes through `handle` as an event of its own, in the background and with the checks of
any question. So it may act: what the user's words ordered when they scheduled it runs, and
any other change waits for their yes. Every one is taken before it runs, so none is done
twice. One that failed before it changed anything is tried again twice; one that couldn't be
done three times in a row stops, and says so. What is looked at all day long is left alone
during quiet hours; one set for a time of its own is done then, as a reminder arrives.
"""

import asyncio
import logging
from collections.abc import Awaitable, Callable
from datetime import datetime, time
from typing import Any, TypeAlias

from groot.agent.loop import Outcome
from groot.core.actions import waiting_line
from groot.core.events import EventResult, ScheduledTask
from groot.core.jobs.base import JobResult, within
from groot.domain.schedules import SCHEDULES
from groot.errors import GrootError, TaskError
from groot.notify.base import Notifier
from groot.tools.hub import SEPARATOR, ToolHub

log = logging.getLogger(__name__)

DUE_TOOL = f"{SCHEDULES}{SEPARATOR}due_tasks"
BEGIN_TOOL = f"{SCHEDULES}{SEPARATOR}begin_task"
END_TOOL = f"{SCHEDULES}{SEPARATOR}end_task"
# Done side by side. The rest wait for a place, a minute at a time.
AT_ONCE = 2
_PAUSED = "It didn't work three times in a row, so I've paused it: see Today on the board."

Handle: TypeAlias = Callable[[ScheduledTask], Awaitable[EventResult]]


class ScheduledTasksJob:
    def __init__(
        self,
        *,
        hub: ToolHub,
        handle: Handle,
        notifier: Notifier,
        quiet_hours: tuple[time, time] | None,
    ) -> None:
        self._hub = hub
        self._handle = handle
        self._notifier = notifier
        self._quiet_hours = quiet_hours
        # Those being done now, by id.
        self._doing: dict[str, asyncio.Task[None]] = {}

    async def run(self, now: datetime) -> JobResult:
        """Starts what is due, and leaves it to end by itself: a long one holds up nothing."""
        quiet = JobResult(summary="Nothing due.", tools_called=[DUE_TOOL], quiet=True)
        if not self._notifier.enabled or self._hub.lookup(DUE_TOOL) is None:
            return quiet
        due = (await self._hub.call_internal_json(DUE_TOOL, {}))["tasks"]
        if self._quiet_hours and within(now.time(), *self._quiet_hours):
            due = [task for task in due if not task["often"]]
        due = [task["id"] for task in due if task["id"] not in self._doing]
        for task_id in due[: max(0, AT_ONCE - len(self._doing))]:
            self.start(task_id)
        return quiet

    @property
    def doing(self) -> frozenset[str]:
        """The ids of those that are being done now."""
        return frozenset(self._doing)

    def start(self, task_id: str) -> bool:
        """Does one now, whenever it is due. False when it is being done already."""
        if task_id in self._doing:
            return False
        work = asyncio.create_task(self._do(task_id))
        self._doing[task_id] = work
        work.add_done_callback(lambda _: self._doing.pop(task_id, None))
        return True

    async def close(self) -> None:
        """What is still being done is cut off: the user hears of it at the next start."""
        doing = tuple(self._doing.values())
        for work in doing:
            work.cancel()
        await asyncio.gather(*doing, return_exceptions=True)

    async def _do(self, task_id: str) -> None:
        try:
            task = await self._hub.call_internal_json(BEGIN_TOOL, {"id": task_id})
        except GrootError as exc:
            # Cancelled just now, or its list can't be read: then it is still due.
            log.warning("scheduled task %s could not begin (%s)", task_id, type(exc).__name__)
            return
        try:
            result = await self._handle(ScheduledTask(**task))
        except TaskError as exc:
            await self._failed(task, exc)
            return
        stopped = result.outcome == Outcome.STOPPED
        how = "ok" if result.outcome == Outcome.OK else "stopped" if stopped else "failed"
        # One that ran out of steps would again: it isn't tried once more.
        ended = await self._end(task, how=how)
        parts = ["" if stopped else result.answer]
        if result.proposals:
            parts.append(waiting_line(len(result.proposals)))
        if ended["paused"]:
            parts.append(_PAUSED)
        if said := "\n".join(part for part in parts if part):
            await self._tell(task["title"], "\n".join(filter(None, (said, result.note))))

    async def _failed(self, task: dict[str, Any], why: TaskError) -> None:
        log.warning("scheduled task %s failed", task["id"])
        ended = await self._end(task, how="failed", again=why.again)
        if ended["again"]:
            return
        more = f" {_PAUSED}" if ended["paused"] else ""
        await self._tell(task["title"], f"I couldn't do this: {why}{more}")

    async def _end(self, task: dict[str, Any], **how: object) -> dict[str, Any]:
        begun = {"id": task["id"], "mark": task["mark"]}
        try:
            return await self._hub.call_internal_json(END_TOOL, begun | how)
        except GrootError as exc:
            log.warning("how a scheduled task went could not be kept (%s)", type(exc).__name__)
            return {"again": False, "paused": False}

    async def _tell(self, title: str, text: str) -> None:
        try:
            await self._notifier.send(title, text)
        except GrootError as exc:
            # It is in Activity, and the conversation knows of it.
            log.warning("the user couldn't be told of a scheduled task: %s", exc)
