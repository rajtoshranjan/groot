"""What of Groot's own databases is shared (storage/synced.py), with the real stores."""

import json
import sqlite3
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import pytest

from groot.config import Settings
from groot.domain.made import ToolPlan
from groot.domain.permissions import PermissionLevel
from groot.domain.skills import Skill
from groot.errors import ToolError
from groot.servers.reminders.store import ReminderStore
from groot.servers.schedules.store import ScheduleStore
from groot.servers.skills.store import SkillStore
from groot.servers.tasks.store import NoteKind, Status, TaskStore
from groot.servers.todos.store import TodoStore
from groot.servers.toolbox.store import ToolboxStore
from groot.servers.whiteboard.store import BoardStore, Face
from groot.servers.workspace.store import Notebook
from groot.storage.actions import ActionStore
from groot.storage.approvals import ApprovalStore
from groot.storage.database import connect
from groot.storage.journal import Journal
from groot.storage.sync import Applied, SyncedDatabase
from groot.storage.synced import FOUND_AGAIN, synced_databases
from groot.storage.trace import TraceLog

NOW = datetime(2027, 1, 4, 9, 0, tzinfo=UTC)
TZ = ZoneInfo("UTC")


class Book(Notebook):
    def edit(self, *args: Any, **kwargs: Any) -> dict[str, Any]:
        # Two edits on two devices are never within the same thousandth of a second here.
        time.sleep(0.002)
        return super().edit(*args, **kwargs)


class Home:
    """One device with the databases Groot makes there."""

    def __init__(self, folder: Path, name: str) -> None:
        self.name = name
        self.settings = Settings(_env_file=None, data_dir=folder / name, timezone="UTC")
        self.settings.data_dir.mkdir()
        self.groot = connect(self.settings.db_path)
        self.todos = TodoStore(self.settings.todos_path)
        self.reminders = ReminderStore(self.settings.reminders_path)
        self.tasks = TaskStore(self.settings.tasks_path, device=name)
        self.board = BoardStore(self.settings.board_path)
        self.toolbox = ToolboxStore(self.settings.toolbox_path)
        self.skills = SkillStore(self.settings.skills_path)
        self.approvals = ApprovalStore(self.settings.approvals_path)
        self.schedules = ScheduleStore(self.settings.schedules_path)
        self.notebook = Book(self.settings.workspace_path, TZ, self.settings.workspace_files)
        self.journal = Journal(self.settings.journal_path)
        TraceLog(self.settings.trace_db_path).close()
        self.synced: dict[str, SyncedDatabase] = {
            db.name: db for db in synced_databases(self.settings)
        }
        for db in self.synced.values():
            db.attach(name)

    def pull(self, other: "Home") -> Applied:
        found = Applied()
        for name, db in self.synced.items():
            theirs = other.synced[name]
            page = theirs.changes(*db.cursor(other.name))
            found += db.apply(other.name, page, peer_has=theirs.cursor(self.name))
        return found


@pytest.fixture
def mac(tmp_path: Path) -> Home:
    return Home(tmp_path, "mac")


@pytest.fixture
def pi(tmp_path: Path) -> Home:
    return Home(tmp_path, "pi")


def together(*homes: Home) -> Applied:
    found = Applied()
    for _ in range(3):
        for one in homes:
            for other in homes:
                if one is not other:
                    found += one.pull(other)
    return found


def plan(name: str, count: int = 1) -> ToolPlan:
    script = f"async def main():\n    return {count}"
    return ToolPlan(name=name, purpose="Counts", script=script)


def add_file(home: Home, space: str, folder: str, text: str) -> None:
    home.notebook.add_file(space, folder, "plan.pdf", len(text), text=text, summary="")


def add_item(home: Home, document: str, title: str) -> str:
    return str(home.notebook.edit({"kind": "item", "title": title, "container": document})["id"])


def test_every_table_is_shared_or_said_not_to_be(mac: Home) -> None:
    # Arrange
    own = {"devices", "master", "sqlite_sequence", "begun_for_others", "proposed_here", "waiting"}

    # Act
    missing = {
        f"{name}.{table}"
        for name, db in mac.synced.items()
        for (table,) in sqlite3.connect(db.path).execute(
            "SELECT name FROM sqlite_master WHERE type = 'table'"
        )
        if table not in db.tables and table not in own and not table.startswith(("_sync", "search"))
    }

    # Assert
    assert missing == set()


