"""One set of data on every device (core/sync.py), over the in-memory network."""

import asyncio
import json
import sqlite3
from contextlib import closing
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from groot.domain.devices import Message
from groot.errors import DeviceCopied, DeviceError, DeviceUnreachable
from groot.memory.profile import PROFILE_TEMPLATE
from groot.settings_catalog import change
from groot.storage.files import write_private
from groot.storage.sync import SyncedDatabase
from groot.storage.this_device import this_device
from groot.tools.registry import ServerSpec, load_servers, save_added
from tests.fake_network import Network, until
from tests.homes import NOW, Home, homes, same_todos

pytestmark = pytest.mark.anyio

JIRA = ServerSpec(
    name="jira",
    url="https://jira.example/mcp",
    headers={"Authorization": "Bearer t"},
    permission="irreversible_write",
    tool_permissions={"search": "read"},
    untrusted_content=True,
    added=True,
)


async def test_a_change_on_either_reaches_the_other_by_itself(tmp_path: Path) -> None:
    async with homes(tmp_path, "mac", "pi") as (mac, pi):
        # Act
        mac.add("Buy milk")
        pi.add("Call Ariel")

        # Assert
        await until(lambda: mac.todo() == pi.todo() == ["Buy milk", "Call Ariel"])


async def test_alone_nothing_is_noted_in_any_database(tmp_path: Path) -> None:
    async with homes(tmp_path, "mac") as (mac,):
        # Act
        mac.add("Buy milk")

        # Assert
        assert not SyncedDatabase("todos", mac.settings.todos_path, ()).attached()
        assert mac.network.lines == {}


async def test_a_newcomer_adds_what_it_knows_and_gets_the_rest(tmp_path: Path) -> None:
    async with homes(tmp_path, "mac", "pi", joined=False) as (mac, pi):
        # Arrange
        mac.add("Buy milk")
        mac.learn("Ariel is my manager")
        pi.add("Call Ariel")
        pi.learn("I run on Mondays")

        # Act
        await pi.join(mac, "add")

        # Assert
        await until(lambda: mac.todo() == pi.todo() == ["Buy milk", "Call Ariel"])
        await until(
            lambda: mac.facts() == pi.facts() == ["Ariel is my manager", "I run on Mondays"]
        )


async def test_a_newcomer_can_replace_what_it_knows(tmp_path: Path) -> None:
    async with homes(tmp_path, "mac", "pi", joined=False) as (mac, pi):
        # Arrange
        mac.add("Buy milk")
        mac.learn("Ariel is my manager")
        pi.add("Call Ariel")
        pi.learn("I run on Mondays")

        # Act
        await pi.join(mac, "replace")

        # Assert
        assert pi.todo() == ["Buy milk"]
        assert pi.facts() == ["Ariel is my manager"]
        await mac.meet()
        assert mac.todo() == ["Buy milk"]


@pytest.mark.parametrize("how", ["add", "replace"])
async def test_what_a_newcomer_had_is_backed_up(tmp_path: Path, how: str) -> None:
    async with homes(tmp_path, "mac", "pi", joined=False) as (mac, pi):
        # Arrange
        pi.add("Call Ariel")
        pi.learn("I run on Mondays")

        # Act
        await pi.join(mac, "add" if how == "add" else "replace")

        # Assert
        (backup,) = pi.sync.backups.all()
        assert "I run on Mondays" in (backup / "profile.md").read_text()
        assert (backup / "todos.db").stat().st_mode & 0o777 == 0o600


async def test_the_newcomer_has_everything_when_joining_is_over(tmp_path: Path) -> None:
    async with homes(tmp_path, "mac", "pi", joined=False) as (mac, pi):
        # Arrange
        for number in range(200):
            mac.add(f"{number:03} " + "x" * 4000)

        # Act
        await pi.join(mac)

        # Assert
        assert pi.todo() == mac.todo()
        assert pi.restarts == 1
        assert mac.restarts == 0


