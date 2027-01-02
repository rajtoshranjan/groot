"""The schedules server: "every weekday at 8, tell me what came in overnight that needs me".

A reminder only says something, and a made tool only runs its script. What is kept here Groot
does itself at that time, with the tools it has then (core/jobs/scheduled.py). Keeping one
changes only Groot's own list, so the registry marks these private_write and asked_only.
What carries a task out is internal: it is taken before it runs, so nothing runs twice.
"""

from dataclasses import replace
from datetime import date, datetime, timedelta
from typing import Any, Literal, TypeAlias
from zoneinfo import ZoneInfo

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError

from groot.domain.text import truncate
from groot.servers.local import LocalServer
from groot.servers.reminders.recurrence import describe_repeat, next_in_series, parse_repeat
from groot.servers.schedules.store import Scheduled, ScheduleStore
from groot.servers.timeutil import parse_local

TITLE_CHARS = 80
TASK_CHARS = 1_500
MAX_TASKS = 30
MAX_AHEAD = timedelta(days=366)
GRACE = timedelta(minutes=1)
# A try that failed is made again this much later, so often, before that time is given up.
TRY_AGAIN = timedelta(minutes=10)
TRIES = 3
# Times in a row that are given up before the task stops.
MAX_FAILURES = 3
# One that is done this much after its time is told so: it may be no use any more.
LATE = timedelta(hours=1)

Ended: TypeAlias = Literal["ok", "stopped", "failed"]


