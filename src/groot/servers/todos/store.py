"""To-dos on disk: one SQLite file, owned by the to-dos server.

Migrations are append-only, as in storage/database.py.
"""

import secrets
import sqlite3
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from groot.storage.database import upgrade

MIGRATIONS: tuple[str, ...] = (
    # 1: to-dos. Times are UTC, so text order is time order.
    """
    CREATE TABLE todos (
        id          TEXT PRIMARY KEY,
        text        TEXT NOT NULL,
        due_at      TEXT,
        created_at  TEXT NOT NULL,
        done_at     TEXT,
        nudged_at   TEXT
    );
    CREATE INDEX todos_open ON todos (due_at) WHERE done_at IS NULL;
    """,
    "ALTER TABLE todos ADD COLUMN workspace_ref TEXT;",
)


@dataclass(frozen=True)
class Todo:
    id: str
    text: str
    due_at: datetime | None
    created_at: datetime
    workspace_ref: str | None = None
    nudged: bool = False


class TodoStore:
    def __init__(self, path: Path | None) -> None:
        if path is not None:
            path.parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(path or ":memory:", check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        upgrade(self._conn, MIGRATIONS)

    def close(self) -> None:
        self._conn.close()

    def add(
        self, text: str, due_at: datetime | None, now: datetime, *, workspace_ref: str | None = None
    ) -> Todo:
        todo = Todo(
            id=secrets.token_hex(4),
            text=text,
            due_at=due_at,
            created_at=now,
            workspace_ref=workspace_ref,
        )
        with self._conn:
            self._conn.execute(
                "INSERT INTO todos (id, text, due_at, created_at, workspace_ref)"
                " VALUES (?,?,?,?,?)",
                (todo.id, text, _utc(due_at) if due_at else None, _utc(now), workspace_ref),
            )
        return todo

    def open(self) -> list[Todo]:
        """Open to-dos: dated ones by due time, then undated ones oldest first."""
        return self._select("WHERE done_at IS NULL ORDER BY due_at IS NULL, due_at, created_at")

    def due(self, now: datetime) -> list[Todo]:
        """Open to-dos whose time has come and that were not nudged yet."""
        return self._select(
            "WHERE done_at IS NULL AND nudged_at IS NULL AND due_at <= ? ORDER BY due_at",
            _utc(now),
        )

    def mark_nudged(self, todo_ids: list[str], now: datetime) -> None:
        with self._conn:
            self._conn.executemany(
                "UPDATE todos SET nudged_at = ? WHERE id = ? AND nudged_at IS NULL",
                [(_utc(now), tid) for tid in todo_ids],
            )

    def complete(self, todo_id: str, now: datetime, *, keep_until: datetime) -> bool:
        with self._conn:
            cursor = self._conn.execute(
                "UPDATE todos SET done_at = ? WHERE id = ? AND done_at IS NULL",
                (_utc(now), todo_id),
            )
            # Done to-dos are kept for the retention period, then dropped.
            self._conn.execute(
                "DELETE FROM todos WHERE done_at IS NOT NULL AND done_at < ?", (_utc(keep_until),)
            )
        return cursor.rowcount == 1

    def remove(self, todo_id: str) -> bool:
        with self._conn:
            cursor = self._conn.execute(
                "DELETE FROM todos WHERE id = ? AND done_at IS NULL", (todo_id,)
            )
        return cursor.rowcount == 1

    def _select(self, where: str, *params: str) -> list[Todo]:
        rows = self._conn.execute(
            f"SELECT id, text, due_at, created_at, workspace_ref, nudged_at FROM todos {where}",
            params,
        )
        return [
            Todo(
                id=r["id"],
                text=r["text"],
                due_at=datetime.fromisoformat(r["due_at"]) if r["due_at"] else None,
                created_at=datetime.fromisoformat(r["created_at"]),
                workspace_ref=r["workspace_ref"],
                nudged=r["nudged_at"] is not None,
            )
            for r in rows
        ]


def _utc(moment: datetime) -> str:
    return moment.astimezone(UTC).isoformat()
