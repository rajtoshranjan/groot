"""Calendar rules: which events never reach the model."""

from collections import Counter
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field

from groot.domain.calendar import CalendarEvent


@dataclass(frozen=True)
class Rule:
    name: str
    drops: Callable[[CalendarEvent], bool]


@dataclass(frozen=True)
class RulebookResult:
    kept: list[CalendarEvent]
    dropped: dict[str, int] = field(default_factory=dict)


CALENDAR_RULES: tuple[Rule, ...] = (
    Rule("cancelled", lambda e: e.status == "cancelled"),
    Rule("declined_by_me", lambda e: e.my_response == "declined"),
)


def apply_rules(
    events: Sequence[CalendarEvent], rules: Sequence[Rule] = CALENDAR_RULES
) -> RulebookResult:
    kept: list[CalendarEvent] = []
    hits: Counter[str] = Counter()
    for event in events:
        rule = next((r for r in rules if r.drops(event)), None)
        if rule is None:
            kept.append(event)
        else:
            hits[rule.name] += 1
    return RulebookResult(kept=kept, dropped=dict(hits))
