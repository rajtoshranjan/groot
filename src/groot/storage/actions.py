"""Pending actions: writes the model proposed, waiting for your confirmation."""

import hashlib
import json
import secrets
import sqlite3
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from typing import Any

from groot.domain.approvals import same_change
from groot.domain.permissions import PermissionLevel
from groot.storage.sync import by_age

# What the id of a request begins with when Groot did it by itself, at a time the user had
# set: what it proposes waits until they are back.
BY_ITSELF = "s-"


class ActionStatus(StrEnum):
    PENDING = "pending"
    EXECUTING = "executing"
    EXECUTED = "executed"
    FAILED = "failed"
    REJECTED = "rejected"
    EXPIRED = "expired"


@dataclass(frozen=True)
class PendingAction:
    id: str
    created_at: datetime
    request_id: str
    tool: str
    arguments: dict[str, Any]
    permission: PermissionLevel
    tainted: bool  # proposed in a run that had read untrusted content
    status: ActionStatus
    result: str | None = None
    decided_at: datetime | None = None
    # The user's device that proposed it, by the name its data goes by.
    device: str = ""

    @property
    def by_itself(self) -> bool:
        """Proposed while nobody was there."""
        return self.request_id.startswith(BY_ITSELF)

    def describe(self) -> str:
        """The exact action, shown in full."""
        args = json.dumps(self.arguments, indent=2, ensure_ascii=False, sort_keys=True)
        return f"{self.tool} ({self.permission.value})\n{args}"


class ActionStore:
    def __init__(self, conn: sqlite3.Connection, *, device: str = "") -> None:
        self._conn = conn
        self.device = device
        if device:
            with conn:
                # From before proposals said so.
                conn.execute("UPDATE pending_actions SET device = ? WHERE device = ''", (device,))

    def propose(
        self,
        *,
        request_id: str,
        tool: str,
        arguments: dict[str, Any],
        permission: PermissionLevel,
        tainted: bool,
        now: datetime,
    ) -> PendingAction:
        """Proposes it in place of the very same change that still waits: a yes to each of
        two cards would do it twice."""
        for other in self._same(tool, arguments, ActionStatus.PENDING):
            self.decide(other.id, ActionStatus.EXPIRED, now, "proposed again")
        action = PendingAction(
            id=secrets.token_hex(4),
            created_at=now,
            request_id=request_id,
            tool=tool,
            arguments=arguments,
            permission=permission,
            tainted=tainted,
            status=ActionStatus.PENDING,
            device=self.device,
        )
        with self._conn:
            self._conn.execute(
                "INSERT INTO pending_actions (id, created_at, request_id, tool, arguments, "
                "permission, tainted, status, device) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    action.id,
                    now.isoformat(),
                    request_id,
                    tool,
                    json.dumps(arguments, sort_keys=True),
                    permission.value,
                    int(tainted),
                    action.status.value,
                    action.device,
                ),
            )
            self._conn.execute(
                "INSERT INTO proposed_here (action, digest) VALUES (?, ?)",
                (action.id, _digest(action)),
            )
        return action

    def under_way(self, tool: str, arguments: dict[str, Any]) -> bool:
        """Whether the very same change is being made right now."""
        return bool(self._same(tool, arguments, ActionStatus.EXECUTING))

    def _same(
        self, tool: str, arguments: dict[str, Any], status: ActionStatus
    ) -> list[PendingAction]:
        """Those proposed here that are this change too."""
        rows = self._conn.execute(
            "SELECT * FROM pending_actions WHERE status = ? AND tool = ? AND device = ?",
            (status.value, tool, self.device),
        ).fetchall()
        change = same_change(tool, arguments)
        return [a for a in map(_from_row, rows) if same_change(a.tool, a.arguments) == change]

    def was_proposed(self, action: PendingAction) -> bool:
        """Whether exactly this was proposed here."""
        row = self._conn.execute(
            "SELECT digest FROM proposed_here WHERE action = ?", (action.id,)
        ).fetchone()
        return row is not None and row["digest"] in ("", _digest(action))

    def get(self, action_id: str) -> PendingAction | None:
        row = self._conn.execute(
            "SELECT * FROM pending_actions WHERE id = ?", (action_id,)
        ).fetchone()
        return _from_row(row) if row else None

    def pending(self) -> list[PendingAction]:
        rows = self._conn.execute(
            "SELECT * FROM pending_actions WHERE status = ? ORDER BY created_at",
            (ActionStatus.PENDING.value,),
        ).fetchall()
        return [_from_row(r) for r in rows]

    def confirmed_since(self, cutoff: datetime) -> list[PendingAction]:
        """Writes the user confirmed, those that failed included, oldest first."""
        rows = self._conn.execute(
            "SELECT * FROM pending_actions WHERE status IN (?, ?) AND decided_at >= ? "
            "ORDER BY decided_at",
            (ActionStatus.EXECUTED.value, ActionStatus.FAILED.value, cutoff.isoformat()),
        ).fetchall()
        return [_from_row(r) for r in rows]

    def runs_confirmed(self, tool: str, device: str) -> list[dict[str, Any]]:
        """What the user said yes to on a device, of one tool: its arguments."""
        rows = self._conn.execute(
            "SELECT arguments FROM pending_actions "
            "WHERE tool = ? AND device = ? AND status IN (?, ?)",
            (tool, device, ActionStatus.EXECUTING.value, ActionStatus.EXECUTED.value),
        ).fetchall()
        return [json.loads(row["arguments"]) for row in rows]

    def decide(
        self,
        action_id: str,
        status: ActionStatus,
        now: datetime,
        result: str | None = None,
        *,
        expected: ActionStatus = ActionStatus.PENDING,
    ) -> bool:
        """Claim or finish an action only if its status still matches."""
        with self._conn:
            cursor = self._conn.execute(
                "UPDATE pending_actions SET status = ?, decided_at = ?, result = ? "
                "WHERE id = ? AND status = ?",
                (status.value, now.isoformat(), result, action_id, expected.value),
            )
        return cursor.rowcount == 1

    def claim(self, action_id: str, now: datetime) -> bool:
        """Takes on what was confirmed on another device. False when it was before."""
        with self._conn:
            cursor = self._conn.execute(
                "INSERT OR IGNORE INTO begun_for_others (action, at) VALUES (?, ?)",
                (action_id, now.isoformat()),
            )
        return cursor.rowcount == 1

    def purge(self, before: datetime) -> int:
        with self._conn, by_age(self._conn):
            cursor = self._conn.execute(
                "DELETE FROM pending_actions WHERE created_at < ?", (before.isoformat(),)
            )
            for beside in ("begun_for_others", "proposed_here"):
                self._conn.execute(
                    f"DELETE FROM {beside} WHERE action NOT IN (SELECT id FROM pending_actions)"
                )
        return cursor.rowcount


def _digest(action: PendingAction) -> str:
    what = json.dumps([action.tool, action.arguments, action.permission.value], sort_keys=True)
    return hashlib.sha256(what.encode()).hexdigest()


def _from_row(row: sqlite3.Row) -> PendingAction:
    return PendingAction(
        id=row["id"],
        created_at=datetime.fromisoformat(row["created_at"]),
        request_id=row["request_id"],
        tool=row["tool"],
        arguments=json.loads(row["arguments"]),
        permission=PermissionLevel(row["permission"]),
        tainted=bool(row["tainted"]),
        status=ActionStatus(row["status"]),
        result=row["result"],
        decided_at=datetime.fromisoformat(row["decided_at"]) if row["decided_at"] else None,
        device=row["device"],
    )
