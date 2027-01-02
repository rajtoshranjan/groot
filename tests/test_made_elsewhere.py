"""Made tools whose folder is on another of the user's devices (agent/made.py, core/work.py)."""

import json
from collections.abc import AsyncIterator
from contextlib import AsyncExitStack, asynccontextmanager
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from groot.agent.loop import AgentLoop
from groot.agent.made import MadeTools
from groot.bootstrap import made_tools, open_sandbox
from groot.core.jobs.base import JobResult
from groot.core.jobs.made_tools import AT_ONCE, MadeToolsJob
from groot.core.toolbox import Toolbox
from groot.core.work import Work
from groot.domain.made import RUN_MADE_TOOL
from groot.errors import ToolError
from groot.servers.toolbox.gate import Gate
from groot.servers.toolbox.store import ToolboxStore
from groot.storage.actions import ActionStore
from groot.storage.database import connect
from groot.storage.writes import WriteLog
from groot.tools.hub import ToolHub
from groot.tools.known import KnownTools
from tests.conftest import IST, ScriptedProvider, shipped_spec, text_turn, tool_turn, toolbox_server
from tests.homes import Home, homes
from tests.test_jobs import RecordingNotifier
from tests.test_made_tools import board

pytestmark = pytest.mark.anyio


async def _nothing() -> None:
    return None


def now() -> datetime:
    return datetime.now(IST)


class Desk:
    """A device with a toolbox, whose tools are the same on both, and folders of its own."""

    def __init__(
        self, home: Home, hub: ToolHub, made: MadeTools, documents: Path, store: ToolboxStore
    ) -> None:
        self.home = home
        self.hub = hub
        self.documents = documents
        self.store = store
        self.actions = ActionStore(connect(home.settings.db_path), device=home.devices.here)
        self.provider = ScriptedProvider(home.settings, [])
        self.agent = AgentLoop(
            self.provider,
            hub,
            self.actions,
            writes=WriteLog(connect(None)),
            max_rounds=4,
            made=made,
        )
        self.work = Work(
            home.devices,
            hub,
            self.actions,
            KnownTools(home.settings.known_tools_path),
            fetch=home.sync.fetch,
            restart=lambda: None,
            run_made=self.agent.run_made,
        )
        self.notifier = RecordingNotifier()

    async def keep(self, name: str, script: str, **fields: object) -> str:
        """The user said yes to a tool that reads this device's documents."""
        (self.documents / "a.txt").write_text(f"on {self.home.name}")
        plan: dict[str, object] = {
            "name": name,
            "purpose": "Reads.",
            "script": script,
            "parameters": [],
            "sites": [],
            "folders": [str(self.documents)],
            "uses": [],
            "changes": False,
            "first_run": {},
        }
        tool = self.hub.lookup("toolbox__save_tool_with_access")
        assert tool is not None
        saved = await self.hub.call(tool, plan | fields)
        assert not saved.is_error, saved.content
        return str(json.loads(saved.content)["id"])

    async def reads(self, name: str = "reader") -> str:
        script = (
            f"async def main():\n    return (await read_file('{self.documents}/a.txt'))['text']"
        )
        return await self.keep(name, script)

    async def every_minute(self, name: str) -> None:
        await self.hub.call_user_json(
            "toolbox__schedule_tool",
            {
                "name": name,
                "title": name,
                "at": now().replace(tzinfo=None).isoformat(timespec="seconds"),
                "repeat": "daily",
            },
        )

    async def look(self) -> JobResult:
        """A minute of the timers."""
        job = MadeToolsJob(
            hub=self.hub,
            agent=self.agent,
            provider=self.provider,
            notifier=self.notifier,
            quiet_hours=None,
        )
        return await job.run(now())


