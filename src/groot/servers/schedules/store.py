"""The scheduled tasks on disk: one owner-only SQLite file, owned by the schedules server.

Migrations are append-only, as in storage/database.py.
"""

import hashlib
import json
import secrets
import sqlite3
from dataclasses import dataclass
from datetime import UTC, date, datetime
from pathlib import Path

from groot.storage.database import upgrade
from groot.storage.sync import by_age

MIGRATIONS: tuple[str, ...] = (
    """
    CREATE TABLE tasks (
        id            TEXT PRIMARY KEY,
        title         TEXT NOT NULL,
        task          TEXT NOT NULL,      -- what to do, as the user said it
        due_at        TEXT,               -- UTC, so text order is time order; null: it is over
        first_at      TEXT NOT NULL,      -- what its repeats are counted from
        repeat        TEXT,
        between_hours TEXT,
        until         TEXT,               -- a local date
        created_at    TEXT NOT NULL,
        last_at       TEXT,               -- when it last ended
        last          TEXT NOT NULL DEFAULT '',   -- how: ok, stopped or failed
        tries         INTEGER NOT NULL DEFAULT 0, -- that failed since it was due
        failures      INTEGER NOT NULL DEFAULT 0, -- times in a row that no try worked
        paused        INTEGER NOT NULL DEFAULT 0
    );
    CREATE INDEX tasks_due ON tasks (due_at) WHERE due_at IS NOT NULL;
    """,
    """
    -- Which text may stand for a yes to what it orders: the digest of the one the user typed
    -- or confirmed. Another text, such as one an open microphone heard, doesn't.
    ALTER TABLE tasks ADD COLUMN vouched TEXT NOT NULL DEFAULT '';
    """,
)


@dataclass(frozen=True)
class Scheduled:
    id: str
    title: str
    task: str
    due_at: datetime | None
    first_at: datetime
    created_at: datetime
    repeat: str | None = None
    between: str | None = None
    until: date | None = None
    last_at: datetime | None = None
    last: str = ""
    tries: int = 0
    failures: int = 0
    paused: bool = False
    vouched: str = ""

    @property
    def digest(self) -> str:
        return hashlib.sha256(self.task.encode()).hexdigest()

    @property
    def sure(self) -> bool:
        """Whether its words may stand for a yes."""
        return self.vouched == self.digest

    @property
    def mark(self) -> str:
        """Another one once the user has changed what it does or when."""
        said = (self.title, self.task, self.repeat, self.between)
        when = [str(moment) for moment in (self.due_at, self.first_at, self.until)]
        return hashlib.sha256(json.dumps([said, when]).encode()).hexdigest()


class ScheduleStore:
    def __init__(self, path: Path | None) -> None:
        if path is not None:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.touch(mode=0o600)
            path.chmod(0o600)
        self._conn = sqlite3.connect(path or ":memory:", check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        upgrade(self._conn, MIGRATIONS)

    def close(self) -> None:
        self._conn.close()

    def new_id(self) -> str:
        return secrets.token_hex(4)

    def get(self, task_id: str) -> Scheduled | None:
        found = self._read("WHERE id = ?", task_id)
        return found[0] if found else None

    def to_come(self) -> list[Scheduled]:
        """Those that will run again, the next first. A paused one runs once it goes on."""
        return self._read("WHERE due_at IS NOT NULL ORDER BY paused, due_at, id")

    def over(self) -> list[Scheduled]:
        """Those that ran for the last time, the latest first."""
        return self._read("WHERE due_at IS NULL ORDER BY last_at DESC, id")

    def due(self, now: datetime) -> list[Scheduled]:
        return self._read("WHERE paused = 0 AND due_at <= ? ORDER BY due_at, id", _utc(now))

    def save(self, task: Scheduled) -> None:
        """Writes one, over what there is by its id."""
        with self._conn:
            self._conn.execute(
                """INSERT INTO tasks (id, title, task, due_at, first_at, repeat, between_hours,
                       until, created_at, last_at, last, tries, failures, paused, vouched)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                   ON CONFLICT (id) DO UPDATE SET title = excluded.title, task = excluded.task,
                       due_at = excluded.due_at, first_at = excluded.first_at,
                       repeat = excluded.repeat, between_hours = excluded.between_hours,
                       until = excluded.until, last_at = excluded.last_at, last = excluded.last,
                       tries = excluded.tries, failures = excluded.failures,
                       paused = excluded.paused, vouched = excluded.vouched""",
                (
                    task.id,
                    task.title,
                    task.task,
                    _utc(task.due_at) if task.due_at else None,
                    _utc(task.first_at),
                    task.repeat,
                    task.between,
                    task.until.isoformat() if task.until else None,
                    _utc(task.created_at),
                    _utc(task.last_at) if task.last_at else None,
                    task.last,
                    task.tries,
                    task.failures,
                    task.paused,
                    task.vouched,
                ),
            )

    def remove(self, task_id: str) -> bool:
        with self._conn:
            cursor = self._conn.execute("DELETE FROM tasks WHERE id = ?", (task_id,))
        return cursor.rowcount == 1

    def purge(self, before: datetime) -> int:
        """Drops what was over by then."""
        with self._conn, by_age(self._conn):
            cursor = self._conn.execute(
                "DELETE FROM tasks WHERE due_at IS NULL AND coalesce(last_at, first_at) < ?",
                (_utc(before),),
            )
        return cursor.rowcount

    def _read(self, where: str, *params: str) -> list[Scheduled]:
        rows = self._conn.execute(f"SELECT * FROM tasks {where}", params)
        return [
            Scheduled(
                id=row["id"],
                title=row["title"],
                task=row["task"],
                due_at=_moment(row["due_at"]),
                first_at=datetime.fromisoformat(row["first_at"]),
                created_at=datetime.fromisoformat(row["created_at"]),
                repeat=row["repeat"],
                between=row["between_hours"],
                until=date.fromisoformat(row["until"]) if row["until"] else None,
                last_at=_moment(row["last_at"]),
                last=row["last"],
                tries=row["tries"],
                failures=row["failures"],
                paused=bool(row["paused"]),
                vouched=row["vouched"],
            )
            for row in rows
        ]


def _moment(text: str | None) -> datetime | None:
    return datetime.fromisoformat(text) if text else None


def _utc(moment: datetime) -> str:
    return moment.astimezone(UTC).isoformat()
