"""The skills on disk: one owner-only SQLite file, owned by the skills server.

Migrations are append-only, as in storage/database.py.
"""

import json
import secrets
import sqlite3
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from groot.domain.skills import Skill
from groot.storage.database import upgrade
from groot.storage.sync import by_age

MIGRATIONS: tuple[str, ...] = (
    """
    CREATE TABLE skills (
        id           TEXT PRIMARY KEY,
        title        TEXT NOT NULL,
        applies      TEXT NOT NULL,               -- when to use it
        how          TEXT NOT NULL,
        previous     TEXT,                        -- the same before the last change, as JSON
        is_on        INTEGER NOT NULL DEFAULT 1,
        draft        INTEGER NOT NULL DEFAULT 0,  -- does nothing until the user keeps it
        replaces     TEXT NOT NULL DEFAULT '',    -- the skill a draft would change
        learned      INTEGER NOT NULL DEFAULT 0,  -- Groot worked it out by itself
        created_at   TEXT NOT NULL,               -- UTC, so text order is time order
        changed_at   TEXT NOT NULL,
        uses         INTEGER NOT NULL DEFAULT 0,
        last_used_at TEXT,
        deleted_at   TEXT
    );
    CREATE UNIQUE INDEX skills_title ON skills (title COLLATE NOCASE)
        WHERE deleted_at IS NULL AND draft = 0;
    """,
)


@dataclass(frozen=True)
class KeptSkill:
    id: str
    skill: Skill
    previous: Skill | None
    # Whether that one was worked out by Groot.
    previous_learned: bool
    on: bool
    draft: bool
    replaces: str
    learned: bool
    created_at: datetime
    changed_at: datetime
    uses: int
    last_used_at: datetime | None
    deleted_at: datetime | None


class SkillStore:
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

    def kept(self) -> list[KeptSkill]:
        """Those Groot has, by title."""
        return self._read("WHERE deleted_at IS NULL AND draft = 0 ORDER BY title COLLATE NOCASE")

    def drafts(self) -> list[KeptSkill]:
        """Those that wait for the user, the latest first."""
        return self._read("WHERE deleted_at IS NULL AND draft = 1 ORDER BY changed_at DESC, id")

    def deleted(self) -> list[KeptSkill]:
        """Those that can come back, the last deleted first."""
        return self._read("WHERE deleted_at IS NOT NULL ORDER BY deleted_at DESC, id")

    def get(self, skill_id: str) -> KeptSkill | None:
        """The one with this id, a draft or a deleted one included."""
        found = self._read("WHERE id = ?", skill_id)
        return found[0] if found else None

    def titled(self, title: str) -> KeptSkill | None:
        found = self._read(
            "WHERE title = ? COLLATE NOCASE AND deleted_at IS NULL AND draft = 0", title
        )
        return found[0] if found else None

    def add(
        self,
        skill: Skill,
        now: datetime,
        *,
        learned: bool = False,
        draft: bool = False,
        replaces: str = "",
    ) -> KeptSkill:
        skill_id, at = secrets.token_hex(4), _utc(now)
        with self._conn:
            self._conn.execute(
                "INSERT INTO skills (id, title, applies, how, learned, draft, replaces,"
                " created_at, changed_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    skill_id,
                    skill.title,
                    skill.when,
                    skill.how,
                    learned,
                    draft,
                    replaces,
                    at,
                    at,
                ),
            )
        return self._one(skill_id)

    def change(self, old: KeptSkill, skill: Skill, now: datetime, *, learned: bool) -> KeptSkill:
        """Gives it another text. The one before can come back. One that is off stays off."""
        before = old.skill.model_dump() | {"learned": old.learned}
        with self._conn:
            self._conn.execute(
                "UPDATE skills SET title = ?, applies = ?, how = ?, previous = ?, learned = ?,"
                " changed_at = ? WHERE id = ?",
                (
                    skill.title,
                    skill.when,
                    skill.how,
                    json.dumps(before, ensure_ascii=False),
                    learned,
                    _utc(now),
                    old.id,
                ),
            )
        return self._one(old.id)

    def keep(self, draft: KeptSkill, now: datetime) -> KeptSkill:
        """Makes a draft a skill of its own."""
        with self._conn:
            self._conn.execute(
                "UPDATE skills SET draft = 0, replaces = '', changed_at = ? WHERE id = ?",
                (_utc(now), draft.id),
            )
        return self._one(draft.id)

    def turn(self, skill_id: str, *, on: bool) -> None:
        with self._conn:
            self._conn.execute("UPDATE skills SET is_on = ? WHERE id = ?", (on, skill_id))

    def mark_deleted(self, skill_id: str, now: datetime | None) -> None:
        """Deletes a skill, or with `now` as None brings it back."""
        with self._conn:
            self._conn.execute(
                "UPDATE skills SET deleted_at = ? WHERE id = ?",
                (_utc(now) if now else None, skill_id),
            )

    def remove(self, skill_id: str) -> None:
        """Drops it for good, on every device."""
        with self._conn:
            self._conn.execute("DELETE FROM skills WHERE id = ?", (skill_id,))

    def used(self, skill_id: str, now: datetime) -> None:
        with self._conn:
            self._conn.execute(
                "UPDATE skills SET uses = uses + 1, last_used_at = ? WHERE id = ?",
                (_utc(now), skill_id),
            )

    def purge(self, before: datetime) -> int:
        """Removes for good what was deleted before `before`, and drafts nobody has looked
        at since."""
        with self._conn, by_age(self._conn):
            cursor = self._conn.execute(
                "DELETE FROM skills WHERE deleted_at < ?1"
                " OR (deleted_at IS NULL AND draft = 1 AND changed_at < ?1)",
                (_utc(before),),
            )
        return cursor.rowcount

    def _one(self, skill_id: str) -> KeptSkill:
        return self._read("WHERE id = ?", skill_id)[0]

    def _read(self, where: str, *params: str) -> list[KeptSkill]:
        rows = self._conn.execute(f"SELECT * FROM skills {where}", params).fetchall()
        before = [json.loads(r["previous"] or "{}") for r in rows]
        return [
            KeptSkill(
                id=r["id"],
                # It was checked when it was written, here or on another device.
                skill=Skill.model_construct(title=r["title"], when=r["applies"], how=r["how"]),
                previous_learned=old.pop("learned", False),
                previous=Skill.model_construct(**old) if old else None,
                on=bool(r["is_on"]),
                draft=bool(r["draft"]),
                replaces=r["replaces"],
                learned=bool(r["learned"]),
                created_at=datetime.fromisoformat(r["created_at"]),
                changed_at=datetime.fromisoformat(r["changed_at"]),
                uses=r["uses"],
                last_used_at=_moment(r["last_used_at"]),
                deleted_at=_moment(r["deleted_at"]),
            )
            for r, old in zip(rows, before, strict=True)
        ]


def _moment(text: str | None) -> datetime | None:
    return datetime.fromisoformat(text) if text else None


def _utc(moment: datetime) -> str:
    return moment.astimezone(UTC).isoformat()
