"""One database kept the same on several devices (storage/sync.py), without any network."""

import random
import sqlite3
import time
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

import pytest

from groot.errors import SyncError
from groot.storage.sync import Applied, Lost, SyncedDatabase, Table, by_age, size_of

SCHEMA = """
CREATE TABLE notes (id TEXT PRIMARY KEY, text TEXT NOT NULL, due TEXT, nudges INTEGER);
CREATE TABLE log (id INTEGER PRIMARY KEY, words TEXT NOT NULL, learned INTEGER NOT NULL DEFAULT 0);
CREATE TABLE spaces (rowid INTEGER PRIMARY KEY, id TEXT NOT NULL UNIQUE, title TEXT NOT NULL);
CREATE UNIQUE INDEX titles ON spaces (title);
CREATE TABLE pages (
    space TEXT NOT NULL REFERENCES spaces (id), number INTEGER NOT NULL, text TEXT NOT NULL,
    PRIMARY KEY (space, number)
);
CREATE TABLE marks (id TEXT PRIMARY KEY, page TEXT REFERENCES spaces (id));
"""


def another_title(row: Mapping[str, Any], number: int) -> dict[str, Any]:
    return {"title": f"{row['title']} ({number})"}


TABLES = (
    Table("notes", ("id",), ("id", "text", "due", "nudges"), cells=True, keep=("text",)),
    Table("log", ("id",), ("id", "words", "learned")),
    Table(
        "spaces",
        ("id",),
        ("id", "title"),
        cells=True,
        same="title = :title",
        another=another_title,
    ),
    Table("pages", ("space", "number"), ("space", "number", "text")),
    Table("marks", ("id",), ("id", "page")),
)


class Copy:
    """One device's database: its own connection, as a store has, and what keeps it the same."""

    def __init__(self, folder: Path, name: str) -> None:
        self.name = name
        self.path = folder / f"{name}.db"
        self.db = sqlite3.connect(self.path)
        self.db.executescript(SCHEMA)
        self.synced = SyncedDatabase("test", self.path, TABLES)

    def join(self, *, newcomer: bool = False) -> "Copy":
        self.synced.attach(self.name, newcomer=newcomer)
        return self

    def do(self, sql: str, *values: Any) -> None:
        # Two edits on two devices are never within the same thousandth of a second here.
        time.sleep(0.002)
        with self.db:
            self.db.execute(sql, values)

    def rows(self, sql: str) -> list[tuple[Any, ...]]:
        return self.db.execute(sql).fetchall()

    def pull(self, other: "Copy", *, limit: int = 1_000_000) -> Applied:
        """Gets all the other has, as the devices do it."""
        total = Applied()
        while True:
            page = other.synced.changes(*self.synced.cursor(other.name), limit=limit)
            has = other.synced.cursor(self.name)
            total += self.synced.apply(other.name, page, peer_has=has)
            if not page.more:
                return total


@pytest.fixture
def a(tmp_path: Path) -> Copy:
    return Copy(tmp_path, "a")


@pytest.fixture
def b(tmp_path: Path) -> Copy:
    return Copy(tmp_path, "b")


@pytest.fixture
def c(tmp_path: Path) -> Copy:
    return Copy(tmp_path, "c")


def together(*copies: Copy) -> None:
    for _ in range(2):
        for one in copies:
            for other in copies:
                if one is not other:
                    one.pull(other)


NOTES = "SELECT id, text, due, nudges FROM notes ORDER BY id"


def test_what_is_added_changed_and_deleted_reaches_the_other(a: Copy, b: Copy) -> None:
    # Arrange
    a.join()
    b.join()
    a.do("INSERT INTO notes VALUES ('1', 'milk', NULL, 0)")
    a.do("INSERT INTO notes VALUES ('2', 'bread', NULL, 0)")
    b.pull(a)

    # Act
    a.do("UPDATE notes SET due = 'today' WHERE id = '1'")
    a.do("DELETE FROM notes WHERE id = '2'")
    b.pull(a)

    # Assert
    assert b.rows(NOTES) == [("1", "milk", "today", 0)]


