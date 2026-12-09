"""Reminders on disk: one SQLite file, owned by the reminders server.

Migrations are append-only, as in storage/database.py: PRAGMA user_version
records how many have run.
"""

import secrets
import sqlite3
from dataclasses import dataclass
from datetime import UTC, date, datetime
from pathlib import Path

MIGRATIONS: tuple[str, ...] = (
    # 1: one-off reminders. IF NOT EXISTS: files made before migrations existed
    # already have this table and a user_version of 0.
    """
    CREATE TABLE IF NOT EXISTS reminders (
        id           TEXT PRIMARY KEY,
        text         TEXT NOT NULL,
        due_at       TEXT NOT NULL,  -- UTC, so text order is time order
        created_at   TEXT NOT NULL,
        delivered_at TEXT
    );
    CREATE INDEX IF NOT EXISTS reminders_due ON reminders (due_at) WHERE delivered_at IS NULL;
    """,
    # 2: repeating reminders. first_at anchors an interval's grid.
    """
    ALTER TABLE reminders ADD COLUMN repeat TEXT;
    ALTER TABLE reminders ADD COLUMN between_hours TEXT;  -- an interval's daily window
    ALTER TABLE reminders ADD COLUMN until TEXT;  -- a local date
    ALTER TABLE reminders ADD COLUMN first_at TEXT;
    UPDATE reminders SET first_at = due_at;
    """,
)

_COLUMNS = "id, text, due_at, first_at, repeat, between_hours, until"


@dataclass(frozen=True)
class Reminder:
    id: str
    text: str
    due_at: datetime
    first_at: datetime
    repeat: str | None = None
    between: str | None = None
    until: date | None = None


class ReminderStore:
    def __init__(self, path: Path | None) -> None:
        if path is not None:
            path.parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(path or ":memory:", check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._migrate()

    def _migrate(self) -> None:
        (version,) = self._conn.execute("PRAGMA user_version").fetchone()
        for number, script in enumerate(MIGRATIONS[version:], start=version + 1):
            with self._conn:
                self._conn.executescript(script)
                self._conn.execute(f"PRAGMA user_version = {number}")

    def add(
        self,
        text: str,
        due_at: datetime,
        now: datetime,
        *,
        repeat: str | None = None,
        between: str | None = None,
        until: date | None = None,
    ) -> Reminder:
        reminder = Reminder(
            id=secrets.token_hex(4),
            text=text,
            due_at=due_at,
            first_at=due_at,
            repeat=repeat,
            between=between,
            until=until,
        )
        with self._conn:
            self._conn.execute(
                "INSERT INTO reminders (id, text, due_at, first_at, created_at, repeat,"
                " between_hours, until) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    reminder.id,
                    text,
                    _utc(due_at),
                    _utc(due_at),
                    _utc(now),
                    repeat,
                    between,
                    until.isoformat() if until else None,
                ),
            )
        return reminder

    def get(self, reminder_id: str) -> Reminder | None:
        found = self._select("WHERE id = ? AND delivered_at IS NULL", reminder_id)
        return found[0] if found else None

    def upcoming(self) -> list[Reminder]:
        return self._select("WHERE delivered_at IS NULL ORDER BY due_at")

    def due(self, now: datetime) -> list[Reminder]:
        return self._select("WHERE delivered_at IS NULL AND due_at <= ? ORDER BY due_at", _utc(now))

    def reschedule(self, reminder_id: str, due_at: datetime) -> None:
        with self._conn:
            self._conn.execute(
                "UPDATE reminders SET due_at = ? WHERE id = ? AND delivered_at IS NULL",
                (_utc(due_at), reminder_id),
            )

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
        rows = self._conn.execute(f"SELECT {_COLUMNS} FROM reminders {where}", params)
        return [
            Reminder(
                id=r["id"],
                text=r["text"],
                due_at=datetime.fromisoformat(r["due_at"]),
                first_at=datetime.fromisoformat(r["first_at"]),
                repeat=r["repeat"],
                between=r["between_hours"],
                until=date.fromisoformat(r["until"]) if r["until"] else None,
            )
            for r in rows
        ]


def _utc(moment: datetime) -> str:
    return moment.astimezone(UTC).isoformat()