@asynccontextmanager
async def desks(folder: Path) -> AsyncIterator[tuple[Desk, Desk]]:
    async with homes(folder, "mac", "pi") as found, AsyncExitStack() as stack:
        ready: list[Desk] = []
        for home in found:
            documents = home.settings.data_dir / "home" / "Documents"
            documents.mkdir(parents=True)
            store = ToolboxStore(folder / "toolbox.db", device=home.devices.here)
            gate = Gate(data_dir=folder / "private", home=documents.parent)
            hub = await stack.enter_async_context(
                ToolHub(
                    [
                        (shipped_spec("toolbox"), toolbox_server(home.settings, store, gate)),
                        board(),
                    ]
                )
            )
            sandbox = await stack.enter_async_context(open_sandbox(home.settings, hub))
            made = await made_tools(
                home.settings, hub, sandbox, lambda: ScriptedProvider(found[0].settings, [])
            )
            assert made is not None
            desk = Desk(home, hub, made, documents, store)
            stack.push_async_callback(desk.work.close)
            ready.append(desk)
        yield ready[0], ready[1]


async def run(desk: Desk, tool_id: str, **how: Any) -> str:
    ran, _ = await desk.agent.run_made(tool_id, {}, now=now(), request_id="r1", **how)
    return ran.outcome.content


async def test_it_runs_on_the_device_whose_folder_it_is(tmp_path: Path) -> None:
    # Arrange
    async with desks(tmp_path) as (mac, pi):
        tool_id = await mac.reads()

        # Act
        there, here = await run(pi, tool_id), await run(mac, tool_id)

    # Assert
    assert (there, here) == ("on mac", "on mac")


async def test_the_same_folder_on_another_device_is_not_approved(tmp_path: Path) -> None:
    # Arrange
    async with desks(tmp_path) as (mac, pi):
        tool_id = await mac.reads()
        gate = pi.hub.lookup("toolbox__read_file")
        assert gate is not None

        # Act
        read = await pi.hub.call(gate, {"tool_id": tool_id, "path": str(mac.documents / "a.txt")})

    # Assert
    assert read.is_error
    assert "another of the user's devices" in read.content


async def test_what_it_read_makes_the_conversation_careful(tmp_path: Path) -> None:
    # Arrange
    async with desks(tmp_path) as (mac, pi):
        await mac.reads()
        await pi.agent.made_changed()
        pi.provider.turns = [
            tool_turn((RUN_MADE_TOOL, {"name": "reader"})),
            text_turn("Done"),
        ]
        conversation = pi.agent.start("")

        # Act
        await pi.agent.run("Read it", conversation, now=now(), request_id="r1")

    # Assert
    assert pi.provider.outcomes[-1].content == "on mac"
    assert conversation.state.read_untrusted


async def test_there_it_only_reads_since_nobody_can_say_yes(tmp_path: Path) -> None:
    # Arrange
    async with desks(tmp_path) as (mac, pi):
        script = "async def main():\n    return await board__post(text='hello')"
        tool_id = await mac.keep("poster", script, uses=["board__post"], changes=True)

        # Act
        said = await run(pi, tool_id)

    # Assert
    assert "Nobody is there" in said or "nobody" in said.lower()
    assert mac.actions.pending() == []


async def test_a_value_comes_back_as_it_was(tmp_path: Path) -> None:
    # Arrange
    async with desks(tmp_path) as (mac, pi):
        tool_id = await mac.keep("counts", "async def main():\n    return {'a': [1, 2.5, None]}")

        # Act
        ran, _ = await pi.agent.run_made(tool_id, {}, now=now(), request_id="r1")

    # Assert
    assert ran.value == {"a": [1, 2.5, None]}


async def test_while_that_device_is_away_the_model_hears_which(tmp_path: Path) -> None:
    # Arrange
    async with desks(tmp_path) as (mac, pi):
        tool_id = await mac.reads()
        await mac.home.go_away()
        pi.home.network.later(seconds=60)

        # Act & Assert
        with pytest.raises(ToolError, match="“mac”"):
            await run(pi, tool_id)


