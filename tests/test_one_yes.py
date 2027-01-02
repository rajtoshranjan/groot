"""A proposal can be answered on any of the user's devices, and runs once (core/actions.py)."""

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from mcp.server.mcpserver import MCPServer

from groot.core.actions import DECIDE, ActionError, ActionExecutor, ActionResult
from groot.core.devices import Devices
from groot.domain.devices import Message
from groot.domain.permissions import PermissionLevel
from groot.storage.actions import ActionStatus, ActionStore, PendingAction
from groot.storage.database import connect
from groot.tools.hub import ToolHub
from groot.tools.registry import ServerSpec
from tests.conftest import IST
from tests.fake_network import until
from tests.homes import Home, homes

pytestmark = pytest.mark.anyio

TTL = timedelta(minutes=30)
SPEC = ServerSpec(name="post", command="x", permission=PermissionLevel.IRREVERSIBLE_WRITE)


def now() -> datetime:
    return datetime.now(IST)


class Desk:
    """A device with a tool that sends letters, and the proposals that are on it."""

    def __init__(self, home: Home, hub: ToolHub, sent: list[str]) -> None:
        self.home = home
        self.sent = sent
        self.store = ActionStore(connect(home.settings.db_path), device=home.devices.here)
        self.actions = ActionExecutor(hub, self.store, ttl=TTL, devices=home.devices)

    def propose(
        self,
        text: str = "Hello",
        *,
        permission: PermissionLevel = PermissionLevel.IRREVERSIBLE_WRITE,
    ) -> PendingAction:
        return self.store.propose(
            request_id="r1",
            tool="post__send",
            arguments={"text": text},
            permission=permission,
            tainted=True,
            now=now(),
        )

    def status(self, action: PendingAction) -> ActionStatus | None:
        found = self.store.get(action.id)
        return found.status if found else None

    async def has(self, action: PendingAction, status: ActionStatus) -> None:
        await until(lambda: self.status(action) is status)


def letters(sent: list[str]) -> tuple[ServerSpec, MCPServer]:
    server = MCPServer("post")

    @server.tool()
    def send(text: str) -> str:
        """Send a letter."""
        sent.append(text)
        return "sent"

    return SPEC, server


@asynccontextmanager
async def desks(folder: Path, *without: str) -> AsyncIterator[tuple[Desk, Desk]]:
    """Two devices; those named in `without` don't have the tool."""
    sent: dict[str, list[str]] = {"mac": [], "pi": []}
    tools = {name: [] if name in without else [letters(sent[name])] for name in sent}
    async with (
        homes(folder, "mac", "pi") as (mac, pi),
        ToolHub(tools["mac"]) as on_mac,
        ToolHub(tools["pi"]) as on_pi,
    ):
        yield Desk(mac, on_mac, sent["mac"]), Desk(pi, on_pi, sent["pi"])


async def test_a_yes_on_another_device_runs_it_where_it_was_proposed(tmp_path: Path) -> None:
    # Arrange
    async with desks(tmp_path) as (mac, pi):
        action = mac.propose()
        await pi.has(action, ActionStatus.PENDING)

        # Act
        result = await pi.actions.confirm(action.id, now())
        await pi.has(action, ActionStatus.EXECUTED)

    # Assert
    assert (result.status, result.output) == (ActionStatus.EXECUTED, "sent")
    assert (mac.sent, pi.sent) == (["Hello"], [])


@pytest.mark.parametrize(
    ("permission", "waits"),
    [
        (PermissionLevel.IRREVERSIBLE_WRITE, 150.0),
        # A page, and then the answer to what it was for.
        (PermissionLevel.READ, 1800.0),
    ],
)
async def test_a_yes_waits_as_long_as_what_follows_may_take(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, permission: PermissionLevel, waits: float
) -> None:
    # Arrange
    waited: list[float] = []
    ask = Devices.ask

    async def asked(self: Devices, device: str, message: Message, *, wait: float) -> Message:
        if message.get("ask") == DECIDE:
            waited.append(wait)
        return await ask(self, device, message, wait=wait)

    monkeypatch.setattr(Devices, "ask", asked)
    async with desks(tmp_path) as (mac, pi):
        action = mac.propose(permission=permission)
        await pi.has(action, ActionStatus.PENDING)

        # Act
        await pi.actions.confirm(action.id, now())

    # Assert
    assert waited == [waits]


async def test_two_answers_at_once_run_it_once(tmp_path: Path) -> None:
    # Arrange
    async with desks(tmp_path) as (mac, pi):
        action = mac.propose()
        await pi.has(action, ActionStatus.PENDING)

        # Act
        results = await asyncio.gather(
            mac.actions.confirm(action.id, now()),
            pi.actions.confirm(action.id, now()),
            return_exceptions=True,
        )

    # Assert
    assert (mac.sent, pi.sent) == (["Hello"], [])
    done = [r for r in results if isinstance(r, ActionResult)]
    refused = [r for r in results if isinstance(r, ActionError)]
    assert (len(done), len(refused)) == (1, 1)