def how_to(title: str, how: str = "1. Do it") -> Skill:
    return Skill(title=title, when="When asked", how=how)


def test_a_skill_taught_on_one_device_is_on_the_others(mac: Home, pi: Home) -> None:
    # Arrange
    taught = mac.skills.add(how_to("Weekly report"), NOW)
    draft = mac.skills.add(how_to("Book a desk"), NOW, learned=True, draft=True)
    together(mac, pi)

    # Act
    pi.skills.change(taught, how_to("Weekly report", "1. Send it"), NOW, learned=False)
    pi.skills.keep(draft, NOW)
    together(mac, pi)

    # Assert
    assert [(one.skill.title, one.skill.how) for one in mac.skills.kept()] == [
        ("Book a desk", "1. Do it"),
        ("Weekly report", "1. Send it"),
    ]
    assert mac.skills.kept() == pi.skills.kept()
    assert mac.skills.drafts() == []


def test_what_is_always_allowed_on_one_device_is_on_the_others(mac: Home, pi: Home) -> None:
    # Arrange
    level = PermissionLevel.IRREVERSIBLE_WRITE
    kept = mac.approvals.add("rules__send_email", level, {"to": ["a@example.com"]}, NOW)
    removed = mac.approvals.add("rules__delete_event", level, {}, NOW)
    mac.approvals.note("action", kept.id, NOW)
    together(mac, pi)

    # Act
    pi.approvals.remove(removed.id)
    together(mac, pi)

    # Assert
    assert mac.approvals.rules() == pi.approvals.rules() == [kept]
    assert pi.approvals.ran() == {"action": kept.id}


def test_two_skills_of_one_title_are_both_kept(mac: Home, pi: Home) -> None:
    # Arrange
    mac.skills.add(how_to("Weekly report", "on the mac"), NOW)
    pi.skills.add(how_to("weekly REPORT", "on the pi"), NOW)

    # Act
    together(mac, pi)

    # Assert
    for home in (mac, pi):
        assert {one.skill.how for one in home.skills.kept()} == {"on the mac", "on the pi"}
        assert len({one.skill.title.casefold() for one in home.skills.kept()}) == 2


def test_a_draft_kept_on_two_devices_at_once_is_there_once(mac: Home, pi: Home) -> None:
    # Arrange
    draft = mac.skills.add(how_to("Weekly report"), NOW, learned=True, draft=True)
    together(mac, pi)

    # Act
    mac.skills.keep(draft, NOW)
    pi.skills.keep(draft, NOW + timedelta(minutes=1))
    together(mac, pi)

    # Assert
    assert [one.id for one in mac.skills.kept()] == [one.id for one in pi.skills.kept()]
    assert [one.id for one in mac.skills.kept()] == [draft.id]


def test_what_a_skill_said_before_another_device_wrote_over_it_is_handed_back(
    mac: Home, pi: Home
) -> None:
    # Arrange
    taught = mac.skills.add(how_to("Weekly report"), NOW)
    together(mac, pi)

    # Act
    mac.skills.change(taught, how_to("Weekly report", "as on the mac"), NOW, learned=False)
    time.sleep(0.002)
    pi.skills.change(taught, how_to("Weekly report", "as on the pi"), NOW, learned=False)
    found = together(mac, pi)

    # Assert
    assert mac.skills.kept() == pi.skills.kept()
    assert mac.skills.kept()[0].skill.how == "as on the pi"
    assert [(lost.column, lost.value) for lost in found.lost] == [("how", "as on the mac")]


def test_what_grew_old_goes_on_each_device_by_itself(mac: Home, pi: Home) -> None:
    # Arrange
    taught = mac.skills.add(how_to("Weekly report"), NOW)
    mac.skills.mark_deleted(taught.id, NOW)
    mac.skills.add(how_to("Book a desk"), NOW, learned=True, draft=True)
    together(mac, pi)

    # Act
    purged = mac.skills.purge(NOW + timedelta(days=31))
    together(mac, pi)

    # Assert
    assert purged == 2
    assert (mac.skills.deleted(), mac.skills.drafts()) == ([], [])
    assert (len(pi.skills.deleted()), len(pi.skills.drafts())) == (1, 1)


