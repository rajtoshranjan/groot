"""The timer: a second event source. Fires TimerEvents into handle(event).

Jobs don't wait for each other: a reminder is on time while a briefing is written. One
that still runs when it is due again is left to finish. A run missed while the machine
slept fires once on wake, not once per miss.
"""

import asyncio
import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import datetime, time, timedelta
from typing import TypeAlias
from zoneinfo import ZoneInfo

from groot.config import Settings
from groot.core.events import JobName, TimerEvent

log = logging.getLogger(__name__)

# Wake at least this often, so clock changes and sleep are noticed.
MAX_NAP = timedelta(minutes=1)
PURGE_AT = time(3, 0)
# A phone, or a computer that is shut down at night, is never there at that time.
PURGE_AFTER_START = timedelta(minutes=2)
REMINDER_CHECK = timedelta(minutes=1)
HEADS_UP_CHECK = timedelta(minutes=15)
MADE_TOOLS_CHECK = timedelta(minutes=1)
SCHEDULED_CHECK = timedelta(minutes=1)
# How often to look for something to learn: most looks find nothing and cost nothing.
LEARN_CHECK = timedelta(minutes=5)
SKILLS_CHECK = timedelta(minutes=1)
# What each device does for its own copy, or with what only it knows. All else only the
# master does (core/master.py).
ON_EVERY_DEVICE = frozenset({"purge", "skills"})
# How long a daily job stays due on a device that may yet become the master, and how often
# that is looked at.
OWED_FOR = timedelta(minutes=30)
OWED_CHECK = timedelta(seconds=20)
# What there is no use in looking for while nothing can show it.
SHOWN = frozenset({"reminders", "heads_up", "made_tools", "scheduled_tasks"})
# What waits for the rest of the day until one of the user's devices can show it.
WAITS_TO_BE_SHOWN = frozenset({"morning_briefing"})


@dataclass(frozen=True)
class Schedule:
    job: JobName
    daily_at: time | None = None
    every: timedelta | None = None
    # Also this long after each start.
    after_start: timedelta | None = None

    def first_after(self, start: datetime) -> datetime:
        usual = self.next_after(start)
        return usual if self.after_start is None else min(usual, start + self.after_start)

    def next_after(self, moment: datetime) -> datetime:
        if self.every is not None:
            return moment + self.every
        assert self.daily_at is not None
        tz = moment.tzinfo
        candidate = datetime.combine(moment.date(), self.daily_at, tzinfo=tz)
        if candidate <= moment:
            candidate = datetime.combine(
                moment.date() + timedelta(days=1), self.daily_at, tzinfo=tz
            )
        return candidate


def schedules_from(settings: Settings) -> list[Schedule]:
    schedules = [Schedule("purge", daily_at=PURGE_AT, after_start=PURGE_AFTER_START)]
    if settings.briefing_time:
        schedules.append(
            Schedule("morning_briefing", daily_at=time.fromisoformat(settings.briefing_time))
        )
    if settings.alert_interval_minutes > 0:
        schedules.append(
            Schedule("mail_alerts", every=timedelta(minutes=settings.alert_interval_minutes))
        )
    schedules.append(Schedule("reminders", every=REMINDER_CHECK))
    schedules.append(Schedule("scheduled_tasks", every=SCHEDULED_CHECK))
    if settings.heads_ups_per_day > 0:
        schedules.append(Schedule("heads_up", every=HEADS_UP_CHECK))
    if settings.make_tools:
        schedules.append(Schedule("made_tools", every=MADE_TOOLS_CHECK))
    if settings.learns:
        schedules.append(Schedule("learn", every=LEARN_CHECK))
    if settings.learn_skills:
        schedules.append(Schedule("skills", every=SKILLS_CHECK))
    return schedules


Fire: TypeAlias = Callable[[TimerEvent], Awaitable[object]]


class Scheduler:
    def __init__(
        self,
        fire: Fire,
        schedules: list[Schedule],
        tz: ZoneInfo,
        *,
        leads: Callable[[], bool] = lambda: True,
        shows: Callable[[], bool] = lambda: True,
        shows_later: Callable[[], bool] = lambda: False,
        ran: Callable[[JobName, datetime], bool] = lambda job, since: False,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
        clock: Callable[[ZoneInfo], datetime] = datetime.now,
    ) -> None:
        """`leads` says whether this device does what must happen once, `shows` whether a
        notification can arrive anywhere right now, `shows_later` whether one of the devices
        that are away could show it, and `ran` whether any of the user's devices has done a
        job since a time."""
        self._fire = fire
        self._schedules = schedules
        self._tz = tz
        self._leads = leads
        self._shows = shows
        self._shows_later = shows_later
        self._ran = ran
        self._running: dict[JobName, asyncio.Task[None]] = {}
        # Daily jobs this device couldn't do when they were due: since when they were, and
        # when that was first seen.
        self._owed: dict[Schedule, tuple[datetime, datetime]] = {}
        self._sleep = sleep
        self._clock = clock

    def now(self) -> datetime:
        return self._clock(self._tz)

    @property
    def busy(self) -> bool:
        return any(not task.done() for task in self._running.values())

    async def run(self) -> None:
        due = {s: s.first_after(self.now()) for s in self._schedules}
        for schedule, when in due.items():
            log.info("timer: %s next at %s", schedule.job, when.isoformat(timespec="minutes"))
        running = self._running
        try:
            while due:
                schedule, when = min(due.items(), key=lambda item: item[1])
                wait = (when - self.now()).total_seconds()
                if wait > 0:
                    await self._sleep(min(wait, MAX_NAP.total_seconds()))
                    continue
                due[schedule] = schedule.next_after(self.now())
                if schedule.job in SHOWN and not self._shows():
                    continue
                if schedule.job not in ON_EVERY_DEVICE and not self._leads():
                    if self._still_owed(schedule, when):
                        due[schedule] = self.now() + OWED_CHECK
                    continue
                if schedule.job in WAITS_TO_BE_SHOWN and not self._shows() and self._shows_later():
                    if self._still_today(schedule, when):
                        due[schedule] = self.now() + OWED_CHECK
                    continue
                owed = self._owed.pop(schedule, None)
                if owed is not None and self._ran(schedule.job, owed[0]):
                    continue
                before = running.get(schedule.job)
                if before is None or before.done():
                    running[schedule.job] = asyncio.create_task(self._run_job(schedule.job))
        finally:
            for task in running.values():
                task.cancel()
            await asyncio.gather(*running.values(), return_exceptions=True)

    def _still_owed(self, schedule: Schedule, when: datetime) -> bool:
        """Whether this device should look again whether a daily job is its to do: the
        master may just have gone."""
        if schedule.daily_at is None:
            return False
        _, seen = self._owed.setdefault(schedule, (when, self.now()))
        if self.now() - seen < OWED_FOR:
            return True
        del self._owed[schedule]
        return False

    def _still_today(self, schedule: Schedule, when: datetime) -> bool:
        """Whether something to show is still worth showing once a device can."""
        was_due, _ = self._owed.setdefault(schedule, (when, self.now()))
        if self.now().date() == was_due.date():
            return True
        del self._owed[schedule]
        return False

    async def _run_job(self, job: JobName) -> None:
        try:
            await self._fire(TimerEvent(job=job))
        except Exception:
            # A failed job must not stop the timer; the request log records it.
            log.exception("timer job %s failed", job)
