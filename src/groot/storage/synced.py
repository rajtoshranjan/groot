"""Which of Groot's databases are the same on every device, and what is particular to each.

A table or a column that isn't here stays on its device. A new one that should be everywhere
needs nothing more than its line, or its name, below. Naming them, rather than taking what a
database happens to have, keeps two devices alike when one of them has a column left over from
a version that was only tried.
"""

import hashlib
import json
import sqlite3
from collections.abc import Mapping
from typing import Any

from groot.config import Settings
from groot.domain.skills import TITLE_CHARS
from groot.storage.sync import SyncedDatabase, Table

# Where documents go whose workspace was deleted on another device meanwhile.
FOUND_AGAIN = "found-again"
FOUND_AGAIN_TITLE = "Kept from a deleted workspace"
# What a file is called that lost to another version of it.
OTHER = " (other version)"
OTHER_SUMMARY = "Two of your devices replaced this file; this is the earlier one."
TITLE_LIMIT = 120
NAME_LIMIT = 40
# What of a notebook entry its revisions keep, and which of it are lists.
SNAPSHOT = (
    "kind",
    "title",
    "container",
    "summary",
    "body",
    "type",
    "status",
    "tags",
    "due",
    "links",
    "parent",
    "dependencies",
)
LISTS = ("tags", "links", "dependencies")


def _numbered(text: str, ending: str, limit: int) -> str:
    return text[: limit - len(ending)] + ending


def _another_title(row: Mapping[str, Any], number: int) -> dict[str, Any]:
    return {"title": _numbered(row["title"], f" ({number})", TITLE_LIMIT)}


def _another_skill(row: Mapping[str, Any], number: int) -> dict[str, Any]:
    return {"title": _numbered(row["title"], f" ({number})", TITLE_CHARS)}


def _another_tool(row: Mapping[str, Any], number: int) -> dict[str, Any]:
    name = _numbered(row["name"], f"_{number}", NAME_LIMIT)
    return {"name": name, "plan": json.dumps(json.loads(row["plan"]) | {"name": name})}


def keep_revision(db: sqlite3.Connection, ref: str, snapshot: str) -> int | None:
    """Keeps an earlier text of an entry under a number of its own, after all there are: two
    devices count by themselves while they are apart. The number, unless the entry is gone."""
    row = db.execute(
        """SELECT max(revision, (SELECT coalesce(max(revision), 0) + 1 FROM history WHERE id = ?1))
           FROM entries WHERE id = ?1""",
        (ref,),
    ).fetchone()
    if row is None:
        return None
    db.execute("INSERT INTO history VALUES (?, ?, ?)", (ref, row[0], snapshot))
    return int(row[0])


def _set_aside(db: sqlite3.Connection, ref: str, snapshot: str) -> None:
    if (kept := keep_revision(db, ref, snapshot)) is not None:
        db.execute("UPDATE entries SET revision = ? WHERE id = ?", (kept + 1, ref))


def _as_revision(db: sqlite3.Connection, row: Mapping[str, Any]) -> None:
    """Keeps a text that lost as a revision of its entry, like any earlier one."""
    entry = {name: json.loads(row[name]) if name in LISTS else row[name] for name in SNAPSHOT}
    _set_aside(db, row["id"], json.dumps(entry, ensure_ascii=False))


def _renumbered(db: sqlite3.Connection, row: Mapping[str, Any]) -> None:
    """Two devices gave one number to two earlier texts: both are kept."""
    _set_aside(db, row["id"], row["snapshot"])


def _as_document(db: sqlite3.Connection, row: Mapping[str, Any]) -> None:
    """Two devices replaced one file: the copy that lost becomes a document of its own. Its id
    is the same on both, which find that out by themselves."""
    ref = hashlib.sha256(row["folder"].encode()).hexdigest()[:12]
    db.execute(
        """INSERT OR IGNORE INTO entries
               (id, kind, container, title, summary, body, type, status, tags, links,
                dependencies, created, updated, revision)
           SELECT ?, kind, container, substr(title, 1, ?) || ?, ?, '', type, status, tags, '[]',
                  '[]', created, updated, 1
           FROM entries WHERE id = ?""",
        (ref, TITLE_LIMIT - len(OTHER), OTHER, OTHER_SUMMARY, row["entry"]),
    )
    db.execute(
        """INSERT OR IGNORE INTO files
           SELECT id, ?, ?, ? FROM entries WHERE id = ?""",
        (row["folder"], row["name"], row["size"], ref),
    )


