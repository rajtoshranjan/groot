"""Reminders on disk: one SQLite file, owned by the reminders server."""

import secrets
import sqlite3
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS reminders (
    id           TEXT PRIMARY KEY,
    text         TEXT NOT NULL,
    due_at       TEXT NOT NULL,  -- UTC, so text order is time order
    created_at   TEXT NOT NULL,
    delivered_at TEXT
);
CREATE INDEX IF NOT EXISTS reminders_due ON reminders (due_at) WHERE delivered_at IS NULL;
"""


@dataclass(frozen=True)
class Reminder:
    id: str
    text: str
    due_at: datetime


class ReminderStore:
    def __init__(self, path: Path | None) -> None:
        if path is not None:
            path.parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(path or ":memory:", check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._conn.executescript(SCHEMA)

    def add(self, text: str, due_at: datetime, now: datetime) -> Reminder:
        reminder = Reminder(id=secrets.token_hex(4), text=text, due_at=due_at)
        with self._conn:
            self._conn.execute(
                "INSERT INTO reminders (id, text, due_at, created_at) VALUES (?, ?, ?, ?)",
                (reminder.id, text, _utc(due_at), _utc(now)),
            )
        return reminder

    def upcoming(self) -> list[Reminder]:
        return self._select("WHERE delivered_at IS NULL ORDER BY due_at")

    def due(self, now: datetime) -> list[Reminder]:
        return self._select("WHERE delivered_at IS NULL AND due_at <= ? ORDER BY due_at", _utc(now))

    def cancel(self, reminder_id: str) -> bool:
        with self._conn:
            cursor = self._conn.execute(
                "DELETE FROM reminders WHERE id = ? AND delivered_at IS NULL", (reminder_id,)
            )
        return cursor.rowcount == 1

    def mark_delivered(
        self, reminder_ids: list[str], now: datetime, *, keep_until: datetime
    ) -> None:
        with self._conn:
            self._conn.executemany(
                "UPDATE reminders SET delivered_at = ? WHERE id = ? AND delivered_at IS NULL",
                [(_utc(now), rid) for rid in reminder_ids],
            )
            # Delivered reminders are kept for the retention period, then dropped.
            self._conn.execute(
                "DELETE FROM reminders WHERE delivered_at IS NOT NULL AND delivered_at < ?",
                (_utc(keep_until),),
            )

    def _select(self, where: str, *params: str) -> list[Reminder]:
        rows = self._conn.execute(f"SELECT id, text, due_at FROM reminders {where}", params)
        return [
            Reminder(id=r["id"], text=r["text"], due_at=datetime.fromisoformat(r["due_at"]))
            for r in rows
        ]


def _utc(moment: datetime) -> str:
    return moment.astimezone(UTC).isoformat()
