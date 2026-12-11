"""The write log: every write Groot ran without asking, by kind and id, never text.

Reminders, to-dos, memory and fills run straight away, so this is how
`groot history` knows they happened. It keeps the tool, when, and the id of
the thing changed. The text is looked up live when history is shown, so
cancelling, deleting or forgetting something also removes it from history.
"""

import json
import secrets
import sqlite3
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from groot.domain.permissions import PermissionLevel


@dataclass(frozen=True)
class Write:
    created_at: datetime
    request_id: str
    tool: str
    permission: PermissionLevel
    ref: str | None


def ref_of(arguments: dict[str, Any], content: str) -> str | None:
    """The id of the thing a write changed: an `*_id` argument, or an `id` in its result.

    Only ids are taken, never text: a fill's result has no id, so it has no ref.
    """
    for key, value in sorted(arguments.items()):
        if key.endswith("_id") and isinstance(value, str):
            return value
    try:
        result = json.loads(content)
    except ValueError:
        return None
    if not isinstance(result, dict):
        return None
    for item in (result, *result.values()):
        if isinstance(item, dict) and isinstance(item.get("id"), str):
            found: str = item["id"]
            return found
    return None


class WriteLog:
    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn

    def record(self, write: Write) -> None:
        with self._conn:
            self._conn.execute(
                "INSERT INTO write_log (id, created_at, request_id, tool, permission, ref) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (
                    secrets.token_hex(6),
                    write.created_at.isoformat(),
                    write.request_id,
                    write.tool,
                    write.permission.value,
                    write.ref,
                ),
            )

    def since(self, cutoff: datetime) -> list[Write]:
        rows = self._conn.execute(
            "SELECT * FROM write_log WHERE created_at >= ? ORDER BY created_at",
            (cutoff.isoformat(),),
        ).fetchall()
        return [
            Write(
                created_at=datetime.fromisoformat(r["created_at"]),
                request_id=r["request_id"],
                tool=r["tool"],
                permission=PermissionLevel(r["permission"]),
                ref=r["ref"],
            )
            for r in rows
        ]

    def purge(self, before: datetime) -> int:
        with self._conn:
            cursor = self._conn.execute(
                "DELETE FROM write_log WHERE created_at < ?", (before.isoformat(),)
            )
        return cursor.rowcount
