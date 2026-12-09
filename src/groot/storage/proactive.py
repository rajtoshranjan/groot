"""Records of what Groot sent on its own: mail alerts and morning briefings."""

import sqlite3
from dataclasses import dataclass
from datetime import date, datetime


@dataclass(frozen=True)
class BriefingRecord:
    created_at: datetime
    local_date: date
    events: int
    rulebook_surfaced: int
    judged_surfaced: int
    sent: bool


class ProactiveLog:
    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn

    def already_alerted(self, message_ids: list[str]) -> set[str]:
        if not message_ids:
            return set()
        marks = ",".join("?" * len(message_ids))
        rows = self._conn.execute(
            f"SELECT message_id FROM alerted_messages WHERE message_id IN ({marks})",
            message_ids,
        ).fetchall()
        return {r["message_id"] for r in rows}

    def mark_alerted(self, message_id: str, now: datetime) -> None:
        with self._conn:
            self._conn.execute(
                "INSERT OR IGNORE INTO alerted_messages (message_id, alerted_at) VALUES (?, ?)",
                (message_id, now.isoformat()),
            )

    def record_briefing(self, record: BriefingRecord) -> None:
        with self._conn:
            self._conn.execute(
                "INSERT INTO briefings (created_at, local_date, events, rulebook_surfaced, "
                "judged_surfaced, sent) VALUES (?, ?, ?, ?, ?, ?)",
                (
                    record.created_at.isoformat(),
                    record.local_date.isoformat(),
                    record.events,
                    record.rulebook_surfaced,
                    record.judged_surfaced,
                    int(record.sent),
                ),
            )

    def last_briefing_at(self) -> datetime | None:
        row = self._conn.execute(
            "SELECT created_at FROM briefings WHERE sent = 1 ORDER BY created_at DESC LIMIT 1"
        ).fetchone()
        return datetime.fromisoformat(row["created_at"]) if row else None

    def briefing_streak(self, today: date) -> int:
        """Consecutive days up to today with a sent briefing that had a rulebook item."""
        rows = self._conn.execute(
            "SELECT DISTINCT local_date FROM briefings WHERE sent = 1 AND rulebook_surfaced > 0"
        ).fetchall()
        days = {date.fromisoformat(r["local_date"]) for r in rows}
        streak = 0
        day = today
        while day in days:
            streak += 1
            day = date.fromordinal(day.toordinal() - 1)
        return streak

    def purge_mail_derived(self, before: datetime) -> int:
        with self._conn:
            cursor = self._conn.execute(
                "DELETE FROM alerted_messages WHERE alerted_at < ?", (before.isoformat(),)
            )
        return cursor.rowcount