async def test_a_timer_waits_for_its_device_and_holds_up_no_other(tmp_path: Path) -> None:
    # Arrange
    async with desks(tmp_path) as (mac, pi):
        for number in range(AT_ONCE):
            await mac.reads(f"away_{number}")
            await mac.every_minute(f"away_{number}")
        await pi.reads("here")
        await pi.every_minute("here")
        await mac.home.go_away()
        pi.home.network.later(seconds=60)

        # Act
        await pi.look()

    # Assert
    assert pi.notifier.sent == [("here", "on pi")]
    assert [timer.failures for timer in pi.store.timers()] == [0] * (AT_ONCE + 1)


async def test_a_timer_runs_it_on_its_device(tmp_path: Path) -> None:
    # Arrange
    async with desks(tmp_path) as (mac, pi):
        await mac.reads()
        await mac.every_minute("reader")

        # Act
        await pi.look()

    # Assert
    assert pi.notifier.sent == [("reader", "on mac")]


async def test_a_device_runs_for_others_only_what_reads_its_own_folders(tmp_path: Path) -> None:
    # Arrange
    async with desks(tmp_path) as (mac, pi):
        tool_id = await pi.reads()

        # Act
        reply = await pi.home.devices.ask(
            await mac.home.sync.id(), {"ask": "made", "tool": tool_id, "arguments": {}}, wait=5
        )

    # Assert
    assert "refused" in reply


async def test_it_is_changed_only_where_its_folder_is(tmp_path: Path) -> None:
    # Arrange
    async with desks(tmp_path) as (mac, pi):
        tool_id = await mac.reads()
        plan = {
            "name": "reader",
            "purpose": "Reads more.",
            "script": "async def main():\n    return 1",
            "folders": [str(pi.documents)],
        }

        # Act & Assert
        with pytest.raises(ToolError, match="another of the user's devices"):
            await pi.hub.call_internal_json(
                "toolbox__check_tool", {"plan": plan, "change": True, "tool_id": tool_id}
            )


async def test_the_user_sees_on_which_device_a_tools_folder_is(tmp_path: Path) -> None:
    # Arrange
    async with desks(tmp_path) as (mac, pi):
        await mac.reads()

        # Act
        listed = [
            (await Toolbox(desk.hub, _nothing, name_of=desk.home.devices.name_of).listing())
            for desk in (mac, pi)
        ]

    # Assert
    assert [listing["tools"][0]["folders_on"] for listing in listed] == ["", "mac"]


async def test_a_tool_from_before_there_were_others_is_this_devices(tmp_path: Path) -> None:
    # Arrange
    path = tmp_path / "toolbox.db"
    async with desks(tmp_path) as (mac, _):
        tool_id = await mac.reads()
    connection = ToolboxStore(path)
    kept = connection.get(tool_id)
    assert kept is not None
    connection.change(kept, kept.plan, now(), previous=None, folders_on="")

    # Act
    again = ToolboxStore(path, device="pi-data").get(tool_id)

    # Assert
    assert again is not None
    assert again.folders_on == "pi-data"


def test_only_tools_with_a_folder_belong_to_a_device(tmp_path: Path) -> None:
    # Arrange
    from groot.domain.made import plan_from

    store = ToolboxStore(None, device="mac-data")
    plan = plan_from(
        {"name": "dice", "purpose": "Rolls.", "script": "async def main():\n    return 4"}
    )

    # Act
    tool = store.add(plan, now() - timedelta(days=1))

    # Assert
    assert tool.folders_on == ""


async def test_a_timer_waits_for_the_device_with_the_server_it_uses(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Arrange
    async with desks(tmp_path) as (_, pi):
        script = "async def main():\n    return await board__post(text='hello')"
        await pi.keep("uses_board", script, folders=[], uses=["board__post"])
        await pi.every_minute("uses_board")
        monkeypatch.setattr(pi.hub, "comes_back", lambda name: name == "board__post")

        # Act
        looks = [await pi.look() for _ in range(3)]

        # Assert
        assert [look.summary for look in looks] == ["Nothing due."] * 3
        assert [timer.failures for timer in pi.store.timers()] == [0]
        assert pi.notifier.sent == []