async def test_changes_made_apart_meet_when_the_devices_do(tmp_path: Path) -> None:
    async with homes(tmp_path, "mac", "pi") as (mac, pi):
        # Arrange
        await mac.go_away()
        mac.add("Buy milk")
        pi.add("Call Ariel")
        await asyncio.sleep(0.05)
        apart = (mac.todo(), pi.todo())

        # Act
        mac.network.away.clear()
        await mac.meet()

        # Assert
        assert apart == (["Buy milk"], ["Call Ariel"])
        await until(lambda: mac.todo() == pi.todo() == ["Buy milk", "Call Ariel"])


async def test_a_change_passes_through_a_device_both_reach(tmp_path: Path) -> None:
    async with homes(tmp_path, "mac", "pi", "desk") as (mac, pi, desk):
        # Arrange
        await mac.go_away()
        pi.add("Call Ariel")
        await same_todos(pi, desk)
        mac.network.away.clear()
        await pi.go_away()
        mac.network.later(seconds=10)

        # Act
        await mac.meet()

        # Assert
        await until(lambda: mac.todo() == ["Call Ariel"])


async def test_a_file_in_a_workspace_is_copied_and_deleted_with_it(tmp_path: Path) -> None:
    async with homes(tmp_path, "mac", "pi") as (mac, pi):
        # Arrange
        space = str(mac.notebook.edit({"kind": "space", "title": "House"})["id"])
        folder = mac.settings.workspace_files / "f1"
        folder.mkdir(parents=True)
        (folder / "plan.pdf").write_bytes(bytes(range(256)) * 10_000)
        mac.notebook.add_file(space, "f1", "plan.pdf", 2_560_000, text="Plan", summary="A plan")

        # Act
        there = pi.settings.workspace_files / "f1" / "plan.pdf"
        await until(there.exists)
        copied = there.read_bytes()
        mac.notebook.remove(space)

        # Assert
        assert copied == bytes(range(256)) * 10_000
        await until(lambda: not there.parent.exists())


async def test_a_file_is_asked_for_by_its_name_only(tmp_path: Path) -> None:
    async with homes(tmp_path, "mac", "pi") as (mac, pi):
        # Arrange
        (mac.settings.data_dir / "api-token").write_text("secret")
        ask = {"ask": "file", "folder": "..", "name": "api-token", "at": 0}

        # Act & Assert
        with pytest.raises(DeviceError):
            await pi.devices.ask(await mac.sync.id(), ask, wait=1)


async def test_what_was_overwritten_unseen_can_be_put_back(tmp_path: Path) -> None:
    async with homes(tmp_path, "mac", "pi") as (mac, pi):
        # Arrange
        mac.add("Buy milk")
        await until(lambda: pi.todo() == ["Buy milk"])
        await mac.go_away()
        for home, text in ((mac, "Buy 2 milks"), (pi, "Buy oat milk")):
            await asyncio.sleep(0.003)
            with home.todos._conn as conn:
                conn.execute("UPDATE todos SET text = ?", (text,))
        mac.network.away.clear()
        await mac.meet()
        await until(lambda: mac.todo() == ["Buy oat milk"] and len(pi.sync.kept()) == 1)
        (kept,) = pi.sync.kept()

        # Act
        await pi.sync.put_back(kept.id)

        # Assert
        assert kept.text == "Buy 2 milks"
        assert kept.by == "mac"
        await until(lambda: mac.todo() == pi.todo() == ["Buy 2 milks"])
        await until(lambda: mac.sync.kept() == [])


async def test_forgetting_something_forgets_what_was_kept_of_it(tmp_path: Path) -> None:
    async with homes(tmp_path, "mac", "pi") as (mac, pi):
        # Arrange
        todo = mac.todos.add("Buy milk", None, NOW)
        await until(lambda: pi.todo() == ["Buy milk"])
        await mac.go_away()
        for home, text in ((mac, "Buy 2 milks"), (pi, "Buy oat milk")):
            await asyncio.sleep(0.003)
            with home.todos._conn as conn:
                conn.execute("UPDATE todos SET text = ?", (text,))
        mac.network.away.clear()
        await mac.meet()
        await until(lambda: len(pi.sync.kept()) == 1 and len(mac.sync.kept()) == 1)

        # Act
        pi.todos.remove(todo.id)

        # Assert
        await until(lambda: mac.todo() == [] and mac.sync.kept() == pi.sync.kept() == [])
        assert b"2 milks" not in mac.settings.sync_path.read_bytes()


