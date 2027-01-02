"""One database, the same on each of the user's devices.

The stores know nothing of this. SQLite's own triggers note, in the transaction that makes a
change, which part of which row changed and when. Other devices ask for what changed after the
point they have read up to, and take from it whatever is later than what they have. So any two
devices can catch up with each other, in any order and as often as they like, and end up with
the same rows. No device puts the changes in order for the others.

- What is kept is the state, never a list of past texts: something forgotten is gone, and only
  its key remains, so that a device that was away forgets it too.
- A deletion wins over an edit. Two edits of one part: the later wins, and the other is handed
  back (`Lost`) if neither had seen the other.
- With one device there are no triggers and no notes: nothing here costs anything then.
"""

import hashlib
import json
import secrets
import sqlite3
import threading
from collections.abc import Callable, Iterator, Mapping, Sequence
from contextlib import closing, contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, TypeAlias

from groot.domain.sync import Cursor, Page, Part, Row, Value
from groot.errors import SyncError

# The part of a row whose version says when it was added or deleted.
ROW = ""
# The one part of a row that is written whole.
ALL = "*"
# What a newcomer brings is older than anything the others have.
BEFORE_ALL = 1
# About how much one page holds, in bytes. One row more may be in it, however long.
PAGE_BYTES = 1_000_000
# How many times what belonged to something deleted is looked for: it may have had parts too.
MENDING_ROUNDS = 10
MOST_OF_ONE_NAME = 1000
PREFIX = "_sync_"
# How long to wait for somebody else who is writing.
BUSY_SECONDS = 5
# What was deleted from a table whose key is one column.
_GONE = (
    "(SELECT json_extract(pk, '$[0]') FROM _sync_rows WHERE tbl = '{}' AND part = '' AND gone = 1)"
)

_NOW = "(CAST((julianday('now') - 2440587.5) * 86400000 AS INTEGER) * 65536)"
_TICK = f"UPDATE _sync_clock SET seq = seq + 1, stamp = max(stamp + 1, {_NOW})"
_NOTES = """
CREATE TABLE IF NOT EXISTS _sync_clock (
    one      INTEGER PRIMARY KEY CHECK (one = 1),
    site     TEXT NOT NULL,             -- this device
    epoch    TEXT NOT NULL,             -- this copy: made anew, it is read from the start
    stamp    INTEGER NOT NULL,          -- the latest time given to a change
    seq      INTEGER NOT NULL,          -- counts the changes to this copy
    -- What is written now: 0 a change made here, 1 one that came from another device, 2 what
    -- is dropped for its age, which every device does for itself.
    applying INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS _sync_rows (
    tbl   TEXT NOT NULL,
    pk    TEXT NOT NULL,
    part  TEXT NOT NULL,
    stamp INTEGER NOT NULL,
    site  TEXT NOT NULL,
    seq   INTEGER NOT NULL,
    gone  INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (tbl, pk, part)
) WITHOUT ROWID;
CREATE INDEX IF NOT EXISTS _sync_rows_seq ON _sync_rows (seq);
CREATE TABLE IF NOT EXISTS _sync_peers (
    peer  TEXT PRIMARY KEY,
    epoch TEXT NOT NULL,
    after INTEGER NOT NULL
);
-- Up to when everything is here that was written on a device; and, while there is more to
-- come from the one that is asked, up to when it will be.
CREATE TABLE IF NOT EXISTS _sync_seen (site TEXT PRIMARY KEY, stamp INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS _sync_coming (
    peer  TEXT NOT NULL,
    site  TEXT NOT NULL,
    stamp INTEGER NOT NULL,
    PRIMARY KEY (peer, site)
) WITHOUT ROWID;
"""

Version: TypeAlias = tuple[int, str]


