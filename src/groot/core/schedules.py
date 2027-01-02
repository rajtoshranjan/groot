"""What Groot will do later, as the user sees and changes it: Today on the board and
`groot schedules`.

These are the user's own clicks. Pausing one and doing it now are internal tools, so the
model can't.
"""

import json
from datetime import datetime
from typing import Any

from groot.core.actions import Follow
from groot.core.jobs.scheduled import ScheduledTasksJob
from groot.domain.schedules import CANCEL_SCHEDULED, SCHEDULE_TASK, SCHEDULES, VOUCH_FOR_TASK
from groot.errors import ToolError
from groot.storage.actions import PendingAction
from groot.tools.hub import SEPARATOR, ToolHub

ALL_TOOL = f"{SCHEDULES}{SEPARATOR}all_scheduled"
TURN_TOOL = f"{SCHEDULES}{SEPARATOR}turn_task"


def after_scheduling(hub: ToolHub) -> dict[str, Follow]:
    """What follows the user's yes to a task on a card: they have seen what it orders."""

    async def vouch(action: PendingAction, said: str, now: datetime) -> str:
        await hub.call_internal_json(VOUCH_FOR_TASK, {"id": json.loads(said)["scheduled"]["id"]})
        return said

    return {SCHEDULE_TASK: vouch}


class Schedules:
    def __init__(self, hub: ToolHub, job: ScheduledTasksJob) -> None:
        self._hub = hub
        self._job = job

    async def listing(self) -> dict[str, list[dict[str, Any]]]:
        """Those to come, the next first, and those that are over, the latest first."""
        if self._hub.lookup(ALL_TOOL) is None:
            return {"scheduled": [], "over": []}
        listed = await self._hub.call_internal_json(ALL_TOOL, {})
        for task in (*listed["scheduled"], *listed["over"]):
            task["running"] = task["id"] in self._job.doing
        return {"scheduled": listed["scheduled"], "over": listed["over"]}

    async def start(self, task_id: str) -> None:
        """Does one now. A repeating one is done again when it is due."""
        listed = await self.listing()
        if not any(task["id"] == task_id for task in (*listed["scheduled"], *listed["over"])):
            raise ToolError(f"there is no scheduled task {task_id!r}")
        if not self._job.start(task_id):
            raise ToolError("it is being done right now")

    async def turn(self, task_id: str, *, on: bool) -> None:
        await self._hub.call_internal_json(TURN_TOOL, {"id": task_id, "on": on})

    async def cancel(self, task_id: str) -> None:
        """Cancels one, and every time it would repeat."""
        await self._hub.call_user_json(CANCEL_SCHEDULED, {"id": task_id})