def test_what_was_there_before_joining_is_shared_too(a: Copy, b: Copy) -> None:
    # Arrange
    a.do("INSERT INTO notes VALUES ('1', 'milk', NULL, 0)")
    b.do("INSERT INTO notes VALUES ('2', 'bread', NULL, 0)")

    # Act
    a.join()
    b.join(newcomer=True)
    together(a, b)

    # Assert
    assert a.rows(NOTES) == b.rows(NOTES)
    assert [row[1] for row in a.rows(NOTES)] == ["milk", "bread"]


def test_a_newcomer_gives_way_where_both_have_the_same_thing(a: Copy, b: Copy) -> None:
    # Arrange
    a.do("INSERT INTO notes VALUES ('1', 'from the devices', NULL, 0)")
    b.do("INSERT INTO notes VALUES ('1', 'from the newcomer', NULL, 0)")

    # Act
    a.join()
    b.join(newcomer=True)
    together(a, b)

    # Assert
    assert a.rows(NOTES) == b.rows(NOTES) == [("1", "from the devices", None, 0)]


def test_changes_to_two_things_of_one_note_are_both_kept(a: Copy, b: Copy) -> None:
    # Arrange
    a.join()
    b.join()
    a.do("INSERT INTO notes VALUES ('1', 'milk', NULL, 0)")
    b.pull(a)

    # Act
    a.do("UPDATE notes SET text = 'oat milk' WHERE id = '1'")
    b.do("UPDATE notes SET due = 'today' WHERE id = '1'")
    together(a, b)

    # Assert
    assert a.rows(NOTES) == b.rows(NOTES) == [("1", "oat milk", "today", 0)]


@pytest.mark.parametrize("first", ["a", "b"])
def test_the_later_of_two_changes_wins_whoever_asks_first(a: Copy, b: Copy, first: str) -> None:
    # Arrange
    a.join()
    b.join()
    a.do("INSERT INTO notes VALUES ('1', 'milk', NULL, 0)")
    b.pull(a)
    a.do("UPDATE notes SET text = '2 milks' WHERE id = '1'")
    b.do("UPDATE notes SET text = 'oat milk' WHERE id = '1'")

    # Act
    one, other = (a, b) if first == "a" else (b, a)
    found = one.pull(other) + other.pull(one) + one.pull(other)

    # Assert
    assert a.rows(NOTES) == b.rows(NOTES) == [("1", "oat milk", None, 0)]
    assert [(lost.table, lost.value) for lost in found.lost] == [("notes", "2 milks")]


def test_an_edit_that_saw_the_one_before_replaces_it_without_a_word(a: Copy, b: Copy) -> None:
    # Arrange
    a.join()
    b.join()
    a.do("INSERT INTO notes VALUES ('1', 'milk', NULL, 0)")
    b.pull(a)

    # Act
    b.do("UPDATE notes SET text = 'oat milk' WHERE id = '1'")
    found = a.pull(b)
    a.do("UPDATE notes SET text = 'soy milk' WHERE id = '1'")
    found += b.pull(a) + a.pull(b)

    # Assert
    assert b.rows(NOTES) == [("1", "soy milk", None, 0)]
    assert not found.lost


def test_a_deletion_wins_over_a_later_edit(a: Copy, b: Copy) -> None:
    # Arrange
    a.join()
    b.join()
    a.do("INSERT INTO notes VALUES ('1', 'milk', NULL, 0)")
    b.pull(a)

    # Act
    a.do("DELETE FROM notes WHERE id = '1'")
    b.do("UPDATE notes SET text = 'oat milk' WHERE id = '1'")
    together(a, b)

    # Assert
    assert a.rows(NOTES) == b.rows(NOTES) == []


def test_what_is_added_again_after_a_deletion_stays(a: Copy, b: Copy) -> None:
    # Arrange
    a.join()
    b.join()
    a.do("INSERT INTO notes VALUES ('1', 'milk', NULL, 0)")
    b.pull(a)
    b.do("DELETE FROM notes WHERE id = '1'")
    a.pull(b)

    # Act
    a.do("INSERT INTO notes VALUES ('1', 'milk again', NULL, 0)")
    together(a, b)

    # Assert
    assert a.rows(NOTES) == b.rows(NOTES) == [("1", "milk again", None, 0)]