def test_todos_reminders_tasks_and_cards_are_on_both(mac: Home, pi: Home) -> None:
    # Arrange
    mac.todos.add("Buy milk", None, NOW)
    mac.reminders.add("Call Ariel", NOW, NOW)
    task = mac.tasks.add("Book the train", Status.ACTIVE, NOW)
    mac.tasks.add_note(task.id, NoteKind.PROGRESS, "Looked up times", NOW)
    mac.tasks.set_plan(task.id, ["Pick one", "Pay"], NOW)
    mac.board.add(Face("Trip", "Leaves at 9"), NOW, kept=True)
    mac.toolbox.add(plan("count_things"), NOW)
    mac.journal.add(NOW, "What's on today?", "Nothing.", tainted=False)

    # Act
    pi.pull(mac)

    # Assert
    assert [todo.text for todo in pi.todos.open()] == ["Buy milk"]
    assert [reminder.text for reminder in pi.reminders.upcoming()] == ["Call Ariel"]
    there = pi.tasks.get(task.id)
    assert there is not None
    assert [part.text for part in there.plan] == ["Pick one", "Pay"]
    assert [card.face.title for card in pi.board.up()] == ["Trip"]
    assert [tool.plan.name for tool in pi.toolbox.tools()] == ["count_things"]
    assert [entry.said for entry in pi.journal.since(NOW)] == ["What's on today?"]


def test_deleting_the_journal_deletes_it_on_both_and_from_the_search(mac: Home, pi: Home) -> None:
    # Arrange
    mac.journal.add(NOW, "Is the garden wet?", "Yes.", tainted=False)
    pi.pull(mac)
    found = pi.journal.search("garden")

    # Act
    mac.journal.clear()
    pi.pull(mac)

    # Assert
    assert len(found) == 1
    assert pi.journal.search("garden") == []
    assert pi.journal.since(NOW) == []


def add_space(home: Home, title: str) -> str:
    return str(home.notebook.edit({"kind": "space", "title": title})["id"])


def add_document(home: Home, space: str, title: str, body: str = "") -> str:
    entry = {"kind": "document", "title": title, "container": space, "body": body}
    return str(home.notebook.edit(entry)["id"])


def read(home: Home, ref: str) -> dict[str, Any]:
    return home.notebook.read(ref, 0, 1000)


def test_a_notebook_entry_is_found_by_its_words_on_the_other_device(mac: Home, pi: Home) -> None:
    # Arrange
    space = add_space(mac, "House")
    add_document(mac, space, "Roof", "It leaks near the chimney")

    # Act
    pi.pull(mac)

    # Assert
    assert [e["title"] for e in pi.notebook.find(query="chimney")["entries"]] == ["Roof"]


def test_two_edits_of_one_document_leave_the_older_as_a_revision(mac: Home, pi: Home) -> None:
    # Arrange
    space = add_space(mac, "House")
    roof = add_document(mac, space, "Roof", "It leaks")
    pi.pull(mac)
    mac.notebook.edit({"body": "It leaks badly"}, roof)
    pi.notebook.edit({"body": "It is fixed"}, roof)

    # Act
    found = together(mac, pi)

    # Assert
    assert read(mac, roof) == read(pi, roof)
    assert read(mac, roof)["body"] == "It is fixed"
    snapshots = [row["snapshot"] for row in pi.notebook.db.execute("SELECT snapshot FROM history")]
    assert any("It leaks badly" in snapshot for snapshot in snapshots)
    assert not found.lost
    # Another edit and going back to it still work.
    mac.notebook.edit({"body": "All good"}, roof)


def drafts(home: Home, ref: str) -> list[str]:
    """Every text a document has had, the first one first."""
    rows = home.notebook.db.execute(
        "SELECT revision, snapshot FROM history WHERE id = ? ORDER BY revision", (ref,)
    ).fetchall()
    numbers = [row["revision"] for row in rows]
    assert read(home, ref)["revision"] > max(numbers, default=0)
    return [json.loads(row["snapshot"])["body"] for row in rows]


@pytest.mark.parametrize("later", ["title", "body", "body twice"])
def test_no_draft_is_lost_when_two_devices_edited_apart(mac: Home, pi: Home, later: str) -> None:
    # Arrange
    roof = add_document(mac, add_space(mac, "House"), "Roof", "It leaks")
    pi.pull(mac)
    mac.notebook.edit({"body": "mac one"}, roof)
    mac.notebook.edit({"body": "mac two"}, roof)
    if later == "title":
        pi.notebook.edit({"title": "The roof"}, roof)
    else:
        pi.notebook.edit({"body": "pi one"}, roof)
    if later == "body twice":
        pi.notebook.edit({"body": "pi two"}, roof)

    # Act
    together(mac, pi)
    pi.notebook.edit({"summary": "About the roof"}, roof)
    together(mac, pi)

    # Assert
    written = {"It leaks", "mac one", "mac two"}
    written |= {"title": set(), "body": {"pi one"}, "body twice": {"pi one", "pi two"}}[later]
    for home in (mac, pi):
        assert {*drafts(home, roof), read(home, roof)["body"]} == written
    assert drafts(mac, roof) == drafts(pi, roof)