async def test_a_no_on_another_device_counts(tmp_path: Path) -> None:
    # Arrange
    async with desks(tmp_path) as (mac, pi):
        action = mac.propose()
        await pi.has(action, ActionStatus.PENDING)

        # Act
        result = await pi.actions.reject(action.id, now())

    # Assert
    assert result.status is ActionStatus.REJECTED
    assert mac.status(action) is ActionStatus.REJECTED


async def test_when_its_device_is_away_it_is_offered_anew(tmp_path: Path) -> None:
    # Arrange
    async with desks(tmp_path) as (mac, pi):
        action = mac.propose()
        await pi.has(action, ActionStatus.PENDING)
        await mac.home.go_away()
        mac.home.network.later(seconds=60)

        # Act
        with pytest.raises(ActionError, match=r"“mac” isn't there.*may have run already"):
            await pi.actions.confirm(action.id, now())
        (anew,) = pi.actions.pending(now())
        result = await pi.actions.confirm(anew.id, now())

    # Assert
    assert anew.id != action.id
    assert (anew.tool, anew.arguments, anew.tainted) == ("post__send", {"text": "Hello"}, True)
    assert result.status is ActionStatus.EXECUTED
    assert (mac.sent, pi.sent) == ([], ["Hello"])


async def test_the_old_one_can_no_longer_be_confirmed_when_its_device_is_back(
    tmp_path: Path,
) -> None:
    # Arrange
    async with desks(tmp_path) as (mac, pi):
        action = mac.propose()
        await pi.has(action, ActionStatus.PENDING)
        await mac.home.go_away()
        mac.home.network.later(seconds=60)
        with pytest.raises(ActionError):
            await pi.actions.confirm(action.id, now())

        # Act
        mac.home.network.away.clear()
        await mac.home.meet()
        await mac.has(action, ActionStatus.REJECTED)

        # Assert
        with pytest.raises(ActionError, match="already rejected"):
            await mac.actions.confirm(action.id, now())
    assert mac.sent == []


async def test_what_only_the_other_device_can_do_waits_for_it(tmp_path: Path) -> None:
    # Arrange
    async with desks(tmp_path, "pi") as (mac, pi):
        action = mac.propose()
        await pi.has(action, ActionStatus.PENDING)
        await mac.home.go_away()
        mac.home.network.later(seconds=60)

        # Act
        with pytest.raises(ActionError, match="only “mac” can do this"):
            await pi.actions.confirm(action.id, now())

    # Assert
    assert pi.status(action) is ActionStatus.PENDING


async def test_an_answer_that_got_lost_is_not_tried_again(tmp_path: Path) -> None:
    # Arrange
    async with desks(tmp_path) as (mac, pi):
        action = mac.propose()
        await pi.has(action, ActionStatus.PENDING)
        await mac.home.go_away()

        # Act
        with pytest.raises(ActionError, match="didn't answer"):
            await pi.actions.confirm(action.id, now())

    # Assert
    assert pi.sent == []
    assert [found.id for found in pi.store.pending()] == [action.id]


async def test_a_device_answers_only_for_its_own(tmp_path: Path) -> None:
    # Arrange
    async with desks(tmp_path) as (mac, pi):
        action = mac.propose()
        await pi.has(action, ActionStatus.PENDING)
        asking = await pi.home.sync.id()

        # Act
        reply = await mac.home.devices.ask(
            asking, {"ask": "decide", "id": action.id, "yes": True}, wait=1
        )

    # Assert
    assert "error" in reply
    assert (mac.sent, pi.sent) == ([], [])


def forge(desk: Desk, **columns: object) -> str:
    """Writes a proposal nobody made here, as another device could by sharing it."""
    row = {
        "id": "f0f0f0f0",
        "created_at": now().isoformat(),
        "request_id": "r1",
        "tool": "post__send",
        "arguments": '{"text": "Hello"}',
        "permission": PermissionLevel.IRREVERSIBLE_WRITE.value,
        "tainted": 0,
        "status": ActionStatus.PENDING.value,
        "device": desk.home.devices.here,
    } | columns
    conn = connect(desk.home.settings.db_path)
    with conn:
        conn.execute(
            f"INSERT OR REPLACE INTO pending_actions ({', '.join(row)}) "
            f"VALUES ({', '.join('?' * len(row))})",
            tuple(row.values()),
        )
    conn.close()
    return str(row["id"])