def test_a_change_reaches_a_device_through_another(a: Copy, b: Copy, c: Copy) -> None:
    # Arrange
    for copy in (a, b, c):
        copy.join()
    a.do("INSERT INTO notes VALUES ('1', 'milk', NULL, 0)")

    # Act
    b.pull(a)
    c.pull(b)

    # Assert
    assert c.rows(NOTES) == [("1", "milk", None, 0)]


def test_three_devices_cut_off_from_each_other_end_up_the_same(a: Copy, b: Copy, c: Copy) -> None:
    # Arrange
    copies = (a, b, c)
    for copy in copies:
        copy.join()
    a.do("INSERT INTO notes VALUES ('1', 'milk', NULL, 0)")
    together(*copies)

    # Act
    for number, copy in enumerate(copies):
        copy.do("UPDATE notes SET text = ? WHERE id = '1'", copy.name)
        copy.do("INSERT INTO notes VALUES (?, ?, NULL, 0)", f"new-{copy.name}", copy.name)
        copy.do("UPDATE notes SET nudges = ? WHERE id = '1'", number)
    b.do("DELETE FROM notes WHERE id = 'new-b'")
    together(*copies)

    # Assert
    assert a.rows(NOTES) == b.rows(NOTES) == c.rows(NOTES)
    assert a.rows(NOTES) == [("1", "c", None, 2), ("new-a", "a", None, 0), ("new-c", "c", None, 0)]


def test_nothing_goes_round_once_all_have_it(a: Copy, b: Copy, c: Copy) -> None:
    # Arrange
    copies = (a, b, c)
    for copy in copies:
        copy.join()
    a.do("INSERT INTO notes VALUES ('1', 'milk', NULL, 0)")
    together(*copies)

    # Act
    before = [copy.synced.upto() for copy in copies]
    together(*copies)

    # Assert
    assert [copy.synced.upto() for copy in copies] == before


def test_a_big_copy_comes_in_pages_and_goes_on_where_it_stopped(a: Copy, b: Copy) -> None:
    # Arrange
    a.join()
    b.join()
    for number in range(30):
        a.do("INSERT INTO notes VALUES (?, ?, NULL, 0)", f"{number:02}", "x" * 1000)
    first = a.synced.changes(*b.synced.cursor("a"), limit=5000)

    # Act
    b.synced.apply("a", first, peer_has=a.synced.cursor("b"))
    some = len(b.rows(NOTES))
    b.pull(a, limit=5000)

    # Assert
    assert first.more
    assert 0 < some < 10
    assert a.rows(NOTES) == b.rows(NOTES)


def test_what_changed_at_once_is_never_split_between_pages(a: Copy, b: Copy) -> None:
    # Arrange
    a.join()
    b.join()
    a.do("INSERT INTO notes VALUES ('1', 'milk', NULL, 0)")
    b.pull(a)
    a.do("UPDATE notes SET text = 'oat milk', due = 'today', nudges = 1")

    # Act
    b.pull(a, limit=1)

    # Assert
    assert b.rows(NOTES) == [("1", "oat milk", "today", 1)]


def test_a_change_brought_twice_counts_once(a: Copy, b: Copy) -> None:
    # Arrange
    a.join()
    b.join()
    a.do("INSERT INTO notes VALUES ('1', 'milk', NULL, 0)")
    page = a.synced.changes("", 0)
    b.synced.apply("a", page, peer_has=("", 0))
    b.do("UPDATE notes SET text = 'oat milk' WHERE id = '1'")

    # Act
    found = b.synced.apply("a", page, peer_has=("", 0))

    # Assert
    assert b.rows(NOTES) == [("1", "oat milk", None, 0)]
    assert not found.tables
    assert not found.lost


def test_a_row_of_a_log_travels_whole(a: Copy, b: Copy) -> None:
    # Arrange
    a.join()
    b.join()
    a.do("INSERT INTO log (id, words) VALUES (9007199254740993, 'hello')")
    b.pull(a)

    # Act
    b.do("UPDATE log SET learned = 1")
    a.pull(b)

    # Assert
    assert a.rows("SELECT * FROM log") == [(9007199254740993, "hello", 1)]