def test_an_earlier_draft_from_another_device_can_be_restored(mac: Home, pi: Home) -> None:
    # Arrange
    roof = add_document(mac, add_space(mac, "House"), "Roof", "It leaks")
    pi.pull(mac)
    mac.notebook.edit({"body": "mac one"}, roof)
    mac.notebook.edit({"body": "mac two"}, roof)
    pi.notebook.edit({"body": "pi one"}, roof)
    together(mac, pi)
    number = drafts(pi, roof).index("mac two") + 1

    # Act
    pi.notebook.edit({}, roof, restore=number)

    # Assert
    assert read(pi, roof)["body"] == "mac two"
    assert "pi one" in drafts(pi, roof)


def test_nothing_of_a_deleted_document_comes_back(mac: Home, pi: Home) -> None:
    # Arrange
    roof = add_document(mac, add_space(mac, "House"), "Roof", "It leaks")
    pi.pull(mac)
    mac.notebook.remove(roof)
    pi.notebook.edit({"body": "It is fixed"}, roof)

    # Act
    together(mac, pi)

    # Assert
    for home in (mac, pi):
        assert home.notebook.db.execute("SELECT * FROM history").fetchall() == []


def test_what_came_before_the_thing_it_belongs_to_is_left_alone(mac: Home, pi: Home) -> None:
    # Arrange: the pi has only heard of a part of what the mac has.
    mac.notebook.remove(add_space(mac, "Work"))
    space = add_space(mac, "House")
    roof = add_document(mac, space, "Roof", "It leaks")
    mac.notebook.edit({"body": "It is fixed"}, roof)
    page = mac.synced["notebook"].changes("", 0)
    rows = [row for row in page.rows if json.loads(row.key)[0] != space]
    broken_off = page.model_copy(update={"rows": rows, "upto": 0})

    # Act
    pi.synced["notebook"].apply("mac", broken_off, peer_has=("", 0))
    pi.pull(mac)

    # Assert
    assert read(pi, roof)["container"] == space
    assert drafts(pi, roof) == ["It leaks"]
    assert [s["id"] for s in pi.notebook.overview()] == [space]


def test_a_document_can_be_edited_whose_link_was_deleted_elsewhere(mac: Home, pi: Home) -> None:
    # Arrange
    space = add_space(mac, "House")
    roof, plan = add_document(mac, space, "Roof", "It leaks"), add_document(mac, space, "Plan", "")
    first = add_item(mac, plan, "Buy tiles")
    second = add_item(mac, plan, "Lay tiles")
    pi.pull(mac)
    pi.notebook.edit({"links": [plan]}, roof)
    pi.notebook.edit({"dependencies": [first]}, second)
    mac.notebook.remove(plan)
    kept = add_document(mac, space, "Later", "")
    together(mac, pi)

    # Act
    mac.notebook.edit({"body": "It is fixed"}, roof)
    with pytest.raises(ToolError, match="existing document"):
        pi.notebook.edit({"links": [plan]}, roof)
    pi.notebook.edit({"links": [kept]}, roof)

    # Assert
    assert read(mac, roof)["body"] == "It is fixed"
    assert read(pi, roof)["links"] == [kept]


def test_a_file_replaced_on_two_devices_is_there_twice(mac: Home, pi: Home) -> None:
    # Arrange
    space = add_space(mac, "House")
    add_file(mac, space, "a", "the first one")
    together(mac, pi)
    add_file(mac, space, "b", "from the mac")
    add_file(pi, space, "c", "from the pi")

    # Act
    together(mac, pi)
    add_file(mac, space, "d", "the last one")
    together(mac, pi)

    # Assert
    for home in (mac, pi):
        files = home.notebook.db.execute("SELECT folder, name FROM files ORDER BY folder")
        assert [tuple(row) for row in files] == [("b", "plan.pdf"), ("d", "plan.pdf")]
        titles = [d["title"] for s in home.notebook.overview() for d in s["documents"]]
        assert sorted(titles) == ["plan.pdf", "plan.pdf (other version)"]


