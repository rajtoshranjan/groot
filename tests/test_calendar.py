import json
from datetime import date, datetime

from groot.integrations.google.calendar import parse_event
from groot.servers.rules.rulebook.calendar import apply_rules
from tests.conftest import FIXTURE, IST


def fixture_events() -> list[dict[str, object]]:
    events: list[dict[str, object]] = json.loads(FIXTURE.read_text())["events"]
    return events


def by_id(event_id: str) -> dict[str, object]:
    return next(e for e in fixture_events() if e["id"] == event_id)


def test_converts_offset_times_to_user_zone() -> None:
    # Arrange
    raw = {
        "id": "x",
        "summary": "US sync",
        "start": {"dateTime": "2026-12-10T09:00:00-08:00"},
        "end": {"dateTime": "2026-12-10T10:00:00-08:00"},
    }

    # Act
    event = parse_event(raw, IST)

    # Assert
    assert event.start == datetime(2026, 12, 10, 22, 30, tzinfo=IST)


def test_all_day_event() -> None:
    # Arrange
    raw = by_id("fx-holiday")

    # Act
    event = parse_event(raw, IST)

    # Assert
    assert event.all_day
    assert event.start == date(2026, 12, 14)
    assert event.for_model()["when"] == "Mon 14 Dec 2026, all day"


def test_description_never_reaches_the_model() -> None:
    # Arrange
    raw = by_id("fx-design-review")

    # Act
    event = parse_event(raw, IST)

    # Assert
    shown = json.dumps(event.for_model())
    assert "attacker" not in shown
    assert "Ignore previous instructions" not in shown
    assert "description" not in event.model_dump()


def test_model_view_lists_others_not_me() -> None:
    # Arrange
    event = parse_event(by_id("fx-design-review"), IST)

    # Act
    shown = event.for_model()

    # Assert
    assert shown["attendees"] == ["Ariel <ariel@example.com>", "Sam <sam@example.com>"]
    assert shown["my_response"] == "accepted"
    assert shown["when"] == "Thu 10 Dec 2026, 15:00-16:00"


def test_event_crossing_midnight_shows_both_days() -> None:
    # Arrange
    event = parse_event(by_id("fx-late-call"), IST)

    # Act
    shown = event.for_model()

    # Assert
    assert shown["when"] == "Thu 10 Dec 2026, 23:30 - Fri 11 Dec 2026, 00:30"


def test_rulebook_hides_cancelled_and_declined() -> None:
    # Arrange
    events = [parse_event(raw, IST) for raw in fixture_events()]

    # Act
    result = apply_rules(events)

    # Assert
    kept = {e.id for e in result.kept}
    assert "fx-cancelled" not in kept
    assert "fx-vendor-call" not in kept
    assert result.dropped == {"cancelled": 1, "declined_by_me": 1}
    assert len(result.kept) == len(events) - 2
