from datetime import date, datetime
from zoneinfo import ZoneInfo

import pytest
from mcp.server.mcpserver.exceptions import ToolError

from groot.servers.reminders.recurrence import describe_repeat, next_occurrence, parse_repeat
from tests.conftest import IST


def test_parse_rejects_unknown_form() -> None:
    # Arrange
    repeat = "fortnightly"

    # Act & Assert
    with pytest.raises(ToolError, match="weekdays"):
        parse_repeat(repeat)


def test_parse_rejects_short_interval() -> None:
    # Arrange
    repeat = "every:10m"

    # Act & Assert
    with pytest.raises(ToolError, match="15 minutes"):
        parse_repeat(repeat)


def test_between_only_for_intervals() -> None:
    # Arrange
    repeat = "daily"

    # Act & Assert
    with pytest.raises(ToolError, match="between"):
        parse_repeat(repeat, "09:00-18:00")


def test_bad_window() -> None:
    # Arrange
    repeat = "every:1h"

    # Act & Assert
    with pytest.raises(ToolError, match="09:00-18:00"):
        parse_repeat(repeat, "9 to 6")


def test_weekdays_skip_weekend() -> None:
    # Arrange
    first = datetime(2026, 12, 11, 9, 0, tzinfo=IST)  # a Friday
    repeat = parse_repeat("weekdays")

    # Act
    nxt = next_occurrence(repeat, first, first, IST)

    # Assert
    assert nxt == datetime(2026, 12, 14, 9, 0, tzinfo=IST)


def test_weekly_days() -> None:
    # Arrange
    first = datetime(2026, 12, 7, 18, 30, tzinfo=IST)  # a Monday
    repeat = parse_repeat("weekly:mon,thu")

    # Act
    nxt = next_occurrence(repeat, first, first, IST)

    # Assert
    assert nxt == datetime(2026, 12, 10, 18, 30, tzinfo=IST)


def test_daily_keeps_wall_clock_across_dst() -> None:
    # Arrange
    london = ZoneInfo("Europe/London")
    first = datetime(2027, 3, 27, 9, 0, tzinfo=london)
    repeat = parse_repeat("daily")

    # Act
    nxt = next_occurrence(repeat, first, first, london).astimezone(london)

    # Assert
    assert (nxt.date(), nxt.hour, nxt.minute) == (date(2027, 3, 28), 9, 0)


def test_an_hour_that_comes_twice_is_used_once() -> None:
    # Arrange
    new_york = ZoneInfo("America/New_York")
    first = datetime(2026, 10, 30, 1, 30, tzinfo=new_york)
    # The clocks went back at 02:00 on 1 November: it is ten past one for the second time.
    after = datetime(2026, 11, 1, 1, 10, tzinfo=new_york, fold=1)
    repeat = parse_repeat("daily")

    # Act
    nxt = next_occurrence(repeat, first, after, new_york)

    # Assert
    assert nxt == datetime(2026, 11, 2, 1, 30, tzinfo=new_york)


def test_interval_skips_missed() -> None:
    # Arrange
    first = datetime(2026, 12, 9, 10, 0, tzinfo=IST)
    after = datetime(2026, 12, 9, 15, 30, tzinfo=IST)
    repeat = parse_repeat("every:2h")

    # Act
    nxt = next_occurrence(repeat, first, after, IST)

    # Assert
    assert nxt == datetime(2026, 12, 9, 16, 0, tzinfo=IST)


def test_before_first_is_first() -> None:
    # Arrange
    first = datetime(2026, 12, 10, 9, 0, tzinfo=IST)
    after = datetime(2026, 12, 9, 9, 0, tzinfo=IST)
    repeat = parse_repeat("daily")

    # Act
    nxt = next_occurrence(repeat, first, after, IST)

    # Assert
    assert nxt == first


def test_interval_window_moves_to_next_day() -> None:
    # Arrange
    repeat = parse_repeat("every:2h", "09:00-18:00")
    first = datetime(2026, 12, 9, 9, 0, tzinfo=IST)
    after = datetime(2026, 12, 9, 17, 0, tzinfo=IST)

    # Act
    nxt = next_occurrence(repeat, first, after, IST)

    # Assert
    assert nxt == datetime(2026, 12, 10, 9, 0, tzinfo=IST)


def test_interval_window_includes_end() -> None:
    # Arrange
    repeat = parse_repeat("every:3h", "09:00-18:00")
    first = datetime(2026, 12, 9, 9, 0, tzinfo=IST)
    after = datetime(2026, 12, 9, 15, 0, tzinfo=IST)

    # Act
    nxt = next_occurrence(repeat, first, after, IST)

    # Assert
    assert nxt == datetime(2026, 12, 9, 18, 0, tzinfo=IST)


def test_window_crossing_midnight_continues_after_midnight() -> None:
    # Arrange
    repeat = parse_repeat("every:3h", "22:00-06:00")
    first = datetime(2026, 12, 9, 22, 0, tzinfo=IST)

    # Act
    nxt = next_occurrence(repeat, first, first, IST)

    # Assert
    assert nxt == datetime(2026, 12, 10, 1, 0, tzinfo=IST)


def test_window_crossing_midnight_moves_to_next_evening() -> None:
    # Arrange
    repeat = parse_repeat("every:3h", "22:00-06:00")
    first = datetime(2026, 12, 9, 22, 0, tzinfo=IST)
    after = datetime(2026, 12, 10, 4, 0, tzinfo=IST)

    # Act
    nxt = next_occurrence(repeat, first, after, IST)

    # Assert
    assert nxt == datetime(2026, 12, 10, 22, 0, tzinfo=IST)


@pytest.mark.parametrize(
    ("form", "between", "expected"),
    [
        ("weekdays", None, "every weekday at 09:00"),
        ("daily", None, "every day at 09:00"),
        ("weekly:mon,thu", None, "every Mon, Thu at 09:00"),
        ("every:30m", None, "every 30 minutes"),
        ("every:2h", "09:00-18:00", "every 2 hours from 09:00 to 18:00"),
    ],
)
def test_describe(form: str, between: str | None, expected: str) -> None:
    # Arrange
    first = datetime(2026, 12, 7, 9, 0, tzinfo=IST)
    repeat = parse_repeat(form, between)

    # Act
    description = describe_repeat(repeat, first, IST)

    # Assert
    assert description == expected