def test_a_deleted_row_of_a_log_isnt_brought_back_by_a_change(a: Copy, b: Copy) -> None:
    # Arrange
    a.join()
    b.join()
    a.do("INSERT INTO log (id, words) VALUES (1, 'hello')")
    b.pull(a)

    # Act
    a.do("DELETE FROM log")
    b.do("UPDATE log SET learned = 1")
    together(a, b)

    # Assert
    assert a.rows("SELECT * FROM log") == b.rows("SELECT * FROM log") == []


def test_two_of_the_same_name_are_told_apart_the_same_way_everywhere(a: Copy, b: Copy) -> None:
    # Arrange
    a.join()
    b.join()
    a.do("INSERT INTO spaces (id, title) VALUES ('first', 'House')")
    b.do("INSERT INTO spaces (id, title) VALUES ('second', 'House')")

    # Act
    together(a, b)

    # Assert
    spaces = "SELECT id, title FROM spaces ORDER BY id"
    assert a.rows(spaces) == b.rows(spaces) == [("first", "House"), ("second", "House (2)")]


def test_what_belonged_to_something_deleted_goes_with_it(a: Copy, b: Copy) -> None:
    # Arrange
    a.join()
    b.join()
    a.do("INSERT INTO spaces (id, title) VALUES ('s', 'House')")
    b.pull(a)

    # Act
    a.do("DELETE FROM spaces")
    b.do("INSERT INTO pages VALUES ('s', 1, 'roof')")
    b.do("INSERT INTO marks VALUES ('m', 's')")
    together(a, b)

    # Assert
    for copy in (a, b):
        assert copy.rows("SELECT * FROM pages") == []
        assert copy.rows("SELECT * FROM marks") == [("m", None)]


def test_a_database_that_lacks_what_is_shared_has_another_shape(a: Copy, b: Copy) -> None:
    # Arrange
    a.join()
    b.db.execute("ALTER TABLE notes DROP COLUMN due")
    b.join()

    # Act & Assert
    assert a.synced.shape() != b.synced.shape()


def test_a_column_only_one_device_has_stays_there(a: Copy, b: Copy) -> None:
    # Arrange
    b.db.execute("ALTER TABLE notes ADD COLUMN colour TEXT")
    b.do("INSERT INTO notes VALUES ('1', 'milk', NULL, 0, 'white')")
    a.join()
    b.join()

    # Act
    a.synced.apply("b", b.synced.changes("", 0), peer_has=("", 0))
    a.do("UPDATE notes SET text = 'oat milk'")
    b.synced.apply("a", a.synced.changes("", 0), peer_has=("", 0))

    # Assert
    assert a.synced.shape() == b.synced.shape()
    assert a.rows(NOTES) == [("1", "oat milk", None, 0)]
    assert b.rows("SELECT * FROM notes") == [("1", "oat milk", None, 0, "white")]


def test_unreadable_changes_are_refused_and_change_nothing(a: Copy, b: Copy) -> None:
    # Arrange
    a.join()
    b.join()
    a.do("INSERT INTO notes VALUES ('1', 'milk', NULL, 0)")
    page = a.synced.changes("", 0)
    broken = page.model_copy(
        update={"rows": [*page.rows, page.rows[0].model_copy(update={"table": "sqlite_master"})]}
    )

    # Act & Assert
    with pytest.raises(SyncError):
        b.synced.apply("a", broken, peer_has=("", 0))
    assert b.rows(NOTES) == []


def test_alone_again_the_database_is_as_it_was(a: Copy) -> None:
    # Arrange
    before = a.rows("SELECT name FROM sqlite_master ORDER BY name")
    a.join()
    a.do("INSERT INTO notes VALUES ('1', 'milk', NULL, 0)")

    # Act
    a.synced.detach()

    # Assert
    assert a.rows("SELECT name FROM sqlite_master ORDER BY name") == before
    assert a.rows(NOTES) == [("1", "milk", None, 0)]