def _find_place(db: sqlite3.Connection, row: Mapping[str, Any], column: str) -> bool:
    """A document whose workspace is gone gets one; what was inside a document goes with it."""
    if column != "container":
        return False
    if row["kind"] != "document":
        db.execute("DELETE FROM entries WHERE id = ?", (row["id"],))
        return True
    db.execute(
        """INSERT OR IGNORE INTO entries
               (id, kind, title, summary, body, type, status, tags, links, dependencies,
                created, updated, revision)
           VALUES (?, 'space', ?, '', '', 'note', 'open', '[]', '[]', '[]', ?, ?, 1)""",
        (FOUND_AGAIN, FOUND_AGAIN_TITLE, row["updated"], row["updated"]),
    )
    db.execute("UPDATE entries SET container = ? WHERE id = ?", (FOUND_AGAIN, row["id"]))
    return True


TABLES: dict[str, tuple[Table, ...]] = {
    "todos": (
        Table(
            "todos",
            ("id",),
            (
                "id",
                "text",
                "due_at",
                "created_at",
                "done_at",
                "nudged_at",
                "workspace_ref",
            ),
            cells=True,
            keep=("text",),
        ),
    ),
    "reminders": (
        Table(
            "reminders",
            ("id",),
            (
                "id",
                "text",
                "due_at",
                "created_at",
                "delivered_at",
                "repeat",
                "between_hours",
                "until",
                "first_at",
                "workspace_ref",
            ),
            cells=True,
            keep=("text",),
        ),
    ),
    "schedules": (
        Table(
            "tasks",
            ("id",),
            (
                "id",
                "title",
                "task",
                "due_at",
                "first_at",
                "repeat",
                "between_hours",
                "until",
                "created_at",
                "last_at",
                "last",
                "tries",
                "failures",
                "paused",
                "vouched",
            ),
            cells=True,
            keep=("task",),
        ),
    ),
    "tasks": (
        Table(
            "tasks",
            ("id",),
            ("id", "title", "status", "created_at", "updated_at", "owner", "device"),
            cells=True,
        ),
        Table("notes", ("id",), ("id", "task_id", "kind", "text", "created_at")),
        Table("parts", ("task_id", "position"), ("task_id", "position", "text", "status", "found")),
    ),
    "notebook": (
        Table(
            "entries",
            ("id",),
            # Without `rowid`: its number in this device's search index.
            ("id", *SNAPSHOT, "created", "updated", "revision"),
            cells=True,
            keep=tuple(name for name in SNAPSHOT if name not in ("kind", "container")),
            same=(
                "kind = :kind AND kind IN ('space', 'section') AND container IS :container"
                " AND title = :title COLLATE NOCASE"
            ),
            another=_another_title,
            set_aside=_as_revision,
            adopt=_find_place,
            lists={"links": "entries", "dependencies": "entries"},
        ),
        Table(
            "history",
            ("id", "revision"),
            ("id", "revision", "snapshot"),
            keep=("snapshot",),
            set_aside=_renumbered,
            of=("id", "entries"),
        ),
        Table(
            "runs",
            ("id",),
            (
                "id",
                "agent",
                "title",
                "space",
                "state",
                "started",
                "ended",
                "report",
                "error",
                "inputs",
                "resumes",
                "owner",
                "told",
                "device",
            ),
        ),
        Table(
            "files",
            ("entry",),
            ("entry", "folder", "name", "size"),
            keep=("folder",),
            set_aside=_as_document,
        ),
    ),
    "board": (
        Table(
            "cards",
            ("id",),
            ("id", "face", "previous", "kept", "created_at", "changed_at", "down_at"),
            cells=True,
            keep=("face",),
        ),
    ),
    "toolbox": (
        Table(
            "tools",
            ("id",),
            (
                "id",
                "name",
                "plan",
                "previous",
                "is_on",
                "created_at",
                "changed_at",
                "runs",
                "last_run_at",
                "last_error",
                "deleted_at",
                "folders_on",
            ),
            cells=True,
            keep=("plan",),
            same="name = :name AND deleted_at IS NULL AND :deleted_at IS NULL",
            another=_another_tool,
        ),
        Table(
            "timers",
            ("id",),
            (
                "id",
                "tool_id",
                "title",
                "arguments",
                "tell",
                "wording",
                "once",
                "due_at",
                "first_at",
                "repeat",
                "between_hours",
                "until",
                "seen",
                "told_on",
                "told",
                "failures",
                "paused",
            ),
            cells=True,
        ),
    ),
    "skills": (
        Table(
            "skills",
            ("id",),
            (
                "id",
                "title",
                "applies",
                "how",
                "previous",
                "is_on",
                "draft",
                "replaces",
                "learned",
                "created_at",
                "changed_at",
                "uses",
                "last_used_at",
                "deleted_at",
            ),
            cells=True,
            keep=("how",),
            same=(
                "title = :title COLLATE NOCASE AND deleted_at IS NULL AND :deleted_at IS NULL"
                " AND draft = 0 AND :draft = 0"
            ),
            another=_another_skill,
        ),
    ),
    "approvals": (
        Table("rules", ("id",), ("id", "created_at", "tool", "permission", "same")),
        Table("ran", ("action",), ("action", "at", "why")),
    ),
    "groot": (
        Table(
            "request_log",
            ("id",),
            (
                "id",
                "created_at",
                "client",
                "event_type",
                "provider",
                "model",
                "outcome",
                "tools_called",
                "input_tokens",
                "output_tokens",
                "cache_read_tokens",
                "cache_write_tokens",
                "latency_ms",
                "screen",
                "followup",
                "images",
                "cold_input",
            ),
        ),
        Table("request_timing", ("request_id", "stage"), ("request_id", "stage", "ms", "count")),
        Table(
            "pending_actions",
            ("id",),
            (
                "id",
                "created_at",
                "request_id",
                "tool",
                "arguments",
                "permission",
                "tainted",
                "status",
                "decided_at",
                "result",
                "device",
            ),
        ),
        Table("alerted_messages", ("message_id",), ("message_id", "alerted_at")),
        Table(
            "briefings",
            ("id",),
            (
                "id",
                "created_at",
                "local_date",
                "events",
                "rulebook_surfaced",
                "judged_surfaced",
                "sent",
            ),
        ),
        Table(
            "write_log", ("id",), ("id", "created_at", "request_id", "tool", "permission", "ref")
        ),
        Table("told", ("key",), ("key", "told_at", "in_briefing")),
        Table(
            "preparation",
            ("id",),
            (
                "id",
                "created_at",
                "provider",
                "model",
                "input_tokens",
                "cache_read_tokens",
                "cache_write_tokens",
                "output_tokens",
            ),
        ),
        Table("device_places", ("here",), ("here", "added_at", "place")),
    ),
    "journal": (
        Table(
            "entries",
            ("id",),
            ("id", "at", "said", "answered", "tainted", "remember", "learned"),
        ),
    ),
    "trace": (
        Table(
            "requests",
            ("id",),
            (
                "id",
                "parent",
                "started_at",
                "client",
                "kind",
                "text",
                "answer",
                "outcome",
                "latency_ms",
                "error",
                "details",
            ),
        ),
        Table(
            "steps",
            ("id",),
            ("id", "request_id", "at", "kind", "name", "status", "duration_ms", "detail"),
            of=("request_id", "requests"),
        ),
    ),
}
# Those with an index of their words, which keeps deleted ones until its parts are merged.
INDEXED = ("notebook", "journal")


def synced_databases(settings: Settings) -> list[SyncedDatabase]:
    """In the order a new device gets them: what a question needs first."""
    paths = {
        "todos": settings.todos_path,
        "reminders": settings.reminders_path,
        "schedules": settings.schedules_path,
        "tasks": settings.tasks_path,
        "notebook": settings.workspace_path,
        "board": settings.board_path,
        "toolbox": settings.toolbox_path,
        "skills": settings.skills_path,
        "approvals": settings.approvals_path,
        "groot": settings.db_path,
        "journal": settings.journal_path,
        "trace": settings.trace_db_path,
    }
    return [
        SyncedDatabase(
            name,
            paths[name],
            tables,
            tidy="INSERT INTO search(search) VALUES ('optimize')" if name in INDEXED else "",
        )
        for name, tables in TABLES.items()
    ]
