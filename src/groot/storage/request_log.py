"""The request log: every request, measured from day one, for the usage gates."""

import json
import sqlite3
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta

from groot.llm.base import Usage


@dataclass(frozen=True)
class RequestRecord:
    id: str
    created_at: datetime
    client: str
    event_type: str
    provider: str
    model: str
    outcome: str
    tools_called: list[str]
    usage: Usage
    latency_ms: int
    # Whether the question carried the user's screen. Never its contents.
    screen: bool = False


TIMER_CLIENT = "timer"


@dataclass(frozen=True)
class WeekStats:
    week_start: str
    requests: int
    self_started: int  # everything you asked, as opposed to timers
    voice: int
    only_here: int
    input_tokens: int
    output_tokens: int
    median_latency_ms: int


class RequestLog:
    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn

    def add(self, record: RequestRecord) -> None:
        with self._conn:
            self._conn.execute(
                """
                INSERT INTO request_log (
                    id, created_at, client, event_type, provider, model, outcome,
                    tools_called, input_tokens, output_tokens, cache_read_tokens,
                    cache_write_tokens, latency_ms, screen
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    record.id,
                    record.created_at.isoformat(),
                    record.client,
                    record.event_type,
                    record.provider,
                    record.model,
                    record.outcome,
                    json.dumps(record.tools_called),
                    record.usage.input_tokens,
                    record.usage.output_tokens,
                    record.usage.cache_read_tokens,
                    record.usage.cache_write_tokens,
                    record.latency_ms,
                    int(record.screen),
                ),
            )

    def mark_only_here(self, request_id: str) -> bool:
        """Flag an answer as one your existing assistant couldn't have given."""
        with self._conn:
            cursor = self._conn.execute(
                "UPDATE request_log SET only_here = 1 WHERE id = ?", (request_id,)
            )
        return cursor.rowcount == 1

    def weekly_stats(self, *, since: datetime, until: datetime) -> list[WeekStats]:
        """One entry per whole week (Monday on) from `since` to `until`, empty weeks included."""
        first_monday = _monday(since.date())
        start = datetime.combine(first_monday, time(), since.tzinfo)
        rows = self._conn.execute(
            "SELECT created_at, client, only_here, input_tokens, output_tokens, latency_ms "
            "FROM request_log WHERE created_at >= ? AND created_at <= ? ORDER BY created_at",
            (start.isoformat(), until.isoformat()),
        ).fetchall()

        weeks: dict[date, list[sqlite3.Row]] = {}
        monday = first_monday
        while monday <= until.date():
            weeks[monday] = []
            monday += timedelta(weeks=1)
        for row in rows:
            weeks.setdefault(_monday(datetime.fromisoformat(row["created_at"]).date()), []).append(
                row
            )

        return [
            WeekStats(
                week_start=week.isoformat(),
                requests=len(items),
                self_started=sum(r["client"] != TIMER_CLIENT for r in items),
                voice=sum(r["client"] == "voice" for r in items),
                only_here=sum(r["only_here"] for r in items),
                input_tokens=sum(r["input_tokens"] for r in items),
                output_tokens=sum(r["output_tokens"] for r in items),
                median_latency_ms=(
                    sorted(r["latency_ms"] for r in items)[len(items) // 2] if items else 0
                ),
            )
            for week, items in sorted(weeks.items())
        ]


def _monday(day: date) -> date:
    return day - timedelta(days=day.weekday())
