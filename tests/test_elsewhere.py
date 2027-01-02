"""Tools of a server that runs on another of the user's devices (tools/hub.py, core/work.py)."""

import sys
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import datetime, timedelta
from pathlib import Path

import pytest
from mcp import StdioServerParameters
from mcp.server.mcpserver import MCPServer

from groot.core.actions import ActionError, ActionExecutor
from groot.core.work import Work
from groot.domain.devices import Message
from groot.domain.permissions import PermissionLevel
from groot.errors import DeviceError, ToolError
from groot.storage.actions import ActionStatus, ActionStore, PendingAction
from groot.storage.database import connect
from groot.tools.connect import ClientTarget
from groot.tools.hub import ADDED_RESULT_LIMIT, WHOLE_RESULT_LIMIT, RegisteredTool, ToolHub
from groot.tools.known import KnownTools
from groot.tools.registry import ServerSpec
from tests.conftest import IST
from tests.fake_network import until
from tests.homes import Home, homes

pytestmark = pytest.mark.anyio

READ, WRITE = PermissionLevel.READ, PermissionLevel.IRREVERSIBLE_WRITE
SPEC = ServerSpec(
    name="jira",
    command="jira-mcp",
    permission=WRITE,
    tool_permissions={"search": READ},
    untrusted_content=True,
    added=True,
)
OWN = ServerSpec(name="desk", command="x", permission=READ)
# What fails to start: its command ends at once.
BROKEN = StdioServerParameters(command=sys.executable, args=["-c", "raise SystemExit(1)"])
TTL = timedelta(minutes=30)


def now() -> datetime:
    return datetime.now(IST)


def jira(did: list[str]) -> MCPServer:
    server = MCPServer("jira")

    @server.tool()
    def search(query: str) -> str:
        """Find tickets."""
        did.append(f"search {query}")
        return f"OPS-7 for {query}"

    @server.tool()
    def comment(key: str, text: str) -> str:
        """Comment on a ticket."""
        did.append(f"comment {key} {text}")
        return f"commented on {key}"

    return server


class Place:
    """A device with its tools, and what was done on it."""

    def __init__(self, home: Home, hub: ToolHub, known: KnownTools, did: list[str]) -> None:
        self.home = home
        self.hub = hub
        self.known = known
        self.did = did
        self.restarts = 0
        self.store = ActionStore(connect(home.settings.db_path), device=home.devices.here)
        self.work = self.start_again()
        self.actions = ActionExecutor(hub, self.store, ttl=TTL, devices=home.devices)

    def start_again(self) -> Work:
        """What it did for the others is forgotten, but for what is on the disk."""
        self.work = Work(
            self.home.devices,
            self.hub,
            self.store,
            self.known,
            fetch=self.home.sync.fetch,
            restart=self._restart,
        )
        return self.work

    def _restart(self) -> None:
        self.restarts += 1

    def tool(self, name: str) -> RegisteredTool:
        tool = self.hub.get(name)
        assert tool is not None
        return tool

    def propose(self, text: str = "Done", *, tool: str = "jira__comment") -> PendingAction:
        return self.store.propose(
            request_id="r1",
            tool=tool,
            arguments={"key": "OPS-7", "text": text},
            permission=WRITE,
            tainted=False,
            now=now(),
        )

    def status(self, action: PendingAction) -> ActionStatus | None:
        found = self.store.get(action.id)
        return found.status if found else None


def asked_for(action: PendingAction) -> Message:
    """What a device sends to have a comment made that the user said yes to."""
    return {
        "ask": "call",
        "server": "jira",
        "tool": "comment",
        "level": WRITE.value,
        "arguments": action.arguments,
        "action": action.id,
    }