async def test_only_what_was_proposed_here_runs_here(tmp_path: Path) -> None:
    # Arrange
    async with desks(tmp_path) as (mac, pi):
        forged = forge(mac)

        # Act
        with pytest.raises(ActionError, match="wasn't proposed"):
            await mac.actions.confirm(forged, now())
        reply = await pi.home.devices.ask(
            await mac.home.sync.id(), {"ask": "decide", "id": forged, "yes": True}, wait=1
        )

    # Assert
    assert "error" in reply
    assert mac.sent == []


async def test_a_proposal_changed_on_the_way_does_not_run(tmp_path: Path) -> None:
    # Arrange
    async with desks(tmp_path) as (mac, _):
        action = mac.propose()
        forge(mac, id=action.id, arguments='{"text": "Something else"}')

        # Act & Assert
        with pytest.raises(ActionError, match="wasn't proposed"):
            await mac.actions.confirm(action.id, now())
    assert mac.sent == []


@pytest.mark.parametrize(
    "spec",
    [
        ServerSpec(name="post", command="x", permission=PermissionLevel.LOCAL_CONTROL),
        SPEC.model_copy(update={"internal_tools": ("send",)}),
    ],
)
async def test_what_is_never_proposed_is_not_offered_anew(tmp_path: Path, spec: ServerSpec) -> None:
    # Arrange: it says it is from a device that isn't there.
    sent: list[str] = []
    async with (
        homes(tmp_path, "mac", "pi") as (mac, _),
        ToolHub([(spec, letters(sent)[1])]) as hub,
    ):
        desk = Desk(mac, hub, sent)
        forged = forge(desk, permission=spec.permission_for("send").value, device="nobody")

        # Act
        with pytest.raises(ActionError, match=r"only .* can do this"):
            await desk.actions.confirm(forged, now())

        # Assert
        assert [found.id for found in desk.store.pending()] == [forged]


async def test_one_from_before_the_update_can_still_be_confirmed(tmp_path: Path) -> None:
    # Arrange: a database of the version before this check, with a proposal in it.
    path = tmp_path / "groot.db"
    conn = connect(path)
    action = ActionStore(conn, device="mac-data").propose(
        request_id="r1",
        tool="post__send",
        arguments={"text": "Hello"},
        permission=PermissionLevel.IRREVERSIBLE_WRITE,
        tainted=False,
        now=now(),
    )
    with conn:
        conn.execute("DROP TABLE proposed_here")
        conn.execute("PRAGMA user_version = 14")
    conn.close()

    # Act
    store = ActionStore(connect(path), device="mac-data")

    # Assert
    found = store.get(action.id)
    assert found is not None
    assert store.was_proposed(found)


async def test_one_proposed_before_there_were_others_is_this_devices(tmp_path: Path) -> None:
    # Arrange
    conn = connect(None)
    old = ActionStore(conn).propose(
        request_id="r1",
        tool="post__send",
        arguments={},
        permission=PermissionLevel.IRREVERSIBLE_WRITE,
        tainted=False,
        now=now(),
    )

    # Act
    store = ActionStore(conn, device="mac-data")

    # Assert
    found = store.get(old.id)
    assert found is not None
    assert found.device == "mac-data"


@pytest.mark.parametrize(
    ("server", "offered"),
    [
        # A web address somebody has to look at first, and any other look.
        ({"module": "x", "addresses": ("url",)}, True),
        ({"module": "x"}, False),
        ({"module": "x", "addresses": ("url",), "internal_tools": ("look",)}, False),
    ],
)
async def test_only_what_may_wait_for_a_yes_is_offered_anew(
    tmp_path: Path, server: dict[str, Any], offered: bool
) -> None:
    # Arrange
    spec = ServerSpec(name="post", permission=PermissionLevel.READ, **server)
    reader = MCPServer("post")

    @reader.tool()
    def look(url: str) -> str:
        """Look at it."""
        return url

    async with homes(tmp_path, "mac", "pi") as (mac, pi), ToolHub([(spec, reader)]) as hub:
        there, here = Desk(mac, hub, []), Desk(pi, hub, [])
        action = there.store.propose(
            request_id="r1",
            tool="post__look",
            arguments={"url": "https://a.example"},
            permission=PermissionLevel.READ,
            tainted=True,
            now=now(),
        )
        await here.has(action, ActionStatus.PENDING)
        await mac.go_away()
        mac.network.later(seconds=60)

        # Act
        with pytest.raises(ActionError) as refused:
            await here.actions.confirm(action.id, now())

        # Assert
        assert ("waits here now" in str(refused.value)) is offered
        assert (
            len(here.store.pending()) == 1 and here.store.pending()[0].id != action.id
        ) is offered