def build_server(
    store: ScheduleStore, *, tz: ZoneInfo, retention: timedelta, runs: bool = True
) -> MCPServer:
    """`runs`: whether anything carries the tasks out (the timer is on)."""
    server = LocalServer("schedules", instructions="What the user asked Groot to do later.")

    def now() -> datetime:
        return datetime.now(tz)

    def kept(task_id: str) -> Scheduled:
        found = store.get(task_id)
        if found is None:
            raise ToolError(f"no scheduled task {task_id!r}")
        return found

    def following(task: Scheduled, after: datetime) -> datetime | None:
        """When a repeating one is next due, or None once its series is over."""
        return next_in_series(task.repeat, task.between, task.first_at, task.until, after, tz)

    def words(moment: datetime | None) -> str:
        return f"{moment.astimezone(tz):%a %d %b %Y %H:%M}" if moment else ""

    def shown(task: Scheduled) -> dict[str, Any]:
        item: dict[str, Any] = {"id": task.id, "title": task.title, "task": task.task}
        if task.due_at is not None:
            item["next"] = words(task.due_at)
        if task.repeat:
            rule = parse_repeat(task.repeat, task.between)
            item["repeats"] = describe_repeat(rule, task.first_at, tz)
            if task.until:
                item["until"] = task.until.isoformat()
        if task.last_at is not None:
            item["last"] = f"{words(task.last_at)}, {task.last}"
        if task.paused:
            item["paused"] = True
        return item

    @server.tool()
    def schedule_task(
        title: str,
        task: str,
        at: str,
        repeat: str | None = None,
        until: str | None = None,
        between: str | None = None,
        id: str | None = None,
    ) -> dict[str, Any]:
        """Do something for the user later, by yourself, and tell them how it went.

        For what needs you at that time: looking something up, judging it, writing it up,
        acting on it. To only be told something, set a reminder; when a made tool does it
        all, schedule_tool.

        `title` heads the message they get. `task` is what to do, in the user's words and
        with every detail they gave: you will see nothing else of this conversation. Say in
        it when they want to hear nothing. `at` is the first time: a local ISO 8601
        date-time with no offset. `repeat`, `until` and `between` work as for reminders.
        To change one, pass its `id` with everything as it should be. At that time nobody is
        at the Mac, so it can't use the computer tools, and a change they didn't order
        waits for their yes.
        """
        if not runs:
            raise ToolError(
                "nothing runs on a timer here: it takes a computer of theirs with Schedule turned "
                "on in Settings (it runs briefings, reminders and these)"
            )
        heading = truncate(" ".join(title.split()), TITLE_CHARS)
        what = task.strip()
        if not heading or not what:
            raise ToolError("title and task must not be empty")
        if len(what) > TASK_CHARS:
            raise ToolError(f"task may have at most {TASK_CHARS} characters")
        before = kept(id) if id else None
        if before is None and len(store.to_come()) >= MAX_TASKS:
            raise ToolError(f"at most {MAX_TASKS} scheduled tasks: cancel one first")
        moment, last = parse_local(at, tz), _date(until) if until else None
        if moment < now() - GRACE:
            raise ToolError("it cannot start in the past")
        if moment > now() + MAX_AHEAD:
            raise ToolError("it can start at most a year ahead")
        if repeat:
            parse_repeat(repeat, between)
        elif between or last:
            raise ToolError("until and between apply only with repeat")
        if last and last < moment.astimezone(tz).date():
            raise ToolError("until must not be before the first time")
        saved = Scheduled(
            id=before.id if before else store.new_id(),
            title=heading,
            task=what,
            due_at=moment,
            first_at=moment,
            created_at=before.created_at if before else now(),
            repeat=repeat,
            between=between,
            until=last,
            last_at=before.last_at if before else None,
            last=before.last if before else "",
            vouched=before.vouched if before else "",
        )
        store.save(saved)
        return {"scheduled": shown(saved)}

    @server.tool()
    def list_scheduled() -> dict[str, Any]:
        """List what the user asked you to do later, the next first, with ids."""
        return {"scheduled": [shown(task) for task in store.to_come()]}

    @server.tool()
    def cancel_scheduled(id: str) -> dict[str, Any]:
        """Cancel a scheduled task, and all its repeats. Runs straight away."""
        if not store.remove(id):
            raise ToolError(f"no scheduled task {id!r}")
        return {"cancelled": id}

    # Groot's own jobs and the user's clicks

    @server.tool()
    def all_scheduled() -> dict[str, Any]:
        """Internal: those to come, and those that are over and still kept."""

        def listed(task: Scheduled) -> dict[str, Any]:
            due, last = (
                moment.astimezone(tz).isoformat() if moment else None
                for moment in (task.due_at, task.last_at)
            )
            return shown(task) | {
                "due_at": due,
                "last_at": last,
                "last": task.last,
                "paused": task.paused,
            }

        return {
            "scheduled": [listed(task) for task in store.to_come()],
            "over": [listed(task) for task in store.over()],
        }

    @server.tool()
    def due_tasks() -> dict[str, Any]:
        """Internal: those whose time has come. `often`: it repeats within the day."""
        return {
            "tasks": [
                {"id": task.id, "often": (task.repeat or "").startswith("every:")}
                for task in store.due(now())
            ]
        }

    @server.tool()
    def begin_task(id: str) -> dict[str, Any]:
        """Internal: take one to carry out now. It moves to its next time first, so that
        none is done twice, skipping any missed while the Mac slept."""
        task, moment = kept(id), now()
        early = task.due_at is not None and task.due_at > moment
        if not (early and task.repeat):
            store.save(replace(task, due_at=following(task, moment)))
        # One that comes again within the day is no use late, and may have waited for the
        # end of quiet hours.
        once = not (task.repeat or "").startswith("every:")
        late = once and task.due_at is not None and moment - task.due_at > LATE
        return {
            "id": task.id,
            "title": task.title,
            "task": task.task,
            "last": words(task.last_at),
            "late": words(task.due_at) if late else "",
            "sure": task.sure,
            "mark": kept(id).mark,
        }

    @server.tool()
    def end_task(id: str, how: Ended, mark: str, again: bool = False) -> dict[str, Any]:
        """Internal: how it went. `again`: nothing of it was done, so it can be tried again,
        unless the user has changed it since it began, by the `mark` it had then."""
        task, moment = store.get(id), now()
        if task is None:
            return {"again": False, "paused": False}  # cancelled while it ran
        ended = replace(task, last_at=moment, last=how, tries=0, failures=0)
        if how != "failed" or task.mark != mark:
            store.save(ended)
            return {"again": False, "paused": False}
        soon = moment + TRY_AGAIN
        if again and task.tries + 1 < TRIES and (task.due_at is None or task.due_at > soon):
            store.save(replace(task, due_at=soon, tries=task.tries + 1))
            return {"again": True, "paused": False}
        failures = task.failures + 1
        paused = task.due_at is not None and failures >= MAX_FAILURES
        store.save(replace(ended, failures=failures, paused=paused))
        return {"again": False, "paused": paused}

    @server.tool()
    def turn_task(id: str, on: bool) -> dict[str, Any]:
        """Internal: the user pauses one, or has it go on."""
        task = kept(id)
        if task.due_at is None:
            raise ToolError("it is over: schedule it again")
        due: datetime | None = task.due_at
        if on and task.due_at < now():
            # What it missed while it was paused is not made up for: with no time left in its
            # series it is over.
            due = following(task, now()) if task.repeat else now()
        store.save(replace(task, paused=not on, due_at=due, failures=0, tries=0))
        return {"id": id}

    @server.tool()
    def vouch_for_task(id: str) -> dict[str, Any]:
        """Internal: the user typed or confirmed what it says, as it says it now."""
        task = kept(id)
        store.save(replace(task, vouched=task.digest))
        return {"id": id}

    @server.tool()
    def purge_over() -> dict[str, Any]:
        """Internal: drop what was over longer ago than the retention."""
        return {"purged": store.purge(now() - retention)}

    return server


def _date(value: str) -> date:
    try:
        return date.fromisoformat(value)
    except ValueError:
        raise ToolError(f"{value!r} is not a date (YYYY-MM-DD)") from None