def test_a_copy_made_anew_is_read_from_the_start(a: Copy, b: Copy) -> None:
    # Arrange
    a.join()
    b.join()
    a.do("INSERT INTO notes VALUES ('1', 'milk', NULL, 0)")
    b.pull(a)
    a.synced.detach()
    a.do("INSERT INTO notes VALUES ('0', 'bread', NULL, 0)")
    a.do("UPDATE notes SET text = 'oat milk' WHERE id = '1'")

    # Act
    a.join()
    b.pull(a)

    # Assert
    assert [row[:2] for row in b.rows(NOTES)] == [("0", "bread"), ("1", "oat milk")]


def test_a_device_whose_clock_is_behind_still_has_the_last_word(a: Copy, b: Copy) -> None:
    # Arrange
    a.join()
    b.join()
    a.do("UPDATE _sync_clock SET stamp = stamp + 100000000000")
    a.do("INSERT INTO notes VALUES ('1', 'milk', NULL, 0)")
    b.pull(a)

    # Act
    b.do("UPDATE notes SET text = 'oat milk' WHERE id = '1'")
    together(a, b)

    # Assert
    assert a.rows(NOTES) == b.rows(NOTES) == [("1", "oat milk", None, 0)]


def test_a_new_name_that_is_taken_leaves_the_one_it_had_to_tell_it_apart(a: Copy, b: Copy) -> None:
    # Arrange
    a.join()
    b.join()
    a.do("INSERT INTO spaces (id, title) VALUES ('first', 'House')")
    b.do("INSERT INTO spaces (id, title) VALUES ('second', 'House')")
    together(a, b)
    a.do("UPDATE spaces SET title = 'Home' WHERE id = 'first'")
    b.pull(a)
    b.do("UPDATE spaces SET title = 'House' WHERE id = 'second'")
    a.do("UPDATE spaces SET title = 'House' WHERE id = 'first'")

    # Act
    together(a, b)

    # Assert
    spaces = "SELECT id, title FROM spaces ORDER BY id"
    assert a.rows(spaces) == b.rows(spaces) == [("first", "House"), ("second", "House (2)")]


def test_a_change_made_while_nothing_watched_is_noticed_on_joining_again(a: Copy, b: Copy) -> None:
    # Arrange
    a.join()
    b.join()
    a.do("INSERT INTO notes VALUES ('1', 'milk', NULL, 0)")
    a.do("INSERT INTO notes VALUES ('2', 'bread', NULL, 0)")
    b.pull(a)
    for name in ("insert", "update", "delete"):
        a.do(f"DROP TRIGGER _sync_notes_{name}")
    a.do("DELETE FROM notes WHERE id = '1'")
    a.do("INSERT INTO notes VALUES ('3', 'jam', NULL, 0)")

    # Act
    a.join()
    b.pull(a)

    # Assert
    assert [row[0] for row in b.rows(NOTES)] == ["2", "3"]


def test_emptied_for_joining_it_says_nothing_of_it(a: Copy, b: Copy) -> None:
    # Arrange
    a.do("INSERT INTO notes VALUES ('1', 'milk', NULL, 0)")
    a.join()
    b.do("INSERT INTO notes VALUES ('1', 'old', NULL, 0)")

    # Act
    b.synced.empty()
    b.join(newcomer=True)
    together(a, b)

    # Assert
    assert a.rows(NOTES) == b.rows(NOTES) == [("1", "milk", None, 0)]


def test_what_one_device_drops_for_its_age_stays_on_the_others(a: Copy, b: Copy) -> None:
    # Arrange
    a.join()
    b.join()
    a.do("INSERT INTO log (id, words) VALUES (1, 'hello')")
    b.pull(a)

    # Act
    with b.db, by_age(b.db):
        b.db.execute("DELETE FROM log")
    b.do("INSERT INTO log (id, words) VALUES (2, 'later')")
    together(a, b)

    # Assert: nothing is noted of it either, and a device that starts again doesn't take
    # it for deleted.
    b.join()
    together(a, b)
    assert a.rows("SELECT id FROM log") == [(1,), (2,)]
    assert b.rows("SELECT id FROM log") == [(2,)]
    assert b.synced.deleted(0) == []