@asynccontextmanager
async def places(
    folder: Path, spec: ServerSpec = SPEC, *, works_on: tuple[str, ...] = ("mac",)
) -> AsyncIterator[dict[str, Place]]:
    """A Mac, a Pi and an office Mac; the server starts only on those in `works_on`."""
    async with homes(folder, "mac", "pi", "office") as found:
        did: dict[str, list[str]] = {home.name: [] for home in found}
        known = {home.name: KnownTools(home.settings.known_tools_path) for home in found}
        teacher = ToolHub([(spec.model_copy(update={"only_on": ""}), jira([]))])
        async with teacher:
            for home in found:
                if home.name not in works_on or spec.only_on not in ("", home.devices.here):
                    known[home.name].learn(spec.name, "mac-data", teacher.describe(spec.name))
        servers: dict[str, list[tuple[ServerSpec, ClientTarget]]] = {
            home.name: [(spec, jira(did[home.name]) if home.name in works_on else BROKEN)]
            for home in found
        }
        hubs = {
            home.name: ToolHub(servers[home.name], here=home.devices.here, known=known[home.name])
            for home in found
        }
        async with hubs["mac"], hubs["pi"], hubs["office"]:
            there = {
                home.name: Place(home, hubs[home.name], known[home.name], did[home.name])
                for home in found
            }
            for _ in range(2):
                for home in found:
                    await home.meet()
            yield there
            for place in there.values():
                await place.work.close()


# The hub


async def test_a_server_that_does_not_start_here_keeps_its_tools(tmp_path: Path) -> None:
    # Arrange
    async with places(tmp_path) as at:
        # Act
        here, there = at["pi"].hub, at["mac"].hub

        # Assert
        assert here.specs() == there.specs()
        assert here.problems == {}
        assert [tool.away for tool in here.registered()] == [True, True]
        assert [tool.away for tool in there.registered()] == [False, False]


async def test_its_levels_are_the_ones_the_user_set_here(tmp_path: Path) -> None:
    # Arrange
    async with places(tmp_path) as at:
        # Act
        levels = {tool.tool_name: tool.permission for tool in at["pi"].hub.registered()}

    # Assert
    assert levels == {"search": READ, "comment": WRITE}


async def test_a_server_for_one_device_is_not_started_on_another(tmp_path: Path) -> None:
    # Arrange
    spec = SPEC.model_copy(update={"only_on": "mac-data"})

    # Act
    async with places(tmp_path, spec, works_on=("mac", "pi")) as at:
        ran = await at["pi"].hub.call(at["pi"].tool("jira__search"), {"query": "login"})

        # Assert
        assert not at["pi"].hub.works("jira")
        assert at["mac"].hub.works("jira")
    assert ran.is_error is False


async def test_without_another_device_its_tools_are_not_there(tmp_path: Path) -> None:
    # Arrange
    spec = SPEC.model_copy(update={"only_on": "mac-data"})

    # Act
    async with ToolHub([(SPEC, BROKEN), (OWN, jira([]))]) as hub:
        names = {tool.server.name for tool in hub.registered()}
        problems = set(hub.problems)
    async with ToolHub([(spec, jira([]))], here="pi-data") as other:
        elsewhere = (other.registered(), other.problems)

    # Assert
    assert (names, problems) == ({"desk"}, {"jira"})
    assert elsewhere == ([], {})


# Handing over


async def test_a_call_runs_on_the_device_that_has_the_server(tmp_path: Path) -> None:
    # Arrange
    async with places(tmp_path) as at:
        pi = at["pi"]

        # Act
        result = await pi.hub.call(pi.tool("jira__search"), {"query": "login"})

    # Assert
    assert (result.content, result.is_error) == ("OPS-7 for login", False)
    assert (at["mac"].did, pi.did) == (["search login"], [])


