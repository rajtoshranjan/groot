"""Three devices that change everything at random, meet now and then, and end up the same."""

import json
import random
from collections.abc import Callable
from dataclasses import replace
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from groot.errors import ToolError
from groot.servers.tasks.store import NoteKind, Status
from groot.servers.toolbox.store import Timer
from groot.servers.whiteboard.store import Face
from tests.test_synced import NOW, Home, add_file, how_to, plan

WORDS = ("House", "house", "Trip", "Roof", "Garden", "Wedding")
KINDS = {"section": "space", "document": "space", "item": "document"}


def ids(home: Home, kind: str) -> list[str]:
    found = home.notebook.db.execute("SELECT id FROM entries WHERE kind = ? ORDER BY id", (kind,))
    return [row["id"] for row in found]


def in_the_notebook(home: Home, chance: random.Random) -> None:
    """One change of the many a user or an agent makes there. Some are refused, as ever."""
    book, word = home.notebook, chance.choice(WORDS)
    kind = chance.choice(["space", "section", "document", "document", "item", "item"])
    there = ids(home, kind)
    containers = ids(home, KINDS.get(kind, ""))
    changes: dict[str, Any] = chance.choice(
        [
            {"title": word},
            {"summary": word},
            {"status": chance.choice(["open", "active", "done"])},
            {"tags": [word, "new"]},
        ]
    )
    match chance.randrange(8):
        case 0 | 1 | 2:
            inside = chance.choice(containers) if containers else None
            book.edit({"kind": kind, "title": word, "container": inside})
        case 3 | 4 if there:
            book.edit(changes, chance.choice(there))
        case 5 if len(there) > 1 and kind in ("document", "item"):
            one, other = chance.sample(there, 2)
            linked = {"links": [other]} if kind == "document" else {"dependencies": [other]}
            book.edit(linked, one)
        case 6 if spaces := ids(home, "space"):
            add_file(home, chance.choice(spaces), f"{chance.randrange(2**40):x}", word)
        case 7 if chance.random() < 0.4 and kind in ("space", "document") and there:
            book.remove(chance.choice(there))
        case _ if there:
            ref = chance.choice(there)
            book.edit({}, ref, restore=1)


def elsewhere(home: Home, chance: random.Random) -> None:
    """One change to anything else that is kept."""
    word, later = chance.choice(WORDS), NOW + timedelta(minutes=chance.randrange(600))
    todos, tasks = home.todos.open(), home.tasks.recent(finished=9)
    tools = home.toolbox.tools()
    ways: list[Callable[[], object]] = [
        lambda: home.todos.add(word, None, later),
        lambda: home.reminders.add(word, later, NOW),
        lambda: home.tasks.add(word, Status.ACTIVE, later),
        lambda: home.toolbox.add(plan(word.casefold()), later),
        lambda: home.board.add(Face(word, "a"), later, kept=False),
        lambda: home.skills.add(how_to(word), later, draft=chance.random() < 0.3),
    ]
    if todos:
        todo = chance.choice(todos).id
        ways += [
            lambda: home.todos.remove(todo),
            lambda: home.todos.complete(todo, later, keep_until=later + timedelta(days=9)),
        ]
    if reminders := home.reminders.upcoming():
        reminder = chance.choice(reminders).id
        ways += [
            lambda: home.reminders.cancel(reminder),
            lambda: home.reminders.reschedule(reminder, later),
        ]
    if cards := home.board.up():
        card = chance.choice(cards)
        ways += [
            lambda: home.board.change(card, Face(word, "b"), later, kept=False),
            lambda: home.board.keep(card.id, kept=chance.random() < 0.5),
            lambda: home.board.take_down([card.id], later),
        ]
    if timers := home.toolbox.timers():
        timer = chance.choice(timers)
        ways += [
            lambda: home.toolbox.update_timer(replace(timer, due_at=later, seen=word)),
            lambda: home.toolbox.remove_timer(timer.id),
        ]
    if tasks:
        task = chance.choice(tasks).id
        ways += [
            lambda: home.tasks.set_title(task, word, later),
            lambda: home.tasks.add_note(task, NoteKind.PROGRESS, word, later),
            lambda: home.tasks.set_plan(task, [word, "after that"], later),
            lambda: home.tasks.remove(task),
        ]
    if skills := [*home.skills.kept(), *home.skills.drafts()]:
        skill = chance.choice(skills)
        other = how_to(chance.choice(WORDS), word)
        ways += [
            lambda: home.skills.change(skill, other, later, learned=False),
            lambda: home.skills.mark_deleted(skill.id, later),
            lambda: home.skills.turn(skill.id, on=chance.random() < 0.5),
            lambda: home.skills.used(skill.id, later),
            lambda: home.skills.keep(skill, later),
            lambda: home.skills.remove(skill.id),
        ]
    if gone := home.skills.deleted():
        back = chance.choice(gone).id
        ways += [lambda: home.skills.mark_deleted(back, None)]
    if tools:
        tool = chance.choice(tools)
        ways += [
            lambda: home.toolbox.change(tool, plan(tool.plan.name, 2), later, previous=tool.plan),
            lambda: home.toolbox.mark_deleted(tool.id, later),
            lambda: home.toolbox.ran(tool.id, later, ""),
            lambda: home.toolbox.add_timer(a_timer(tool.id, f"{chance.randrange(2**32):x}", later)),
            lambda: home.toolbox.purge(later),
        ]
    chance.choice(ways)()


