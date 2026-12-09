"""The timer: a second event source (Phase 4). Fires TimerEvents into handle(event).

A run missed while the machine slept fires once on wake, not once per miss.
"""

import asyncio
import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo

from groot.config import Settings
from groot.core.events import JobName, TimerEvent

log = logging.getLogger(__name__)

# Wake at least this often, so clock changes and sleep are noticed.
MAX_NAP = timedelta(minutes=1)
PURGE_AT = time(3, 0)
REMINDER_CHECK = timedelta(minutes=1)


@dataclass(frozen=True)
class Schedule:
    job: JobName
    daily_at: time | None = None
    every: timedelta | None = None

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
    schedules = [Schedule("purge", daily_at=PURGE_AT)]
    if settings.briefing_time:
        schedules.append(
            Schedule("morning_briefing", daily_at=time.fromisoformat(settings.briefing_time))
        )
    if settings.alert_interval_minutes > 0:
        schedules.append(
            Schedule("mail_alerts", every=timedelta(minutes=settings.alert_interval_minutes))
        )
    if settings.notify_channel != "none":
        # Reminders need somewhere to arrive.
        schedules.append(Schedule("reminders", every=REMINDER_CHECK))
    return schedules


type Fire = Callable[[TimerEvent], Awaitable[object]]


class Scheduler:
    def __init__(
        self,
        fire: Fire,
        schedules: list[Schedule],
        tz: ZoneInfo,
        *,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
        clock: Callable[[ZoneInfo], datetime] = datetime.now,
    ) -> None:
        self._fire = fire
        self._schedules = schedules
        self._tz = tz
        self._sleep = sleep
        self._clock = clock

    def now(self) -> datetime:
        return self._clock(self._tz)

    async def run(self) -> None:
        due = {s: s.next_after(self.now()) for s in self._schedules}
        while due:
            schedule, when = min(due.items(), key=lambda item: item[1])
            wait = (when - self.now()).total_seconds()
            if wait > 0:
                await self._sleep(min(wait, MAX_NAP.total_seconds()))
                continue
            await self._run_job(schedule.job)
            due[schedule] = schedule.next_after(self.now())

    async def _run_job(self, job: JobName) -> None:
        try:
            await self._fire(TimerEvent(job=job))
        except Exception:
            # A failed job must not stop the timer; the request log records it.
            log.exception("timer job %s failed", job)