def test_two_spaces_of_one_name_get_different_ones(mac: Home, pi: Home) -> None:
    # Arrange
    add_space(mac, "House")
    add_space(pi, "house")

    # Act
    together(mac, pi)

    # Assert
    titles = [space["title"] for space in mac.notebook.overview()]
    assert titles == [space["title"] for space in pi.notebook.overview()]
    assert len(titles) == 2
    assert sorted(title.casefold() for title in titles) == ["house", "house (2)"]


def test_a_document_put_in_a_space_deleted_elsewhere_isnt_lost(mac: Home, pi: Home) -> None:
    # Arrange
    space = add_space(mac, "House")
    pi.pull(mac)
    mac.notebook.remove(space)
    roof = add_document(pi, space, "Roof", "It leaks")

    # Act
    together(mac, pi)

    # Assert
    for home in (mac, pi):
        assert read(home, roof)["container"] == FOUND_AGAIN
        assert [s["title"] for s in home.notebook.overview()] == ["Kept from a deleted workspace"]


def test_two_tools_of_one_name_get_different_ones(mac: Home, pi: Home) -> None:
    # Arrange
    mac.toolbox.add(plan("count_things"), NOW)
    pi.toolbox.add(plan("count_things", 2), NOW)

    # Act
    together(mac, pi)

    # Assert
    for home in (mac, pi):
        tools = home.toolbox.tools()
        assert [tool.plan.name for tool in tools] == ["count_things", "count_things_2"]
        assert all(home.toolbox.named(tool.plan.name) == tool for tool in tools)


def test_a_tool_that_got_another_name_keeps_it_when_it_was_changed_elsewhere(
    mac: Home, pi: Home
) -> None:
    # Arrange
    mac.toolbox.add(plan("count_things"), NOW)
    tool = pi.toolbox.add(plan("count_things", 2), NOW)
    together(mac, pi)
    renamed = mac.toolbox.get(tool.id)
    assert renamed is not None

    # Act: from before the pi heard of its new name.
    pi.toolbox.change(tool, plan("count_things", 3), NOW, previous=tool.plan)
    together(mac, pi)

    # Assert
    for home in (mac, pi):
        found = home.toolbox.get(tool.id)
        assert found is not None
        assert found.plan == plan(renamed.plan.name, 3)
        assert home.toolbox.named(renamed.plan.name) == found


def test_items_that_wait_for_each_other_after_a_merge_can_still_be_edited(
    mac: Home, pi: Home
) -> None:
    # Arrange
    document = add_document(mac, add_space(mac, "House"), "Roof")
    first, second = add_item(mac, document, "Tiles"), add_item(mac, document, "Beams")
    third = add_item(mac, document, "Nails")
    mac.notebook.edit({"dependencies": [first]}, third)
    together(mac, pi)
    mac.notebook.edit({"dependencies": [second]}, first)
    pi.notebook.edit({"dependencies": [first]}, second)
    together(mac, pi)

    # Act
    mac.notebook.edit({"status": "done"}, first)

    # Assert
    assert read(mac, first)["status"] == "done"
    with pytest.raises(ToolError, match="Circular"):
        mac.notebook.edit({"parent": third}, first)


def test_a_todo_changed_on_both_keeps_what_was_overwritten(mac: Home, pi: Home) -> None:
    # Arrange
    todo = mac.todos.add("Buy milk", None, NOW)
    pi.pull(mac)
    with mac.todos._conn as conn:
        conn.execute("UPDATE todos SET text = 'Buy 2 milks'")
    with pi.todos._conn as conn:
        conn.execute("UPDATE todos SET text = 'Buy oat milk'")

    # Act
    found = together(mac, pi)

    # Assert
    assert [t.text for t in mac.todos.open()] == [t.text for t in pi.todos.open()]
    assert len(found.lost) == 1
    assert todo.id in found.lost[0].key


def test_a_proposal_is_known_on_the_other_device(mac: Home, pi: Home) -> None:
    # Arrange
    mac.groot.execute(
        "INSERT INTO pending_actions (id, created_at, request_id, tool, arguments, permission,"
        " tainted, status) VALUES ('a1', ?, 'r', 'x__send', '{}', 'irreversible_write', 0,"
        " 'pending')",
        (NOW.isoformat(),),
    )
    mac.groot.commit()

    # Act
    pi.pull(mac)

    # Assert
    assert ActionStore(pi.groot).get("a1") is not None
