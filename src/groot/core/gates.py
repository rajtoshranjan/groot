"""The go/no-go gates from scope.md, computed from the request log."""

from collections.abc import Sequence
from dataclasses import dataclass
from itertools import dropwhile

from groot.storage.request_log import WeekStats

GATE2_WEEKS = 3
GATE2_MIN_USES = 4
GATE2_MIN_ONLY_HERE = 1
STOP_WEEKS = 2
STOP_MAX_USES = 2


@dataclass(frozen=True)
class GateReport:
    gate2_passed: bool
    stop_signal: bool
    detail: str


def evaluate(weeks: Sequence[WeekStats]) -> GateReport:
    """Gate 2: 3 weeks in a row with >= 4 self-started uses and >= 1 "only here".

    Stop or rethink: fewer than 2 uses a week for 2 weeks running.
    Quiet weeks count as zero, but weeks before your first question don't count.
    """
    weeks = list(dropwhile(lambda w: w.self_started == 0, weeks))
    recent = weeks[-GATE2_WEEKS:]
    passed = len(recent) == GATE2_WEEKS and all(
        w.self_started >= GATE2_MIN_USES and w.only_here >= GATE2_MIN_ONLY_HERE for w in recent
    )
    last_two = weeks[-STOP_WEEKS:]
    stop = len(last_two) == STOP_WEEKS and all(w.self_started < STOP_MAX_USES for w in last_two)
    if passed:
        detail = "Gate 2 passed: keep going."
    elif stop:
        detail = "Stop or rethink: under 2 uses a week for 2 weeks."
    else:
        detail = (
            f"Gate 2 needs {GATE2_WEEKS} weeks in a row with {GATE2_MIN_USES}+ uses "
            f"and {GATE2_MIN_ONLY_HERE}+ 'only here' answers."
        )
    return GateReport(gate2_passed=passed, stop_signal=stop, detail=detail)