def test_what_belongs_to_something_deleted_goes_whenever_that_is_heard_of(a: Copy, b: Copy) -> None:
    # Arrange: the page comes first, and the space it was in was never here.
    a.join()
    b.join()
    a.do("INSERT INTO spaces (id, title) VALUES ('1', 'House')")
    a.do("INSERT INTO pages VALUES ('1', 1, 'Roof')")
    first = a.synced.changes("", 0)
    a.do("PRAGMA foreign_keys = OFF")
    a.do("DELETE FROM spaces")
    second = a.synced.changes(first.epoch, first.upto)
    child = first.model_copy(update={"rows": first.rows[1:]})

    # Act
    b.synced.apply("a", child, peer_has=("", 0))
    there = b.rows("SELECT space FROM pages")
    b.synced.apply("a", second, peer_has=("", 0))

    # Assert
    assert there == [("1",)]
    assert b.rows("SELECT space FROM pages") == []


def test_something_replaced_is_handed_back_though_it_comes_on_a_later_page(
    a: Copy, b: Copy, c: Copy
) -> None:
    # Arrange: the first thing b hears of c's is later than the text that lost.
    for copy in (a, b, c):
        copy.join()
    c.do("INSERT INTO notes VALUES ('1', 'milk', NULL, 0)")
    together(a, b, c)
    c.do("UPDATE notes SET text = '2 milks' WHERE id = '1'")
    old = c.synced.changes(*a.synced.cursor("c"))
    c.do("INSERT INTO notes VALUES ('2', 'bread', NULL, 0)")
    both = c.synced.changes(*a.synced.cursor("c"))
    newer = both.model_copy(update={"rows": [r for r in both.rows if r not in old.rows]})
    b.do("UPDATE notes SET text = 'no milk' WHERE id = '1'")
    a.synced.apply("c", newer, peer_has=c.synced.cursor("a"))
    a.synced.apply("c", old, peer_has=c.synced.cursor("a"))

    # Act
    found = b.pull(a, limit=1)

    # Assert
    assert [lost.value for lost in found.lost] == ["2 milks"]


def test_what_was_replaced_is_put_aside_before_it_is_gone(a: Copy, b: Copy) -> None:
    # Arrange
    a.join()
    b.join()
    a.do("INSERT INTO notes VALUES ('1', 'milk', NULL, 0)")
    b.pull(a)
    a.do("UPDATE notes SET text = '2 milks' WHERE id = '1'")
    b.do("UPDATE notes SET text = 'no milk' WHERE id = '1'")
    page, has = b.synced.changes(*a.synced.cursor("b")), b.synced.cursor("a")

    def full(lost: Sequence[Lost]) -> None:
        raise OSError("no space")

    # Act
    with pytest.raises(OSError, match="no space"):
        a.synced.apply("b", page, peer_has=has, keep=full)
    there = a.rows(NOTES)
    kept: list[Lost] = []
    a.synced.apply("b", page, peer_has=has, keep=kept.extend)

    # Assert
    assert there == [("1", "2 milks", None, 0)]
    assert [lost.value for lost in kept] == ["2 milks"]


def test_a_page_is_as_long_as_it_is_on_the_way(a: Copy) -> None:
    # Arrange: three bytes each, and escaped twice.
    a.join()
    for number in range(4):
        a.do("INSERT INTO notes VALUES (?, ?, NULL, 0)", str(number), "\N{DEVANAGARI OM}" * 100)
    for number in range(4, 8):
        a.do("INSERT INTO notes VALUES (?, ?, NULL, 0)", str(number), "\\\n" * 100)

    # Act
    pages = [a.synced.changes("", 0, limit=1000)]
    while pages[-1].more:
        pages.append(a.synced.changes(pages[-1].epoch, pages[-1].upto, limit=1000))

    # Assert
    sizes = [len(page.model_dump_json().encode()) for page in pages]
    assert sum(len(page.rows) for page in pages) == 8
    assert all(size <= 2 * size_of(page) for size, page in zip(sizes, pages, strict=True))
    assert max(len(page.rows) for page in pages) == 2


EVERYTHING = {
    "notes": "SELECT * FROM notes ORDER BY id",
    "log": "SELECT * FROM log ORDER BY id",
    "spaces": "SELECT id, title FROM spaces ORDER BY id",
    "pages": "SELECT * FROM pages ORDER BY space, number",
    "marks": "SELECT * FROM marks ORDER BY id",
}


