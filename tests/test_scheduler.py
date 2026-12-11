from datetime import datetime, time, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from groot.config import Settings
from groot.core.events import TimerEvent
from groot.core.scheduler import Schedule, Scheduler, schedules_from
from tests.conftest import IST

pytestmark = pytest.mark.anyio


def at(day: int, hour: int, minute: int = 0) -> datetime:
    return datetime(2026, 12, day, hour, minute, tzinfo=IST)


@pytest.mark.parametrize(
    ("now", "expected"),
    [
        (at(9, 6), at(9, 7, 30)),
        (at(9, 7, 30), at(10, 7, 30)),
        (at(9, 23), at(10, 7, 30)),
    ],
)
def test_daily_schedule_is_today_if_still_ahead_else_tomorrow(
    now: datetime, expected: datetime
) -> None:
    # Arrange
    briefing = Schedule("morning_briefing", daily_at=time(7, 30))

    # Act
    result = briefing.next_after(now)

    # Assert
    assert result == expected


def test_interval_schedule() -> None:
    # Arrange
    alerts = Schedule("mail_alerts", every=timedelta(minutes=10))

    # Act
    result = alerts.next_after(at(9, 6))

    # Assert
    assert result == at(9, 6, 10)


def test_schedules_from_settings(tmp_path: Path) -> None:
    # Arrange
    settings = Settings(
        timezone="Asia/Kolkata",
        data_dir=tmp_path,
        briefing_time="06:45",
        alert_interval_minutes=0,
        _env_file=None,
    )

    # Act
    jobs = {s.job: s for s in schedules_from(settings)}

    # Assert
    assert set(jobs) == {"purge", "morning_briefing"}
    assert jobs["morning_briefing"].daily_at == time(6, 45)


def test_reminders_are_checked_only_with_a_channel(tmp_path: Path) -> None:
    # Arrange
    settings = Settings(
        timezone="Asia/Kolkata", data_dir=tmp_path, notify_channel="macos", _env_file=None
    )

    # Act
    jobs = {s.job: s for s in schedules_from(settings)}

    # Assert
    assert jobs["reminders"].every == timedelta(minutes=1)


class FakeClock:
    def __init__(self, start: datetime) -> None:
        self.now = start

    def __call__(self, tz: ZoneInfo) -> datetime:
        return self.now.astimezone(tz)

    async def sleep(self, seconds: float) -> None:
        self.now += timedelta(seconds=seconds)


async def test_runs_jobs_on_time_and_survives_a_failing_job() -> None:
    # Arrange
    clock = FakeClock(at(9, 7, 0))
    fired: list[tuple[str, datetime]] = []

    async def fire(event: TimerEvent) -> None:
        fired.append((event.job, clock.now))
        if len(fired) == 5:
            raise SystemExit  # ends the test: the scheduler catches only Exception
        if event.job == "mail_alerts":
            raise RuntimeError("Telegram is down")

    scheduler = Scheduler(
        fire,
        [
            Schedule("morning_briefing", daily_at=time(7, 30)),
            Schedule("mail_alerts", every=timedelta(minutes=10)),
        ],
        IST,
        sleep=clock.sleep,
        clock=clock,
    )

    # Act
    with pytest.raises(SystemExit):
        await scheduler.run()

    # Assert
    assert fired == [
        ("mail_alerts", at(9, 7, 10)),
        ("mail_alerts", at(9, 7, 20)),
        ("morning_briefing", at(9, 7, 30)),
        ("mail_alerts", at(9, 7, 30)),
        ("mail_alerts", at(9, 7, 40)),
    ]


async def test_missed_runs_fire_once_after_sleep() -> None:
    # Arrange
    clock = FakeClock(at(9, 7, 0))
    fired: list[datetime] = []
    naps = 0

    async def sleep(seconds: float) -> None:
        nonlocal naps
        naps += 1
        # The laptop sleeps through the night on the first nap.
        clock.now += timedelta(hours=26) if naps == 1 else timedelta(seconds=seconds)

    async def fire(event: TimerEvent) -> None:
        fired.append(clock.now)
        if len(fired) == 2:
            raise SystemExit

    scheduler = Scheduler(
        fire, [Schedule("morning_briefing", daily_at=time(7, 30))], IST, sleep=sleep, clock=clock
    )

    # Act
    with pytest.raises(SystemExit):
        await scheduler.run()

    # Assert
    # One catch-up run on waking, then back on the daily rhythm.
    assert fired == [at(10, 9, 0), at(11, 7, 30)]