@dataclass(frozen=True)
class Table:
    """A table the devices share."""

    name: str
    key: tuple[str, ...]
    # Which of its columns are shared, the key's included. Any other means something on this
    # device only.
    columns: tuple[str, ...]
    # Whether two devices may change one row at a time, each a column of its own. If not, a
    # row is one thing: a line of a log.
    cells: bool = False
    # Columns whose overwritten text is worth handing back.
    keep: tuple[str, ...] = ()
    # Which rows have the name a row wants, and what tells two of one name apart.
    same: str = ""
    another: Callable[[Mapping[str, Any], int], dict[str, Any]] | None = None
    # Does itself what `keep` is for, given the row as it would have been.
    set_aside: Callable[[sqlite3.Connection, Mapping[str, Any]], None] | None = None
    # Finds a new place for a row when what a column of it names was deleted. Without, or
    # when it finds none, the row goes too, or the column is emptied if it may be.
    adopt: Callable[[sqlite3.Connection, Mapping[str, Any], str], bool] | None = None
    # A column that names what a row belongs to, and its table, where SQLite isn't told so.
    of: tuple[str, str] | None = None
    # Columns that hold a list of keys, and the table these are from.
    lists: Mapping[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class Lost:
    """What somebody wrote, and a later change by somebody who hadn't seen it replaced."""

    store: str
    table: str
    key: str
    column: str
    value: Value
    stamp: int
    site: str


@dataclass(frozen=True)
class Applied:
    """What came of taking another device's changes."""

    tables: frozenset[str] = frozenset()
    lost: tuple[Lost, ...] = ()

    def __add__(self, other: "Applied") -> "Applied":
        return Applied(self.tables | other.tables, self.lost + other.lost)


@dataclass
class _Known:
    """What is noted about one row here."""

    row: tuple[Version, bool] | None = None
    seqs: dict[str, int] = field(default_factory=dict)
    parts: dict[str, Version] = field(default_factory=dict)

    @property
    def alive(self) -> bool:
        return self.row is not None and not self.row[1]

    def of(self, part: str) -> Version:
        assert self.row is not None
        return self.parts.get(part, self.row[0])

    def seq_of(self, part: str) -> int:
        return self.seqs.get(part, self.seqs.get(ROW, 0))


class SyncedDatabase:
    """The one connection through which a database is kept the same. It may be used from any
    thread, one at a time."""

    def __init__(self, name: str, path: Path, tables: Sequence[Table], *, tidy: str = "") -> None:
        """`tidy`: what leaves nothing of deleted words in the index they are searched by."""
        self.name = name
        self._tidy = tidy
        self.path = path
        self.tables = {table.name: table for table in tables}
        self._lock = threading.RLock()
        self._conn: sqlite3.Connection | None = None
        self._columns: dict[str, tuple[str, ...]] = {}
        # Whether something came that may belong to what isn't here (any more).
        self._unmended = False

    # Being kept, and not

    def attach(self, site: str, *, newcomer: bool = False) -> None:
        """Notes every change from now on, and all there is that isn't noted yet. What a
        newcomer brings gives way to what the others have of the same."""
        with self._lock:
            db = self._db()
            db.executescript(_NOTES)
            with self._writing():
                db.execute(
                    f"INSERT OR IGNORE INTO _sync_clock VALUES (1, ?, ?, {_NOW}, 0, 0)",
                    (site, secrets.token_hex(8)),
                )
                db.execute("UPDATE _sync_clock SET site = ?", (site,))
                self._columns.clear()
                for table in self.tables.values():
                    self._note_unnoted(table, newcomer=newcomer)
                self._make_triggers()

    def detach(self) -> None:
        """Nobody to share with: the database is as it was before."""
        with self._lock:
            db = self._db()
            with self._writing():
                drop_triggers(db)
                for table in ("rows", "clock", "peers", "seen", "coming"):
                    db.execute(f"DROP TABLE IF EXISTS {PREFIX}{table}")

    def attached(self) -> bool:
        if not self.path.exists():
            return False
        with self._lock:
            found = self._db().execute("SELECT 1 FROM sqlite_master WHERE name = '_sync_clock'")
            return found.fetchone() is not None

    def empty(self) -> None:
        """Deletes every shared row here, and only here."""
        with self._lock:
            self.detach()
            with self._writing():
                for table in self.tables:
                    self._db().execute(f"DELETE FROM {table}")
            self._db().execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchall()

    def holds(self, table: str) -> bool:
        """Whether there is anything in a table."""
        if not self.path.exists():
            return False
        with self._lock:
            return self._db().execute(f"SELECT 1 FROM {table} LIMIT 1").fetchone() is not None

    def close(self) -> None:
        with self._lock:
            if self._conn is not None:
                self._conn.close()
                self._conn = None

    def shape(self) -> str:
        """Which tables and columns are shared. Only databases of one shape can be the same."""
        with self._lock:
            self._columns.clear()
            columns = {name: sorted(self._of(table)) for name, table in self.tables.items()}
        return hashlib.sha256(json.dumps(columns, sort_keys=True).encode()).hexdigest()[:16]

    # What others ask for

    def upto(self) -> int:
        """How far this copy has got."""
        with self._lock:
            return int(self._clock()["seq"])

    def epoch(self) -> str:
        with self._lock:
            return str(self._clock()["epoch"])

    def cursor(self, peer: str) -> Cursor:
        """Which copy of `peer`'s has been read here, and up to where."""
        with self._lock:
            row = self._db().execute("SELECT * FROM _sync_peers WHERE peer = ?", (peer,)).fetchone()
        return (row["epoch"], row["after"]) if row else ("", 0)

    def changes(self, epoch: str, after: int, *, limit: int = PAGE_BYTES) -> Page:
        """What changed here after that point; all there is for who has read another copy."""
        with self._lock:
            db = self._db()
            db.execute("BEGIN")
            try:
                clock = self._clock()
                if epoch != clock["epoch"] or after > clock["seq"]:
                    after = 0
                return self._page(clock["epoch"], after, limit)
            finally:
                db.execute("COMMIT")

    def _page(self, epoch: str, after: int, limit: int) -> Page:
        rows: dict[tuple[str, str], Row] = {}
        size, upto = 0, after
        noted = self._db().execute("SELECT * FROM _sync_rows WHERE seq > ? ORDER BY seq", (after,))
        for note in noted:
            table, at = self.tables.get(note["tbl"]), (note["tbl"], note["pk"])
            if table is None:
                upto = note["seq"]
                continue
            # What changed at once has one number: a page never ends in the middle of it.
            if size >= limit and note["seq"] != upto:
                return Page(epoch=epoch, upto=upto, more=True, rows=list(rows.values()))
            upto = note["seq"]
            if (known := rows.get(at)) is not None and known.whole:
                continue
            row = self._row(table, note)
            if row is None:
                continue
            size += _size(row)
            rows[at] = (
                row
                if known is None or row.whole
                else known.model_copy(update={"parts": known.parts | row.parts})
            )
        return Page(epoch=epoch, upto=upto, rows=list(rows.values()))

    def _row(self, table: Table, note: sqlite3.Row) -> Row | None:
        """The row a note is about, with what the note says changed."""
        known = self._known(table.name, note["pk"])
        if known.row is None:
            return None
        (stamp, site), gone = known.row
        row = Row(table=table.name, key=note["pk"], stamp=stamp, site=site, gone=gone, whole=True)
        if gone:
            return row
        values = self._values(table, note["pk"])
        if values is None:
            return None
        whole = note["part"] == ROW
        parts = {
            name: Part(
                stamp=known.of(name)[0],
                site=known.of(name)[1],
                values={column: values[column] for column in columns},
            )
            for name, columns in self._parts(table).items()
            if whole or name == note["part"]
        }
        return row.model_copy(update={"whole": whole, "parts": parts})

    # What others have

    def apply(
        self,
        peer: str,
        page: Page,
        *,
        peer_has: Cursor,
        keep: Callable[[Sequence[Lost]], None] = lambda lost: None,
    ) -> Applied:
        """Takes what is later than what is here, all of the page or nothing. `peer_has`: how
        far `peer` had read this copy when it made the page. `keep` puts aside what was
        replaced, before that is final."""
        with self._lock:
            clock = self._clock()
            has = peer_has[1] if peer_has[0] == clock["epoch"] else 0
            taking = _Taking(self, str(clock["site"]), has)
            with self._writing(applying=True):
                try:
                    for row in page.rows:
                        taking.take(row)
                except (sqlite3.Error, KeyError, ValueError) as exc:
                    raise SyncError(f"a change to {self.name} can't be read: {exc}") from exc
                taking.finish(peer, more=page.more)
                self._db().execute(
                    "INSERT OR REPLACE INTO _sync_peers VALUES (?, ?, ?)",
                    (peer, page.epoch, page.upto),
                )
                # Whatever is written from here on is this device's own doing.
                self._db().execute("UPDATE _sync_clock SET applying = 0")
                self._unmended = self._unmended or bool(taking.tables) or taking.deleted
                if self._unmended and not page.more:
                    self._mend()
                if taking.deleted and self._tidy:
                    self._db().execute(self._tidy)
                if taking.lost:
                    keep(taking.lost)
            if not page.more:
                self._unmended = False
            return Applied(frozenset(taking.tables), tuple(taking.lost))

    def empty_log(self) -> bool:
        """What was deleted is in the log of changes until that is emptied. It can't be while
        somebody reads, and isn't waited for: then it is still to be done."""
        with self._lock:
            db = self._db()
            db.execute("PRAGMA busy_timeout = 0")
            [(busy, *_)] = db.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchall()
            db.execute(f"PRAGMA busy_timeout = {BUSY_SECONDS * 1000}")
            return not busy

    def _mend(self) -> None:
        """What belonged to something deleted elsewhere meanwhile goes too, or finds a new
        place. What belongs to something that only hasn't come yet is left as it is."""
        db = self._db()
        if db.execute("SELECT 1 FROM _sync_rows WHERE gone = 1 LIMIT 1").fetchone() is None:
            return
        for table in self.tables.values():
            for column, named in table.lists.items():
                gone = f"value IN {_GONE.format(named)}"
                db.execute(
                    f"""UPDATE {table.name} SET {column} = (
                            SELECT json_group_array(value) FROM json_each({table.name}.{column})
                            WHERE NOT {gone})
                        WHERE EXISTS (
                            SELECT 1 FROM json_each({table.name}.{column}) WHERE {gone})"""
                )
        for _ in range(MENDING_ROUNDS):
            loose = self._loose()
            for table, rowid, column in loose:
                self._settle(table, rowid, column)
            if not loose:
                return

    def _loose(self) -> list[tuple[Table, int, str]]:
        """Rows that belong to something deleted, and the column that says to what."""
        db = self._db()
        columns = {
            (name, key["id"]): (key["from"], key["table"])
            for name in self.tables
            for key in db.execute(f"PRAGMA foreign_key_list({name})")
        }
        found: list[tuple[Table, int, str]] = []
        for name, rowid, _, number in db.execute("PRAGMA foreign_key_check").fetchall():
            column, named = columns[name, number]
            gone = db.execute(
                f"SELECT 1 FROM {name} WHERE rowid = ? AND {column} IN {_GONE.format(named)}",
                (rowid,),
            )
            if gone.fetchone() is not None:
                found.append((self.tables[name], rowid, column))
        for table in self.tables.values():
            if table.of is not None:
                column, named = table.of
                rows = db.execute(
                    f"SELECT rowid FROM {table.name} WHERE {column} IN {_GONE.format(named)}"
                )
                found += [(table, row["rowid"], column) for row in rows]
        return found

    def _settle(self, table: Table, rowid: int, column: str) -> None:
        db = self._db()
        row = db.execute(f"SELECT * FROM {table.name} WHERE rowid = ?", (rowid,)).fetchone()
        if row is None or (table.adopt is not None and table.adopt(db, dict(row), column)):
            return
        needed = next(
            info["notnull"] or info["pk"]
            for info in db.execute(f"PRAGMA table_info({table.name})")
            if info["name"] == column
        )
        if needed:
            db.execute(f"DELETE FROM {table.name} WHERE rowid = ?", (rowid,))
        else:
            db.execute(f"UPDATE {table.name} SET {column} = NULL WHERE rowid = ?", (rowid,))

    # What the user undoes, and what is no longer needed

    def bring_back(self, copy: Path) -> bool:
        """Adds the rows of an earlier copy of this database that aren't here, as a change
        made now. What is here stays as it is. Whether there were any."""
        with self._lock, closing(sqlite3.connect(f"{copy.as_uri()}?mode=ro", uri=True)) as before:
            before.row_factory = sqlite3.Row
            with self._writing():
                return any([self._add_missing(table, before) for table in self.tables.values()])

    def _add_missing(self, table: Table, before: sqlite3.Connection) -> bool:
        db, key = self._db(), _key_of(table, "")
        there = _columns_of(before, table.name)
        columns = [column for column in self._of(table) if column in there]
        if not set(table.key) <= set(columns):
            return False
        here = {row[0] for row in db.execute(f"SELECT {key} FROM {table.name}")}
        added = False
        for row in before.execute(f"SELECT {key} _key, {', '.join(columns)} FROM {table.name}"):
            if row["_key"] not in here:
                added = self._add(table, {name: row[name] for name in columns}) or added
        return added

    def _add(self, table: Table, row: Mapping[str, Any]) -> bool:
        """Adds a row, under another name when its own is taken."""
        for number in range(1, MOST_OF_ONE_NAME):
            values = {**row, **(table.another(row, number) if table.another and number > 1 else {})}
            marks = ", ".join("?" * len(values))
            try:
                self._db().execute(
                    f"INSERT INTO {table.name} ({', '.join(values)}) VALUES ({marks})",
                    tuple(values.values()),
                )
            except sqlite3.IntegrityError:
                if table.another is None:
                    return False
                continue
            return True
        return False

    def put_back(self, lost: Lost) -> bool:
        """Writes a lost text again, as a change made now. False when its row is gone."""
        table = self.tables[lost.table]
        if lost.column not in self._of(table):
            raise SyncError(f"{lost.table} has no {lost.column}")
        with self._lock, self._writing():
            cursor = self._db().execute(
                f"UPDATE {table.name} SET {lost.column} = ? WHERE {_where(table)}",
                (lost.value, *json.loads(lost.key)),
            )
        return cursor.rowcount == 1

    def deleted(self, after: int) -> list[tuple[str, str]]:
        """What was deleted since, here or elsewhere: the table and the key of each."""
        with self._lock:
            rows = self._db().execute(
                "SELECT tbl, pk FROM _sync_rows WHERE seq > ? AND gone = 1", (after,)
            )
            return [(row["tbl"], row["pk"]) for row in rows]

    def stamps(self, table: str) -> dict[str, Version]:
        """When each row of a table was added, by its key."""
        with self._lock:
            rows = self._db().execute(
                "SELECT pk, stamp, site FROM _sync_rows WHERE tbl = ? AND part = '' AND gone = 0",
                (table,),
            )
            return {row["pk"]: (row["stamp"], row["site"]) for row in rows}

    # Below

    @contextmanager
    def reading(self) -> Iterator[sqlite3.Connection]:
        with self._lock:
            yield self._db()

    @contextmanager
    def writing(self) -> Iterator[sqlite3.Connection]:
        """For what this device changes itself: noted like any store's change."""
        with self._lock, self._writing():
            yield self._db()

    def _db(self) -> sqlite3.Connection:
        if self._conn is None:
            conn = sqlite3.connect(
                self.path, timeout=BUSY_SECONDS, isolation_level=None, check_same_thread=False
            )
            conn.row_factory = sqlite3.Row
            # What is deleted is overwritten, whichever store it was.
            conn.execute("PRAGMA secure_delete = ON")
            self._conn = conn
        return self._conn

    @contextmanager
    def _writing(self, *, applying: bool = False) -> Iterator[None]:
        db = self._db()
        if db.in_transaction:
            # Part of what is being written already.
            yield
            return
        db.execute("BEGIN IMMEDIATE")
        try:
            if applying:
                db.execute("UPDATE _sync_clock SET applying = 1")
            yield
            if applying:
                db.execute("UPDATE _sync_clock SET applying = 0")
            db.execute("COMMIT")
        except BaseException:
            db.execute("ROLLBACK")
            raise

    def _clock(self) -> sqlite3.Row:
        row: sqlite3.Row | None = None
        if self.attached():
            row = self._db().execute("SELECT * FROM _sync_clock").fetchone()
        if row is None:
            raise SyncError(f"{self.name} isn't shared with other devices")
        return row

    def _of(self, table: Table) -> tuple[str, ...]:
        """The shared columns, the key's included."""
        if table.name not in self._columns:
            self._columns[table.name] = tuple(
                column for column in _columns_of(self._db(), table.name) if column in table.columns
            )
        return self._columns[table.name]

    def _parts(self, table: Table) -> dict[str, tuple[str, ...]]:
        rest = tuple(column for column in self._of(table) if column not in table.key)
        return {column: (column,) for column in rest} if table.cells else {ALL: rest}

    def _known(self, table: str, key: str) -> _Known:
        known = _Known()
        for note in self._db().execute(
            "SELECT * FROM _sync_rows WHERE tbl = ? AND pk = ?", (table, key)
        ):
            version = (note["stamp"], note["site"])
            known.seqs[note["part"]] = note["seq"]
            if note["part"] == ROW:
                known.row = (version, bool(note["gone"]))
            else:
                known.parts[note["part"]] = version
        return known

    def _values(self, table: Table, key: str) -> dict[str, Any] | None:
        row = (
            self._db()
            .execute(f"SELECT * FROM {table.name} WHERE {_where(table)}", json.loads(key))
            .fetchone()
        )
        return dict(row) if row else None

    def _note_unnoted(self, table: Table, *, newcomer: bool) -> None:
        db, key = self._db(), _key_of(table, "")
        alive = (
            f"SELECT 1 FROM _sync_rows WHERE tbl = '{table.name}' AND pk = {key}"
            " AND part = '' AND gone = 0"
        )
        # A row that was deleted, and is here again.
        db.execute(
            f"DELETE FROM _sync_rows WHERE tbl = '{table.name}' AND gone = 1"
            f" AND pk IN (SELECT {key} FROM {table.name})"
        )
        stamp = str(BEFORE_ALL) if newcomer else "clock.stamp + place"
        added = db.execute(
            f"""INSERT INTO _sync_rows
                SELECT '{table.name}', pk, '', {stamp}, clock.site, clock.seq + place, 0
                FROM (SELECT {key} pk, row_number() OVER (ORDER BY rowid) place
                      FROM {table.name} WHERE NOT EXISTS ({alive})), _sync_clock clock"""
        ).rowcount
        gone = db.execute(
            f"""SELECT pk FROM _sync_rows WHERE tbl = '{table.name}' AND part = '' AND gone = 0
                AND pk NOT IN (SELECT {key} FROM {table.name})"""
        ).fetchall()
        db.execute(
            f"UPDATE _sync_clock SET seq = seq + ?, stamp = max(stamp + ?, {_NOW})", (added, added)
        )
        for row in gone:
            db.execute(_TICK)
            db.execute("DELETE FROM _sync_rows WHERE tbl = ? AND pk = ?", (table.name, row["pk"]))
            db.execute(
                "INSERT INTO _sync_rows SELECT ?, ?, '', stamp, site, seq, 1 FROM _sync_clock",
                (table.name, row["pk"]),
            )

    def _make_triggers(self) -> None:
        db = self._db()
        there = {
            row["name"]: row["sql"]
            for row in db.execute(
                "SELECT name, sql FROM sqlite_master WHERE type = 'trigger' AND name GLOB '_sync_*'"
            )
        }
        wanted = {
            name: sql
            for table in self.tables.values()
            for name, sql in _triggers(table, self._parts(table)).items()
        }
        for name in there:
            if there[name] != wanted.get(name):
                db.execute(f"DROP TRIGGER {name}")
        for name, sql in wanted.items():
            if there.get(name) != sql:
                db.execute(sql)


class _Taking:
    """One page of another device's changes, being written here."""

    def __init__(self, store: SyncedDatabase, site: str, has: int) -> None:
        self.tables: set[str] = set()
        self.lost: list[Lost] = []
        # Whether anything was, though it may not have been here.
        self.deleted = False
        self._store = store
        self._db = store._db()
        self._site = site
        self._has = has
        self._seen = {
            row["site"]: row["stamp"] for row in self._db.execute("SELECT * FROM _sync_seen")
        }
        self._latest: dict[str, int] = {}

    def take(self, row: Row) -> None:
        table = self._store.tables[row.table]
        self._heard((row.stamp, row.site))
        known = self._store._known(row.table, row.key)
        version = (row.stamp, row.site)
        if row.gone:
            if known.row is None or version > known.row[0]:
                self._delete(table, row, known)
            return
        for part in row.parts.values():
            self._heard((part.stamp, part.site))
        columns = self._store._parts(table)
        if any(set(part.values) != set(columns[name]) for name, part in row.parts.items()):
            raise SyncError(f"a change to {table.name} has other columns than here")
        if not known.alive:
            if row.whole and (known.row is None or version > known.row[0]):
                self._add(table, row)
            return
        self._change(table, row, known)

    def finish(self, peer: str, *, more: bool) -> None:
        """Changes come in the order in which `peer` got them, so something older may be on
        the pages still to come: only then is everything here up to the latest."""
        self._db.executemany(
            "INSERT INTO _sync_coming VALUES (?1, ?2, ?3) ON CONFLICT (peer, site)"
            " DO UPDATE SET stamp = max(stamp, ?3)",
            [(peer, site, stamp) for site, stamp in self._latest.items()],
        )
        if not more:
            self._db.execute(
                "INSERT INTO _sync_seen SELECT site, stamp FROM _sync_coming WHERE peer = ?"
                " ON CONFLICT (site) DO UPDATE SET stamp = max(stamp, excluded.stamp)",
                (peer,),
            )
            self._db.execute("DELETE FROM _sync_coming WHERE peer = ?", (peer,))
        if self._latest:
            # What is changed here from now on comes after all of this.
            self._db.execute(
                "UPDATE _sync_clock SET stamp = max(stamp, ?)", (max(self._latest.values()),)
            )

    def _heard(self, version: Version) -> None:
        stamp, site = version
        self._latest[site] = max(self._latest.get(site, 0), stamp)

    def _delete(self, table: Table, row: Row, known: _Known) -> None:
        self.deleted = True
        if known.alive:
            self._db.execute(f"DELETE FROM {table.name} WHERE {_where(table)}", json.loads(row.key))
            self.tables.add(table.name)
        self._db.execute("DELETE FROM _sync_rows WHERE tbl = ? AND pk = ?", (row.table, row.key))
        self._note(row, ROW, (row.stamp, row.site), gone=True)

    def _add(self, table: Table, row: Row) -> None:
        values = dict(zip(table.key, json.loads(row.key), strict=True))
        for part in row.parts.values():
            values |= part.values
        columns = ", ".join(values)

        def write(wanted: Mapping[str, Any]) -> None:
            marks = ", ".join("?" * len(wanted))
            self._db.execute(
                f"INSERT INTO {table.name} ({columns}) VALUES ({marks})", tuple(wanted.values())
            )

        renamed = self._write(table, row, values, write)
        self._db.execute("DELETE FROM _sync_rows WHERE tbl = ? AND pk = ?", (row.table, row.key))
        self._note(row, ROW, (row.stamp, row.site))
        for name, part in row.parts.items():
            if (part.stamp, part.site) != (row.stamp, row.site):
                self._note(row, name, (part.stamp, part.site))
        self._note_own(row, renamed)
        self.tables.add(table.name)

    def _change(self, table: Table, row: Row, known: _Known) -> None:
        here = self._store._values(table, row.key)
        assert known.row is not None
        if here is None:
            raise SyncError(f"a row of {table.name} is noted and isn't there")
        added = max(known.row[0], (row.stamp, row.site)) if row.whole else known.row[0]
        final = {name: known.of(name) for name in self._store._parts(table)}
        taken: dict[str, Any] = {}
        as_it_was: dict[str, Any] = {}
        for name, part in row.parts.items():
            theirs, ours = (part.stamp, part.site), known.of(name)
            differs = any(here[column] != value for column, value in part.values.items())
            if theirs > ours:
                final[name] = theirs
                taken |= part.values
                if differs and self._unread(ours, known.seq_of(name)):
                    as_it_was |= {column: here[column] for column in part.values}
                    self._lose(table, row.key, {c: here[c] for c in part.values}, ours)
            elif theirs < ours and differs and self._unheard(theirs):
                as_it_was |= part.values
                self._lose(table, row.key, part.values, theirs)
        changed = {column: value for column, value in taken.items() if here[column] != value}
        renamed: Sequence[str] = ()
        if changed:

            def write(wanted: Mapping[str, Any]) -> None:
                sets = {c: v for c, v in wanted.items() if here[c] != v}
                if not sets:
                    # It already had the name it is given to tell it apart.
                    return
                self._db.execute(
                    f"UPDATE {table.name} SET {', '.join(f'{c} = ?' for c in sets)}"
                    f" WHERE {_where(table)}",
                    (*sets.values(), *json.loads(row.key)),
                )

            renamed = self._write(table, row, here | changed, write)
            self.tables.add(table.name)
        if added != known.row[0]:
            self._note(row, ROW, added)
        for name, version in final.items():
            if version == added:
                self._db.execute(
                    "DELETE FROM _sync_rows WHERE tbl = ? AND pk = ? AND part = ?",
                    (row.table, row.key, name),
                )
            elif version != known.parts.get(name):
                self._note(row, name, version)
        self._note_own(row, renamed)
        if table.set_aside is not None and any(column in as_it_was for column in table.keep):
            with self._own_change():
                table.set_aside(self._db, here | as_it_was)

    def _unread(self, version: Version, seq: int) -> bool:
        """Whether something written here is replaced by one who hasn't read it."""
        stamp, site = version
        return site == self._site and stamp != BEFORE_ALL and seq > self._has

    def _unheard(self, version: Version) -> bool:
        """Whether something older than what is here is only now heard of."""
        stamp, site = version
        return site != self._site and stamp != BEFORE_ALL and stamp > self._seen.get(site, 0)

    def _lose(self, table: Table, key: str, values: Mapping[str, Value], version: Version) -> None:
        # A table that sets things aside itself has nothing to hand back.
        for column in table.keep if table.set_aside is None else ():
            if column in values:
                self.lost.append(
                    Lost(self._store.name, table.name, key, column, values[column], *version)
                )

    def _write(
        self,
        table: Table,
        row: Row,
        values: Mapping[str, Any],
        write: Callable[[Mapping[str, Any]], None],
    ) -> Sequence[str]:
        """Writes a row. When its name is taken, the one of the two that was added later gets
        another, on every device alike. Which of its columns got another value, if it was it."""
        try:
            write(values)
        except sqlite3.IntegrityError:
            if table.another is None:
                raise
        else:
            return ()
        this = (row.stamp, row.site, row.key)
        while (other := self._namesake(table, row.key, values)) is not None:
            theirs = self._store._known(table.name, other[0]).row
            if theirs is None or (*theirs[0], other[0]) < this:
                break
            with self._own_change():
                self._rename(table, other[0], other[1])
        for number in range(1, MOST_OF_ONE_NAME):
            wanted = table.another(values, number) if number > 1 else {}
            try:
                write({**values, **wanted})
            except sqlite3.IntegrityError:
                continue
            return tuple(wanted)
        raise SyncError(f"too many of one name in {table.name}")

    def _namesake(
        self, table: Table, key: str, values: Mapping[str, Any]
    ) -> tuple[str, dict[str, Any]] | None:
        for found in self._db.execute(
            f"SELECT *, {_key_of(table, '')} _key FROM {table.name} WHERE {table.same}",
            dict(values),
        ).fetchall():
            other = dict(found)
            if (other_key := other.pop("_key")) != key:
                return other_key, other
        return None

    def _rename(self, table: Table, key: str, values: Mapping[str, Any]) -> None:
        assert table.another is not None
        for number in range(2, MOST_OF_ONE_NAME):
            wanted = table.another(values, number)
            try:
                self._db.execute(
                    f"UPDATE {table.name} SET {', '.join(f'{c} = ?' for c in wanted)}"
                    f" WHERE {_where(table)}",
                    (*wanted.values(), *json.loads(key)),
                )
            except sqlite3.IntegrityError:
                continue
            return
        raise SyncError(f"too many of one name in {table.name}")

    @contextmanager
    def _own_change(self) -> Iterator[None]:
        """What follows is this device's doing, and noted by the triggers like any change."""
        if self._latest:
            self._db.execute(
                "UPDATE _sync_clock SET stamp = max(stamp, ?)", (max(self._latest.values()),)
            )
        self._db.execute("UPDATE _sync_clock SET applying = 0")
        yield
        self._db.execute("UPDATE _sync_clock SET applying = 1")

    def _note_own(self, row: Row, columns: Sequence[str]) -> None:
        """Notes columns that got a value of this device's own."""
        if not columns:
            return
        with self._own_change():
            self._db.execute(_TICK)
            stamp = self._db.execute("SELECT stamp FROM _sync_clock").fetchone()["stamp"]
        for column in columns:
            self._note(row, column, (stamp, self._site))

    def _note(self, row: Row, part: str, version: Version, *, gone: bool = False) -> None:
        self._db.execute("UPDATE _sync_clock SET seq = seq + 1")
        self._db.execute(
            "INSERT OR REPLACE INTO _sync_rows SELECT ?, ?, ?, ?, ?, seq, ? FROM _sync_clock",
            (row.table, row.key, part, *version, gone),
        )


@contextmanager
def by_age(conn: sqlite3.Connection) -> Iterator[None]:
    """For the part of a transaction that drops what has grown old. Each device does that for
    itself, by its own settings and clock: to the others it isn't a deletion."""
    shared = conn.execute("SELECT 1 FROM sqlite_master WHERE name = '_sync_clock'").fetchone()
    if shared:
        conn.execute("UPDATE _sync_clock SET applying = 2")
    yield
    if shared:
        conn.execute("UPDATE _sync_clock SET applying = 0")


def drop_triggers(conn: sqlite3.Connection) -> None:
    """Stops noting changes, until the database is attached again."""
    for (name,) in conn.execute(
        "SELECT name FROM sqlite_master WHERE type = 'trigger' AND name GLOB '_sync_*'"
    ).fetchall():
        conn.execute(f"DROP TRIGGER {name}")


def _triggers(table: Table, parts: Mapping[str, tuple[str, ...]]) -> dict[str, str]:
    """What notes each change to `table`. "OR REPLACE" is not used in them: the statement that
    sets a trigger off decides over the conflicts in it."""

    def note(key: str, part: str, *, gone: int = 0, when: str = "") -> str:
        one_part = f" AND part = '{part}'" if part else ""
        return (
            f"DELETE FROM _sync_rows WHERE tbl = '{table.name}' AND pk = {key}{one_part}"
            f"{f' AND ({when})' if when else ''};"
            f" INSERT INTO _sync_rows SELECT '{table.name}', {key}, '{part}', stamp, site, seq,"
            f" {gone} FROM _sync_clock{f' WHERE {when}' if when else ''};"
        )

    new, old = _key_of(table, "NEW."), _key_of(table, "OLD.")
    differs = {
        part: " OR ".join(f"NEW.{column} IS NOT OLD.{column}" for column in columns)
        for part, columns in parts.items()
    }
    applying = "(SELECT applying FROM _sync_clock)"
    here = f"{applying} = 0"
    steps = {
        "insert": (here, note(new, ROW)),
        "update": (
            f"{here} AND ({' OR '.join(differs.values())})",
            " ".join(note(new, part, when=when) for part, when in differs.items()),
        ),
        "delete": (here, note(old, ROW, gone=1)),
    }
    noted = {
        f"{PREFIX}{table.name}_{event}": (
            f"CREATE TRIGGER {PREFIX}{table.name}_{event} AFTER {event.upper()} ON {table.name}"
            f" WHEN {when} BEGIN {_TICK}; {body} END"
        )
        for event, (when, body) in steps.items()
    }
    # As if it had never been here: the others go by their own age for it.
    aged = (
        f"CREATE TRIGGER {PREFIX}{table.name}_age AFTER DELETE ON {table.name}"
        f" WHEN {applying} = 2 BEGIN"
        f" DELETE FROM _sync_rows WHERE tbl = '{table.name}' AND pk = {old}; END"
    )
    return noted | {f"{PREFIX}{table.name}_age": aged}


def _columns_of(conn: sqlite3.Connection, table: str) -> list[str]:
    return [column[1] for column in conn.execute(f"PRAGMA table_info({table})")]


def _key_of(table: Table, prefix: str) -> str:
    return f"json_array({', '.join(prefix + column for column in table.key)})"


def _where(table: Table) -> str:
    return " AND ".join(f"{column} = ?" for column in table.key)


def size_of(page: Page) -> int:
    """About how many bytes it takes on the way."""
    return sum(_size(row) for row in page.rows)


def _size(row: Row) -> int:
    values = [value for part in row.parts.values() for value in part.values.values()]
    texts = [value for value in values if isinstance(value, str)]
    return (
        100
        + 60 * len(row.parts)
        + 8 * len(values)
        + sum(len(json.dumps(text, ensure_ascii=False).encode()) for text in texts)
    )