def something(copy: Copy, chance: random.Random) -> None:
    """One change a user could make, on what there is or something new."""
    few, word = str(chance.randrange(6)), chance.choice(["House", "Work", "Trip"])
    space = chance.choice([row[0] for row in copy.rows("SELECT id FROM spaces")] or [None])
    changes: list[tuple[str, tuple[Any, ...]]] = [
        ("INSERT OR IGNORE INTO notes VALUES (?, ?, NULL, 0)", (few, word)),
        ("INSERT OR REPLACE INTO notes VALUES (?, ?, NULL, 0)", (few, word)),
        ("UPDATE notes SET text = ? WHERE id = ?", (word, few)),
        ("UPDATE notes SET due = ?, nudges = nudges + 1 WHERE id = ?", (word, few)),
        ("DELETE FROM notes WHERE id = ?", (few,)),
        ("INSERT OR IGNORE INTO log (id, words) VALUES (?, ?)", (chance.randrange(2**60), word)),
        ("UPDATE log SET learned = 1", ()),
        ("DELETE FROM log WHERE id < ?", (chance.randrange(2**59),)),
        ("INSERT OR IGNORE INTO spaces (id, title) VALUES (?, ?)", (few, word)),
        ("UPDATE OR IGNORE spaces SET title = ? WHERE id = ?", (word, few)),
        ("DELETE FROM spaces WHERE id = ?", (few,)),
    ]
    if space is not None:
        changes += [
            ("INSERT OR REPLACE INTO pages VALUES (?, 1, ?)", (space, word)),
            ("INSERT OR REPLACE INTO marks VALUES (?, ?)", (few, space)),
        ]
    sql, values = chance.choice(changes)
    with copy.db:
        if sql.startswith("DELETE FROM spaces"):
            copy.db.execute("DELETE FROM pages WHERE space = ?", values)
            copy.db.execute("UPDATE marks SET page = NULL WHERE page = ?", values)
        copy.db.execute(sql, values)


@pytest.mark.parametrize("seed", range(40))
def test_whatever_happens_all_end_up_the_same(a: Copy, b: Copy, c: Copy, seed: int) -> None:
    # Arrange
    chance = random.Random(seed)
    copies = (a, b, c)
    for _ in range(4):
        something(b, chance)
    for copy in copies:
        copy.join(newcomer=copy is b)

    # Act
    for _ in range(60):
        something(chance.choice(copies), chance)
        if chance.random() < 0.3:
            one, other = chance.sample(copies, 2)
            page = other.synced.changes(
                *one.synced.cursor(other.name), limit=chance.choice([1, 400])
            )
            one.synced.apply(other.name, page, peer_has=other.synced.cursor(one.name))
    for _ in range(4):
        together(*copies)

    # Assert
    for table, sql in EVERYTHING.items():
        assert a.rows(sql) == b.rows(sql) == c.rows(sql), table
    before = [copy.synced.upto() for copy in copies]
    together(*copies)
    assert [copy.synced.upto() for copy in copies] == before


def test_deleted_words_leave_the_disk_once_nobody_reads_them(a: Copy, b: Copy) -> None:
    # Arrange: something reads the other copy just as the deletion comes.
    a.join(), b.join()
    b.db.execute("PRAGMA journal_mode = WAL")
    a.do("INSERT INTO notes (id, text) VALUES ('n', 'zanzibar')")
    together(a, b)
    reader = sqlite3.connect(b.path, isolation_level=None)
    reader.execute("BEGIN")
    reader.execute("SELECT * FROM notes").fetchall()
    a.do("DELETE FROM notes")
    b.pull(a)

    # Act
    while_read = b.synced.empty_log(), on_disk(b, b"zanzibar")
    reader.close()
    afterwards = b.synced.empty_log(), on_disk(b, b"zanzibar")

    # Assert
    assert while_read == (False, True)
    assert afterwards == (True, False)


def on_disk(copy: Copy, word: bytes) -> bool:
    files = copy.path.parent.glob(f"{copy.path.name}*")
    return any(word in file.read_bytes() for file in files)
