from datetime import date, datetime
from zoneinfo import ZoneInfo

import pytest
from mcp.server.mcpserver.exceptions import ToolError

from groot.servers.reminders.recurrence import describe_repeat, next_occurrence, parse_repeat
from tests.conftest import IST


def test_parse_rejects_unknown_form() -> None:
    with pytest.raises(ToolError, match="weekdays"):
        parse_repeat("fortnightly")


def test_parse_rejects_short_interval() -> None:
    with pytest.raises(ToolError, match="15 minutes"):
        parse_repeat("every:10m")


def test_between_only_for_intervals() -> None:
    with pytest.raises(ToolError, match="between"):
        parse_repeat("daily", "09:00-18:00")


def test_bad_window() -> None:
    with pytest.raises(ToolError, match="09:00-18:00"):
        parse_repeat("every:1h", "9 to 6")


def test_weekdays_skip_weekend() -> None:
    first = datetime(2026, 12, 11, 9, 0, tzinfo=IST)  # a Friday
    nxt = next_occurrence(parse_repeat("weekdays"), first, first, IST)
    assert nxt == datetime(2026, 12, 14, 9, 0, tzinfo=IST)


def test_weekly_days() -> None:
    first = datetime(2026, 12, 7, 18, 30, tzinfo=IST)  # a Monday
    nxt = next_occurrence(parse_repeat("weekly:mon,thu"), first, first, IST)
    assert nxt == datetime(2026, 12, 10, 18, 30, tzinfo=IST)


def test_daily_keeps_wall_clock_across_dst() -> None:
    london = ZoneInfo("Europe/London")
    first = datetime(2027, 3, 27, 9, 0, tzinfo=london)
    nxt = next_occurrence(parse_repeat("daily"), first, first, london).astimezone(london)
    assert (nxt.date(), nxt.hour, nxt.minute) == (date(2027, 3, 28), 9, 0)


def test_interval_skips_missed() -> None:
    first = datetime(2026, 12, 9, 10, 0, tzinfo=IST)
    after = datetime(2026, 12, 9, 15, 30, tzinfo=IST)
    nxt = next_occurrence(parse_repeat("every:2h"), first, after, IST)
    assert nxt == datetime(2026, 12, 9, 16, 0, tzinfo=IST)


def test_before_first_is_first() -> None:
    first = datetime(2026, 12, 10, 9, 0, tzinfo=IST)
    after = datetime(2026, 12, 9, 9, 0, tzinfo=IST)
    assert next_occurrence(parse_repeat("daily"), first, after, IST) == first


def test_interval_window_moves_to_next_day() -> None:
    rep = parse_repeat("every:2h", "09:00-18:00")
    first = datetime(2026, 12, 9, 9, 0, tzinfo=IST)
    after = datetime(2026, 12, 9, 17, 0, tzinfo=IST)
    assert next_occurrence(rep, first, after, IST) == datetime(2026, 12, 10, 9, 0, tzinfo=IST)


def test_interval_window_includes_end() -> None:
    rep = parse_repeat("every:3h", "09:00-18:00")
    first = datetime(2026, 12, 9, 9, 0, tzinfo=IST)
    after = datetime(2026, 12, 9, 15, 0, tzinfo=IST)
    assert next_occurrence(rep, first, after, IST) == datetime(2026, 12, 9, 18, 0, tzinfo=IST)


def test_window_crossing_midnight() -> None:
    rep = parse_repeat("every:3h", "22:00-06:00")
    first = datetime(2026, 12, 9, 22, 0, tzinfo=IST)
    assert next_occurrence(rep, first, first, IST) == datetime(2026, 12, 10, 1, 0, tzinfo=IST)
    after = datetime(2026, 12, 10, 4, 0, tzinfo=IST)
    assert next_occurrence(rep, first, after, IST) == datetime(2026, 12, 10, 22, 0, tzinfo=IST)


def test_describe() -> None:
    first = datetime(2026, 12, 7, 9, 0, tzinfo=IST)
    assert describe_repeat(parse_repeat("weekdays"), first, IST) == "every weekday at 09:00"
    assert describe_repeat(parse_repeat("daily"), first, IST) == "every day at 09:00"
    assert describe_repeat(parse_repeat("weekly:mon,thu"), first, IST) == "every Mon, Thu at 09:00"
    assert describe_repeat(parse_repeat("every:30m"), first, IST) == "every 30 minutes"
    window = parse_repeat("every:2h", "09:00-18:00")
    assert describe_repeat(window, first, IST) == "every 2 hours from 09:00 to 18:00"
