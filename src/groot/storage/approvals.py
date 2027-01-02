"""What the user approved for good, and what ran without a click: one owner-only SQLite file.

Migrations are append-only, as in storage/database.py.
"""

import json
import secrets
import sqlite3
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from groot.domain.approvals import Rule
from groot.domain.permissions import PermissionLevel
from groot.storage.database import upgrade
from groot.storage.sync import by_age

MIGRATIONS: tuple[str, ...] = (
    """
    CREATE TABLE rules (
        id          TEXT PRIMARY KEY,
        created_at  TEXT NOT NULL,      -- UTC, so text order is time order
        tool        TEXT NOT NULL,
        permission  TEXT NOT NULL,      -- the tool's level then: the rule ends when it changes
        same        TEXT NOT NULL       -- arguments that must stay as they are here, as JSON
    );
    -- Proposals that ran without a click, and why: 'asked', or the rule's id.
    CREATE TABLE ran (
        action      TEXT PRIMARY KEY,
        at          TEXT NOT NULL,
        why         TEXT NOT NULL
    );
    """,
)


@dataclass(frozen=True)
class Used:
    """How often a rule let something run, as far back as that is kept."""

    times: int
    last: datetime


class ApprovalStore:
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

    def rules(self) -> list[Rule]:
        """The latest first."""
        rows = self._conn.execute("SELECT * FROM rules ORDER BY created_at DESC, id").fetchall()
        return [
            Rule(
                id=row["id"],
                created_at=datetime.fromisoformat(row["created_at"]),
                tool=row["tool"],
                permission=PermissionLevel(row["permission"]),
                same=json.loads(row["same"]),
            )
            for row in rows
        ]

    def covering(
        self, tool: str, permission: PermissionLevel, arguments: Mapping[str, object]
    ) -> Rule | None:
        """The rule that lets this run, if the user made one."""
        rules = (rule for rule in self.rules() if rule.covers(tool, permission, arguments))
        return next(rules, None)

    def add(
        self, tool: str, permission: PermissionLevel, same: Mapping[str, object], now: datetime
    ) -> Rule:
        """A rule like one there is already is that one."""
        kept = json.dumps(same, ensure_ascii=False, sort_keys=True)
        for rule in self.rules():
            if (rule.tool, rule.permission) == (tool, permission) and rule.same == dict(same):
                return rule
        rule = Rule(secrets.token_hex(4), now.astimezone(UTC), tool, permission, json.loads(kept))
        with self._conn:
            self._conn.execute(
                "INSERT INTO rules (id, created_at, tool, permission, same) VALUES (?, ?, ?, ?, ?)",
                (rule.id, rule.created_at.isoformat(), tool, permission.value, kept),
            )
        return rule

    def remove(self, rule_id: str) -> bool:
        with self._conn:
            cursor = self._conn.execute("DELETE FROM rules WHERE id = ?", (rule_id,))
        return cursor.rowcount == 1

    def note(self, action: str, why: str, now: datetime) -> None:
        """A proposal ran without a click."""
        with self._conn:
            self._conn.execute(
                "INSERT OR IGNORE INTO ran (action, at, why) VALUES (?, ?, ?)",
                (action, now.astimezone(UTC).isoformat(), why),
            )

    def ran(self) -> dict[str, str]:
        """Each proposal that ran without a click, and why."""
        rows = self._conn.execute("SELECT action, why FROM ran").fetchall()
        return {row["action"]: row["why"] for row in rows}

    def used(self) -> dict[str, Used]:
        """By rule, for those that let something run."""
        rows = self._conn.execute(
            "SELECT why, count(*) AS times, max(at) AS last FROM ran GROUP BY why"
        ).fetchall()
        return {r["why"]: Used(r["times"], datetime.fromisoformat(r["last"])) for r in rows}

    def purge(self, before: datetime) -> int:
        """Drops what ran before then. Rules stay until the user removes them."""
        with self._conn, by_age(self._conn):
            cursor = self._conn.execute(
                "DELETE FROM ran WHERE at < ?", (before.astimezone(UTC).isoformat(),)
            )
        return cursor.rowcount