def a_timer(tool: str, timer: str, due: datetime) -> Timer:
    return Timer(timer, tool, "Look", {}, "when", "", once=False, due_at=due, first_at=due)


def something(home: Home, chance: random.Random) -> None:
    try:
        chance.choice([in_the_notebook, elsewhere])(home, chance)
    except ToolError:
        # Taken, circular, or no such revision: refused here, so nothing changed.
        return
    except Exception as exc:
        if "UNIQUE" not in str(exc):
            raise


def meet(home: Home, other: Home, *, limit: int) -> None:
    """One question and its answer, for each database; the rest may never come."""
    for name, db in home.synced.items():
        theirs = other.synced[name]
        page = theirs.changes(*db.cursor(other.name), limit=limit)
        db.apply(other.name, page, peer_has=theirs.cursor(home.name))


def until_nothing_is_new(homes: list[Home]) -> int:
    """How many rounds it takes."""
    for number in range(1, 12):
        before = [db.upto() for home in homes for db in home.synced.values()]
        for home in homes:
            for other in homes:
                if home is not other:
                    for name, db in home.synced.items():
                        more = True
                        while more:
                            page = other.synced[name].changes(*db.cursor(other.name), limit=3000)
                            has = other.synced[name].cursor(home.name)
                            db.apply(other.name, page, peer_has=has)
                            more = page.more
        if before == [db.upto() for home in homes for db in home.synced.values()]:
            return number
    raise AssertionError("the devices never agree")


def everything(home: Home) -> dict[str, list[str]]:
    """All that is shared, as it is on this device."""
    found = {}
    for name, db in home.synced.items():
        with db.reading() as conn:
            for table in db.tables.values():
                rows = [dict(row) for row in conn.execute(f"SELECT * FROM {table.name}")]
                kept = [{k: v for k, v in row.items() if k in table.columns} for row in rows]
                found[f"{name}.{table.name}"] = sorted(json.dumps(row) for row in kept)
    return found


def broken(home: Home) -> list[str]:
    """What Groot relies on and isn't so."""
    db = home.notebook.db
    wrong = [f"foreign key: {tuple(row)}" for row in db.execute("PRAGMA foreign_key_check")]
    there = {row["id"]: row["kind"] for row in db.execute("SELECT id, kind FROM entries")}
    for row in db.execute("SELECT * FROM entries"):
        if row["kind"] != "space" and there.get(row["container"]) != KINDS[row["kind"]]:
            wrong.append(f"{row['kind']} in {there.get(row['container'])}")
        named = [*json.loads(row["links"]), *json.loads(row["dependencies"])]
        wrong += [f"{row['kind']} names a deleted one" for one in named if one not in there]
        home.notebook.read(row["id"], 0, 100)
    history = db.execute("SELECT id FROM history")
    wrong += ["history of a deleted one" for row in history if row["id"] not in there]
    files = db.execute("SELECT entry FROM files")
    wrong += ["file of a deleted one" for row in files if row["entry"] not in there]
    db.execute("INSERT INTO search(search, rank) VALUES('integrity-check', 1)")
    tools = home.toolbox.tools()
    wrong += [f"tool {t.plan.name}" for t in tools if home.toolbox.named(t.plan.name) != t]
    titles = [one.skill.title.casefold() for one in home.skills.kept()]
    wrong += [f"two skills {title}" for title in titles if titles.count(title) > 1]
    return wrong


@pytest.mark.parametrize("seed", range(12))
def test_whatever_is_done_on_three_devices_they_end_up_the_same(tmp_path: Path, seed: int) -> None:
    # Arrange
    chance = random.Random(seed)
    homes = [Home(tmp_path, name) for name in ("mac", "pi", "desk")]

    # Act
    for _ in range(150):
        something(chance.choice(homes), chance)
        if chance.random() < 0.25:
            one, other = chance.sample(homes, 2)
            meet(one, other, limit=chance.choice([1, 500, 100_000]))
    until_nothing_is_new(homes)

    # Assert
    first, *rest = [everything(home) for home in homes]
    for table, rows in first.items():
        assert all(other[table] == rows for other in rest), table
    assert [broken(home) for home in homes] == [[], [], []]