async def test_a_copy_of_a_device_gets_an_id_of_its_own_and_can_then_join(tmp_path: Path) -> None:
    # Arrange: the pi's data folder is a copy of the mac's.
    network = Network()
    mac, pi = Home(network, tmp_path, "mac"), Home(network, tmp_path, "pi", here="mac-data")
    folder = pi.settings.data_dir
    before = this_device(folder)
    pi.add("Buy milk")

    # Act
    with pytest.raises(DeviceCopied, match=r"“mac”.*has one of its own now"):
        await pi.join(mac)

    # Assert
    assert this_device(folder) != before
    assert pi.restarts == 1
    assert pi.todo() == ["Buy milk"]
    assert not pi.sync.shares()


async def test_a_device_that_leaves_keeps_its_copy(tmp_path: Path) -> None:
    async with homes(tmp_path, "mac", "pi") as (mac, pi):
        # Arrange
        mac.add("Buy milk")
        await until(lambda: pi.todo() == ["Buy milk"])

        # Act
        await pi.devices.leave()
        pi.add("Call Ariel")
        await asyncio.sleep(0.05)

        # Assert
        assert pi.todo() == ["Buy milk", "Call Ariel"]
        assert mac.todo() == ["Buy milk"]
        assert not SyncedDatabase("todos", pi.settings.todos_path, ()).attached()


async def test_deleting_the_journal_is_said_to_be_open_until_all_have_done_it(
    tmp_path: Path,
) -> None:
    async with homes(tmp_path, "mac", "pi") as (mac, pi):
        # Arrange
        mac.journal.add(NOW, "Is the garden wet?", "Yes.", tainted=False)
        await until(lambda: len(pi.journal.since(NOW)) == 1)
        await until(lambda: mac.sync.still_have("journal") == [])
        await pi.go_away()

        # Act
        mac.journal.clear()
        mac.sync.cleared("journal")
        meanwhile = mac.sync.still_have("journal")
        mac.network.away.clear()
        await pi.meet()

        # Assert
        assert meanwhile == ["pi"]
        await until(lambda: pi.journal.since(NOW) == [])
        await until(lambda: mac.sync.still_have("journal") == [])


async def test_a_change_from_elsewhere_is_told_to_the_rest_of_groot(tmp_path: Path) -> None:
    async with homes(tmp_path, "mac", "pi") as (mac, pi):
        # Arrange
        pi.changed.clear()

        # Act
        mac.add("Buy milk")

        # Assert
        await until(lambda: "todos" in pi.changed)


async def test_after_a_restart_it_goes_on_where_it_was(tmp_path: Path) -> None:
    async with homes(tmp_path, "mac", "pi") as (mac, pi):
        # Arrange
        await pi.sync.close()
        mac.add("Buy milk")
        pi.add("Call Ariel")

        # Act
        pi.devices.followers.clear()
        pi.sync = pi.new_sync()
        await pi.sync.start()
        await pi.meet()

        # Assert
        await until(lambda: mac.todo() == pi.todo() == ["Buy milk", "Call Ariel"])