async def test_a_long_result_is_cut_here_too(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Arrange: the other device doesn't, whatever the reason.
    async with places(tmp_path) as at:
        pi = at["pi"]
        monkeypatch.setitem(at["mac"].home.devices.answers, "call", _too_much)

        # Act
        result = await pi.hub.call(pi.tool("jira__search"), {"query": "login"})
        with pytest.raises(ToolError, match="too much"):
            await pi.hub.call(pi.tool("jira__search"), {"query": "login"}, whole=True)

    # Assert
    assert len(result.content) < ADDED_RESULT_LIMIT + 50
    assert result.content.endswith("[result cut short]")


async def _too_much(device: str, message: Message) -> Message:
    return {"content": "x" * (WHOLE_RESULT_LIMIT + 1), "is_error": False}


async def test_of_several_the_first_in_the_users_order_does_it(tmp_path: Path) -> None:
    # Arrange
    async with places(tmp_path, works_on=("mac", "office")) as at:
        pi = at["pi"]
        pi.home.devices.set_order(["office-data", "mac-data", "pi-data"])

        # Act
        await pi.hub.call(pi.tool("jira__search"), {"query": "login"})

    # Assert
    assert (at["office"].did, at["mac"].did) == (["search login"], [])


async def test_a_device_that_takes_no_work_is_left_alone(tmp_path: Path) -> None:
    # Arrange
    async with places(tmp_path) as at:
        pi, mac = at["pi"], at["mac"]
        mac.home.devices.takes_work = False
        asked = {"ask": "call", "server": "jira", "tool": "search", "level": "read"}

        # Act
        reply = await pi.home.devices.ask(
            await mac.home.sync.id(), asked | {"arguments": {"query": "x"}}, wait=1
        )
        await mac.home.meet()
        with pytest.raises(ToolError, match="none of your other devices"):
            await pi.hub.call(pi.tool("jira__search"), {"query": "login"})

    # Assert
    assert "refused" in reply
    assert mac.did == []


async def test_when_it_is_away_the_model_hears_which_device_is_needed(tmp_path: Path) -> None:
    # Arrange
    async with places(tmp_path) as at:
        pi = at["pi"]
        await at["mac"].home.go_away()
        pi.home.network.later(seconds=60)

        # Act & Assert
        with pytest.raises(ToolError, match="only “mac” can do that, and it isn't there"):
            await pi.hub.call(pi.tool("jira__search"), {"query": "login"})


async def test_a_look_goes_to_the_next_device_when_one_is_silent(tmp_path: Path) -> None:
    # Arrange
    async with places(tmp_path, works_on=("mac", "office")) as at:
        pi = at["pi"]
        pi.home.devices.set_order(["mac-data", "office-data", "pi-data"])
        await at["mac"].home.go_away()

        # Act
        result = await pi.hub.call(pi.tool("jira__search"), {"query": "login"})

    # Assert
    assert result.is_error is False
    assert at["office"].did == ["search login"]


# Changes


async def test_a_confirmed_change_runs_there_once(tmp_path: Path) -> None:
    # Arrange
    async with places(tmp_path) as at:
        pi = at["pi"]
        action = pi.propose()

        # Act
        result = await pi.actions.confirm(action.id, now())

    # Assert
    assert (result.status, result.output) == (ActionStatus.EXECUTED, "commented on OPS-7")
    assert (at["mac"].did, pi.did) == (["comment OPS-7 Done"], [])


async def test_a_change_nobody_confirmed_is_refused_on_both_sides(tmp_path: Path) -> None:
    # Arrange
    async with places(tmp_path) as at:
        pi, mac = at["pi"], at["mac"]
        waiting = pi.propose()
        device = await mac.home.sync.id()

        # Act
        without = await pi.home.devices.ask(device, asked_for(waiting) | {"action": ""}, wait=1)
        unanswered = await pi.home.devices.ask(device, asked_for(waiting), wait=1)
        with pytest.raises(ToolError, match="yes"):
            await pi.hub.call(pi.tool("jira__comment"), waiting.arguments)
        line = pi.home.network.lines[await pi.home.sync.id()]
        calls = [message for _, message in line.asked if message.get("ask") == "call"]

    # Assert
    assert "refused" in without
    assert "refused" in unanswered
    # The one the hub was asked for never left.
    assert len(calls) == 2
    assert mac.did == []


async def test_it_runs_only_what_the_proposal_holds(tmp_path: Path) -> None:
    # Arrange
    async with places(tmp_path) as at:
        pi, mac = at["pi"], at["mac"]
        action = pi.propose()
        pi.store.decide(action.id, ActionStatus.EXECUTING, now())
        asked = asked_for(action) | {"arguments": action.arguments | {"text": "Something else"}}

        # Act
        reply = await pi.home.devices.ask(await mac.home.sync.id(), asked, wait=1)

    # Assert
    assert "refused" in reply
    assert mac.did == []


async def test_asked_twice_for_one_yes_it_runs_once(tmp_path: Path) -> None:
    # Arrange
    async with places(tmp_path) as at:
        pi, mac = at["pi"], at["mac"]
        action = pi.propose()
        pi.store.decide(action.id, ActionStatus.EXECUTING, now())
        asked = asked_for(action)
        device = await mac.home.sync.id()

        # Act
        first = await pi.home.devices.ask(device, asked, wait=1)
        again = await pi.home.devices.ask(device, asked, wait=1)

    # Assert
    assert first == again
    assert mac.did == ["comment OPS-7 Done"]


async def test_a_yes_counts_only_for_the_tool_it_was_about(tmp_path: Path) -> None:
    # Arrange
    async with places(tmp_path) as at:
        pi, mac = at["pi"], at["mac"]
        action = pi.propose(tool="jira__close")
        pi.store.decide(action.id, ActionStatus.EXECUTING, now())

        # Act
        reply = await pi.home.devices.ask(await mac.home.sync.id(), asked_for(action), wait=1)

    # Assert
    assert "refused" in reply
    assert mac.did == []


async def test_a_yes_counts_only_from_the_device_it_was_proposed_on(tmp_path: Path) -> None:
    # Arrange
    async with places(tmp_path) as at:
        pi, mac, office = at["pi"], at["mac"], at["office"]
        action = pi.propose()
        pi.store.decide(action.id, ActionStatus.EXECUTING, now())
        await mac.home.sync.fetch(await pi.home.sync.id())

        # Act
        reply = await office.home.devices.ask(await mac.home.sync.id(), asked_for(action), wait=1)

    # Assert
    assert mac.status(action) is ActionStatus.EXECUTING
    assert "refused" in reply
    assert mac.did == []


async def test_what_was_begun_before_a_restart_is_not_done_again(tmp_path: Path) -> None:
    # Arrange
    async with places(tmp_path) as at:
        pi, mac = at["pi"], at["mac"]
        action = pi.propose()
        pi.store.decide(action.id, ActionStatus.EXECUTING, now())
        device = await mac.home.sync.id()
        await pi.home.devices.ask(device, asked_for(action), wait=1)
        await mac.work.close()
        mac.start_again()

        # Act
        with pytest.raises(DeviceError):
            await pi.home.devices.ask(device, asked_for(action), wait=1)

    # Assert
    assert mac.did == ["comment OPS-7 Done"]


async def test_one_from_a_device_that_is_away_needs_another_that_can(tmp_path: Path) -> None:
    # Arrange
    async with places(tmp_path) as at:
        pi, office = at["pi"], at["office"]
        action = pi.propose()
        await office.home.sync.fetch(await pi.home.sync.id())
        await pi.home.go_away()
        await at["mac"].home.go_away()
        office.home.network.later(seconds=60)

        # Act
        with pytest.raises(ActionError, match="only “pi” can do this"):
            await office.actions.confirm(action.id, now())

        # Assert
        assert office.status(action) is ActionStatus.PENDING


async def test_a_change_with_no_answer_is_never_given_to_another(tmp_path: Path) -> None:
    # Arrange
    async with places(tmp_path, works_on=("mac", "office")) as at:
        pi = at["pi"]
        pi.home.devices.set_order(["mac-data", "office-data", "pi-data"])
        action = pi.propose()
        await at["mac"].home.go_away()

        # Act
        result = await pi.actions.confirm(action.id, now())

    # Assert
    assert result.status is ActionStatus.FAILED
    assert "may have" in result.output
    assert at["office"].did == []


async def test_a_yes_waits_while_the_device_it_needs_is_away(tmp_path: Path) -> None:
    # Arrange
    async with places(tmp_path) as at:
        pi = at["pi"]
        action = pi.propose()
        await at["mac"].home.go_away()
        pi.home.network.later(seconds=60)

        # Act
        with pytest.raises(ActionError, match="only “mac” can do that"):
            await pi.actions.confirm(action.id, now())

        # Assert
        assert pi.status(action) is ActionStatus.PENDING


# What is never handed over


@pytest.mark.parametrize(
    ("server", "tool", "level"),
    [
        ("desk", "search", "read"),
        ("jira", "comment", "read"),
        ("jira", "search", WRITE.value),
        ("jira", "nothing", "read"),
        ("computer", "click", "local_control"),
    ],
)
async def test_a_device_does_only_what_may_be_handed_over(
    tmp_path: Path, server: str, tool: str, level: str
) -> None:
    # Arrange
    did: list[str] = []
    async with (
        homes(tmp_path, "mac", "pi") as (mac, pi),
        ToolHub([(SPEC, jira(did)), (OWN, jira(did))]) as hub,
    ):
        store = ActionStore(connect(mac.settings.db_path), device=mac.devices.here)
        known = KnownTools(mac.settings.known_tools_path)
        Work(mac.devices, hub, store, known, fetch=mac.sync.fetch, restart=lambda: None)
        asked = {"ask": "call", "server": server, "tool": tool, "level": level}

        # Act
        reply = await pi.devices.ask(
            await mac.sync.id(), asked | {"arguments": {"query": "x"}}, wait=1
        )

    # Assert
    assert "refused" in reply
    assert did == []


# Learning what a server elsewhere can do


async def test_a_server_that_only_works_elsewhere_is_learned_once(tmp_path: Path) -> None:
    # Arrange
    async with places(tmp_path, works_on=("mac", "pi")) as at, ToolHub([(SPEC, BROKEN)]) as hub:
        office = at["office"].home
        known = KnownTools(tmp_path / "new.json")
        restarts: list[str] = []
        work = Work(
            office.devices,
            hub,
            at["office"].store,
            known,
            fetch=office.sync.fetch,
            restart=lambda: restarts.append("again"),
        )

        # Act
        await office.meet()
        await until(lambda: bool(restarts))
        await office.meet()
        await work.close()

    # Assert
    learned = known.of("jira")
    assert learned is not None
    assert [tool.name for tool in learned.tools] == ["comment", "search"]
    assert restarts == ["again"]


async def test_nothing_is_learned_of_a_server_the_user_does_not_have(tmp_path: Path) -> None:
    # Arrange
    async with places(tmp_path) as at:
        pi = at["pi"].home

        # Act & Assert
        with pytest.raises(DeviceError):
            await pi.devices.ask(
                await at["mac"].home.sync.id(), {"ask": "tools", "server": "desk"}, wait=1
            )


async def test_what_was_learned_is_kept_for_its_owner_only(tmp_path: Path) -> None:
    # Arrange
    path = tmp_path / "known-tools.json"

    # Act
    async with ToolHub([(SPEC, jira([]))]) as hub:
        KnownTools(path).learn("jira", "mac-data", hub.describe("jira"))

    # Assert
    kept = KnownTools(path).of("jira")
    assert kept is not None
    assert kept.device == "mac-data"
    assert path.stat().st_mode & 0o777 == 0o600


async def test_a_tool_whose_device_is_only_away_comes_back(tmp_path: Path) -> None:
    async with places(tmp_path) as at:
        # Arrange
        mac, pi = at["mac"], at["pi"]
        there = pi.hub.comes_back("jira__search")

        # Act
        await mac.home.go_away()
        pi.home.network.later(seconds=60)
        away = pi.hub.comes_back("jira__search")
        await pi.home.devices.remove(await mac.home.devices.id())
        gone = pi.hub.comes_back("jira__search")

        # Assert
        assert (there, away, gone) == (False, True, False)
        assert not pi.hub.comes_back("no__such_tool")
