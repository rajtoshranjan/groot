"""What the user asked Groot to do at a later time: what the loop, the jobs and the server
share (docs/scheduled-tasks.md)."""

from dataclasses import dataclass

SCHEDULES = "schedules"
SCHEDULE_TASK = f"{SCHEDULES}__schedule_task"
LIST_SCHEDULED = f"{SCHEDULES}__list_scheduled"
CANCEL_SCHEDULED = f"{SCHEDULES}__cancel_scheduled"
# Internal: the user's own words, or their yes, are behind what a task orders.
VOUCH_FOR_TASK = f"{SCHEDULES}__vouch_for_task"
# What the model answers a scheduled task with when the user wants to hear nothing of it.
NOTHING_TO_TELL = "[nothing to tell]"


@dataclass(frozen=True)
class Alone:
    """A task Groot does by itself now, because the user asked for it earlier."""

    id: str
    title: str
    # When it was last done, in words. Empty: never.
    last: str = ""
    # When it was due, if that is long past.
    late: str = ""