async def test_a_copy_that_breaks_off_goes_on_when_the_devices_meet(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    async with homes(tmp_path, "mac", "pi", joined=False) as (mac, pi):
        # Arrange
        for number in range(300):
            mac.add(f"{number:03} " + "x" * 4000)
        ask, asked = pi.devices.ask, 0

        async def breaks(device: str, message: Message, *, wait: float) -> Message:
            nonlocal asked
            asked += message["ask"] == "pull"
            if asked >= 2:
                raise DeviceUnreachable("the network is gone")
            return await ask(device, message, wait=wait)

        monkeypatch.setattr(pi.devices, "ask", breaks)

        # Act
        await pi.join(mac)
        some = len(pi.todo())
        monkeypatch.undo()
        pi.network.later(seconds=10)
        await pi.meet()

        # Assert
        assert some < 300
        await until(lambda: len(pi.todo()) == 300)


async def test_settings_are_the_same_on_a_newcomer_at_once(tmp_path: Path) -> None:
    async with homes(tmp_path, "mac", "pi", joined=False) as (mac, pi):
        # Arrange
        change(mac.env, "journal_days", "4")
        change(mac.env, "port", "9000")
        change(pi.env, "journal_days", "9")
        change(pi.env, "google_client_id", "mine")

        # Act
        await pi.join(mac)

        # Assert
        assert pi.settings_now().journal_days == 4
        assert pi.settings_now().port == 8765
        await until(lambda: mac.settings_now().google_client_id == "mine")
        assert mac.settings_now().port == 9000


async def test_a_setting_changed_on_one_device_changes_on_the_others(tmp_path: Path) -> None:
    async with homes(tmp_path, "mac", "pi") as (mac, pi):
        # Act
        change(pi.env, "journal_days", "4")

        # Assert
        await until(lambda: mac.settings_now().journal_days == 4)
        await until(lambda: "setting" in mac.changed)


async def test_timers_stay_on_when_they_were_on_on_the_newcomer(tmp_path: Path) -> None:
    async with homes(tmp_path, "mac", "pi", joined=False) as (mac, pi):
        # Arrange
        change(mac.env, "scheduler_enabled", "false")
        change(pi.env, "scheduler_enabled", "true")

        # Act
        await pi.join(mac)

        # Assert
        assert pi.settings_now().scheduler_enabled
        await until(lambda: mac.settings_now().scheduler_enabled)


@pytest.mark.parametrize("own", ["", "GROOT_NOTIFY_CHANNEL=none\n"])
@pytest.mark.parametrize("theirs", [True, False])
async def test_a_newcomer_shows_notifications_if_the_others_do(
    tmp_path: Path, own: str, theirs: bool
) -> None:
    async with homes(tmp_path, "mac", "pi", joined=False) as (mac, pi):
        # Arrange
        mac.devices.shows = theirs
        pi.env.write_text(pi.env.read_text() + own)

        # Act
        await pi.join(mac)

        # Assert
        shows = pi.settings_now().notify_channel != "none"
        assert shows is (theirs and not own)
        assert "NOTIFY_CHANNEL" not in pi.settings.shared_settings_path.read_text()


async def test_alone_again_the_settings_are_in_env(tmp_path: Path) -> None:
    async with homes(tmp_path, "mac", "pi", joined=False) as (mac, pi):
        # Arrange
        change(mac.env, "journal_days", "4")
        await pi.join(mac)

        # Act
        await pi.devices.leave()

        # Assert
        assert not pi.settings.shared_settings_path.exists()
        assert "GROOT_JOURNAL_DAYS=4" in pi.env.read_text()
        assert pi.settings_now().journal_days == 4


async def test_servers_and_sign_ins_come_along(tmp_path: Path) -> None:
    async with homes(tmp_path, "mac", "pi", joined=False) as (mac, pi):
        # Arrange
        save_added([JIRA], {"todos"}, mac.settings.added_servers_path)
        tokens = {"refresh_token": "r", "access_token": "a", "expires_at": 9.0, "scope": "s"}
        write_private(mac.settings.google_token_path, json.dumps(tokens))
        write_private(mac.settings.chatgpt_auth_path, json.dumps(tokens | {"host_id": "mac"}))
        write_private(mac.settings.mcp_auth_dir / "jira.json", json.dumps({"tokens": "t"}))

        # Act
        await pi.join(mac)

        # Assert
        assert load_servers(pi.settings.added_servers_path, added=True) == [JIRA]
        google = json.loads(pi.settings.google_token_path.read_text())
        # Each device gets access of its own with what is shared.
        assert google == {"refresh_token": "r", "scope": "s"}
        chatgpt = json.loads(pi.settings.chatgpt_auth_path.read_text())
        assert chatgpt == tokens
        assert (pi.settings.mcp_auth_dir / "jira.json").exists()
        for path in (pi.settings.google_token_path, pi.settings.chatgpt_auth_path):
            assert path.stat().st_mode & 0o777 == 0o600


async def test_a_device_that_leaves_takes_no_sign_in_that_two_cannot_renew(tmp_path: Path) -> None:
    async with homes(tmp_path, "mac", "pi", joined=False) as (mac, pi):
        # Arrange
        tokens = json.dumps({"refresh_token": "r", "client_id": "c"})
        write_private(mac.settings.chatgpt_auth_path, tokens)
        write_private(mac.settings.google_token_path, tokens)
        await pi.join(mac)

        # Act
        await pi.devices.leave()

        # Assert
        assert not pi.settings.chatgpt_auth_path.exists()
        assert pi.settings.google_token_path.exists()
        assert mac.settings.chatgpt_auth_path.exists()


async def test_no_backup_and_no_kept_text_holds_a_sign_in(tmp_path: Path) -> None:
    async with homes(tmp_path, "mac", "pi", joined=False) as (mac, pi):
        # Arrange
        for home, token in ((mac, "secret-mac"), (pi, "secret-pi")):
            write_private(home.settings.chatgpt_auth_path, json.dumps({"refresh_token": token}))

        # Act
        await pi.join(mac)
        await until(lambda: "secret-mac" in pi.settings.chatgpt_auth_path.read_text())

        # Assert
        assert mac.sync.kept() == pi.sync.kept() == []
        for path in (pi.settings.data_dir / "backups").rglob("*"):
            assert path.is_dir() or b"secret-" not in path.read_bytes()


async def test_whoever_asks_for_a_copy_waits_for_the_one_on_its_way(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    async with homes(tmp_path, "mac", "pi") as (mac, pi):
        # Arrange
        at_once = most = 0
        ask = pi.devices.ask

        async def slow(device: str, message: Message, *, wait: float) -> Message:
            nonlocal at_once, most
            at_once += message["ask"] == "pull"
            most = max(most, at_once)
            await asyncio.sleep(0.02)
            reply = await ask(device, message, wait=wait)
            at_once -= message["ask"] == "pull"
            return reply

        monkeypatch.setattr(pi.devices, "ask", slow)
        mac_id = await mac.sync.id()

        # Act
        await asyncio.gather(*(pi.sync.fetch(mac_id) for _ in range(3)))

        # Assert
        assert most == 1


async def test_a_device_that_is_new_has_nothing_of_the_user_yet(tmp_path: Path) -> None:
    async with homes(tmp_path, "mac", joined=False) as (mac,):
        # Arrange
        mac.settings.profile_path.write_text(PROFILE_TEMPLATE)
        new = await mac.sync.has_data()

        # Act
        mac.learn("I drink tea")

        # Assert
        assert not new
        assert await mac.sync.has_data()


async def test_a_backup_and_replaced_texts_go_after_their_time(tmp_path: Path) -> None:
    async with homes(tmp_path, "mac", "pi", joined=False) as (mac, pi):
        # Arrange
        await pi.join(mac)
        month = timedelta(days=30)
        soon = datetime.now(UTC) + timedelta(days=1)
        await pi.sync.purge(soon, month)
        kept = pi.sync.backups.all()

        # Act
        await pi.sync.purge(soon + month, month)

        # Assert
        assert len(kept) == 1
        assert pi.sync.backups.all() == []


async def test_a_device_that_keeps_less_deletes_nothing_from_the_others(tmp_path: Path) -> None:
    async with homes(tmp_path, "mac", "pi") as (mac, pi):
        # Arrange
        month = timedelta(days=30)
        mac.journal.add(NOW - month, "Is the garden wet?", "Yes.", tainted=False)
        await until(lambda: len(pi.journal.since(NOW - 2 * month)) == 1)

        # Act
        pi.journal.purge(NOW - timedelta(days=7))
        pi.journal.add(NOW, "Is it still?", "No.", tainted=False)
        await until(lambda: len(mac.journal.since(NOW - 2 * month)) == 2)

        # Assert
        assert [entry.said for entry in pi.journal.since(NOW - 2 * month)] == ["Is it still?"]


async def test_deleted_words_are_gone_from_every_disk(tmp_path: Path) -> None:
    async with homes(tmp_path, "mac", "pi") as (mac, pi):
        # Arrange
        space = str(mac.notebook.edit({"kind": "space", "title": "House"})["id"])
        roof = {"kind": "document", "title": "Roof", "container": space, "body": "zanzibar"}
        ref = str(mac.notebook.edit(roof)["id"])
        mac.journal.add(NOW, "Is it timbuktu?", "Yes.", tainted=False)
        await until(lambda: bool(pi.notebook.find(query="zanzibar")["entries"]))
        await until(lambda: bool(pi.journal.search("timbuktu")))

        # Act
        mac.notebook.remove(ref)
        mac.journal.clear()
        await until(
            lambda: not pi.journal.since(NOW) and not pi.notebook.find("document")["entries"]
        )
        await until(lambda: words_on_disk(pi, b"zanzibar", b"timbuktu") == [])

        # Assert
        assert words_on_disk(pi, b"zanzibar", b"timbuktu") == []


async def test_deleted_words_go_also_when_something_was_reading_them(tmp_path: Path) -> None:
    async with homes(tmp_path, "mac", "pi") as (mac, pi):
        # Arrange
        mac.journal.add(NOW, "Is it timbuktu?", "Yes.", tainted=False)
        await until(lambda: bool(pi.journal.search("timbuktu")))
        readers = [
            sqlite3.connect(home.settings.journal_path, isolation_level=None) for home in (mac, pi)
        ]
        for reader in readers:
            reader.execute("BEGIN")
            reader.execute("SELECT count(*) FROM sqlite_master").fetchall()
        mac.journal.clear()
        await until(lambda: not pi.journal.since(NOW))
        kept = [bool(words_on_disk(home, b"timbuktu")) for home in (mac, pi)]

        # Act
        for reader in readers:
            reader.close()
        await until(lambda: words_on_disk(mac, b"timbuktu") == [])
        await until(lambda: words_on_disk(pi, b"timbuktu") == [])

    # Assert
    assert kept == [True, True]


def words_on_disk(home: Home, *words: bytes) -> list[str]:
    """The files of the notebook and the journal that still hold one of them."""
    paths = (home.settings.workspace_path, home.settings.journal_path)
    files = [file for path in paths for file in path.parent.glob(f"{path.name}*")]
    return [file.name for file in files if any(word in file.read_bytes() for word in words)]


async def test_who_has_read_a_deletion_is_known_after_a_restart(tmp_path: Path) -> None:
    async with homes(tmp_path, "mac", "pi", "desk") as (mac, pi, desk):
        # Arrange
        mac.journal.add(NOW, "Is the garden wet?", "Yes.", tainted=False)
        await until(lambda: len(pi.journal.since(NOW)) == len(desk.journal.since(NOW)) == 1)
        await desk.go_away()
        mac.journal.clear()
        mac.sync.cleared("journal")
        await until(lambda: mac.sync.still_have("journal") == ["desk"])

        # Act
        await mac.sync.close()
        mac.sync = mac.new_sync()
        await mac.sync.start()

        # Assert
        assert mac.sync.still_have("journal") == ["desk"]


def shared_rulebook(home: Home) -> str:
    """What Groot has taken in of the file."""
    with closing(sqlite3.connect(home.settings.sync_path)) as conn:
        row = conn.execute("SELECT value FROM shared WHERE kind = 'rulebook'").fetchone()
    return str(row[0]) if row else ""


async def test_a_file_edited_offline_keeps_the_time_of_the_edit(tmp_path: Path) -> None:
    async with homes(tmp_path, "mac", "pi") as (mac, pi):
        # Arrange: what the mac edits while nobody is there is older than what the pi does.
        await pi.go_away()
        mac.network.later(minutes=5)
        rulebook = mac.settings.rulebook_path
        rulebook.write_text("# older")
        await until(lambda: shared_rulebook(mac) == "# older")
        await asyncio.sleep(0.02)
        pi.settings.rulebook_path.write_text("# newer")
        await until(lambda: shared_rulebook(pi) == "# newer")

        # Act
        pi.network.away.clear()
        await pi.meet()
        await mac.meet()

        # Assert
        await until(lambda: rulebook.read_text() == "# newer")
        assert pi.settings.rulebook_path.read_text() == "# newer"


async def test_a_clock_set_back_does_not_stop_the_asking(tmp_path: Path) -> None:
    async with homes(tmp_path, "mac", "pi") as (mac, pi):
        # Arrange: what the pi says about its news is lost.
        mac.network.later(hours=-1)
        mac.network.apart.append({await mac.sync.id(), await pi.sync.id()})
        pi.add("Buy milk")
        await until(lambda: mac.network.asking == 0)
        await asyncio.sleep(0.05)
        mac.network.apart.clear()

        # Act
        await pi.meet()

        # Assert
        await until(lambda: mac.todo() == ["Buy milk"])
