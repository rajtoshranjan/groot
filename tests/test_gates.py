from groot.core.gates import evaluate
from groot.storage.request_log import WeekStats


def week(uses: int, only_here: int = 0) -> WeekStats:
    return WeekStats(
        week_start="2026-12-07",
        requests=uses + 7,  # timer runs don't count
        self_started=uses,
        voice=0,
        only_here=only_here,
        input_tokens=0,
        output_tokens=0,
        median_latency_ms=0,
    )


def test_gate_2_needs_three_good_weeks_in_a_row() -> None:
    assert evaluate([week(4, 1), week(5, 2), week(4, 1)]).gate2_passed
    assert not evaluate([week(4, 1), week(3, 1), week(4, 1)]).gate2_passed
    assert not evaluate([week(4, 1), week(4, 0), week(4, 1)]).gate2_passed
    assert not evaluate([week(9, 9), week(9, 9)]).gate2_passed


def test_stop_signal_after_two_quiet_weeks() -> None:
    report = evaluate([week(6, 1), week(1), week(0)])
    assert report.stop_signal
    assert "Stop or rethink" in report.detail
    assert not evaluate([week(1), week(2)]).stop_signal


def test_weeks_before_first_use_do_not_count() -> None:
    report = evaluate([week(0), week(0), week(5, 1)])
    assert not report.stop_signal
    assert not report.gate2_passed
