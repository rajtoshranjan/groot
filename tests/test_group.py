"""What the service does with the user's other devices (bootstrap.py, core/group.py)."""

import asyncio
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from groot.bootstrap import Synced, make_databases
from groot.cli import _parser, cmd_serve
from groot.config import Settings
from groot.core.group import Group
from groot.core.lost import Lost
from groot.core.restarts import Restarts
from groot.settings_catalog import change
from groot.storage.synced import TABLES, synced_databases
from groot.tools.registry import ServerSpec
from tests.homes import Home, homes

pytestmark = pytest.mark.anyio

TRACKER = ServerSpec(
    name="tracker",
    url="https://mcp.example.test/mcp",
    auth="oauth",
    permission="irreversible_write",
    untrusted_content=True,
    added=True,
)


class Service:
    """The parts of the service that hear of what came from another device."""

    def __init__(self, folder: Path) -> None:
        self.env = folder / ".env"
        self.env.write_text(f"GROOT_TIMEZONE=UTC\nGROOT_DATA_DIR={folder}\n")
        self.settings = Settings(_env_file=self.env)
        self.did: list[str] = []
        self.problems: dict[str, str] = {}
        self.synced = Synced(
            self.settings,
            self.env,
            self._stub(servers=[TRACKER], problems=self.problems, away={}),
            self._stub(synced=lambda server: self.did.append(f"board: {server}")),
            self._stub(made_changed=self._made),
            self._stub(notebook_changed=lambda: self.did.append("runs")),
            self._stub(soon=lambda: self.did.append("restart")),
        )

    async def _made(self) -> None:
        self.did.append("made tools")

    @staticmethod
    def _stub(**parts: Any) -> Any:
        return SimpleNamespace(**parts)


@pytest.mark.parametrize(
    ("kind", "did"),
    [
        ("todos", ["board: todos"]),
        ("notebook", ["runs", "board: workspace"]),
        ("board", ["board: whiteboard"]),
        ("server", ["restart"]),
        ("google", ["restart"]),
        ("setting", []),
        ("mcp sign-in", []),
    ],
)
async def test_what_came_from_elsewhere_is_taken_up(
    tmp_path: Path, kind: str, did: list[str]
) -> None:
    # Arrange
    service = Service(tmp_path)

    # Act
    service.synced(kind)

    # Assert
    assert service.did == did


async def test_only_a_setting_the_service_reads_starts_it_again(tmp_path: Path) -> None:
    # Arrange
    service = Service(tmp_path)

    # Act
    change(service.env, "voice_wake_phrases", "computer")
    service.synced("setting")
    voice_only = list(service.did)
    change(service.env, "conversation_minutes", "3")
    service.synced("setting")

    # Assert
    assert voice_only == []
    assert service.did == ["restart"]


async def test_a_server_that_waited_for_its_sign_in_is_connected(tmp_path: Path) -> None:
    # Arrange
    service = Service(tmp_path)
    service.problems["tracker"] = "not signed in"

    # Act
    service.synced("mcp sign-in")

    # Assert
    assert service.did == ["restart"]


def test_every_shared_database_is_there_before_others_are_asked(settings: Settings) -> None:
    # Act
    make_databases(settings)

    # Assert
    found = {db.name: db for db in synced_databases(settings)}
    missing = [name for name, db in found.items() if name != "groot" and not db.path.exists()]
    assert missing == []
    assert all(
        found[name].holds(TABLES[name][0].name) is False for name in found if name != "groot"
    )


@pytest.mark.parametrize("again", [True, False])
def test_the_service_starts_again_in_its_own_process(
    settings: Settings, monkeypatch: pytest.MonkeyPatch, again: bool
) -> None:
    # Arrange
    started: list[list[str]] = []
    restarts: list[Any] = []

    class Server:
        started = True
        should_exit = False

        def __init__(self, _: object) -> None:
            return None

        def run(self) -> None:
            if again:
                restarts[0]()

    monkeypatch.setattr("uvicorn.Server", Server)
    monkeypatch.setattr(
        "groot.api.app.create_app", lambda *_, restart, **__: restarts.append(restart)
    )
    monkeypatch.setattr("groot.cli.log_to_stderr", lambda: None)
    monkeypatch.setattr("os.execv", lambda _, argv: started.append(argv))
    monkeypatch.setattr("sys.orig_argv", ["python", "groot", "serve"])

    # Act
    cmd_serve(settings, _parser().parse_args(["serve"]))

    # Assert
    assert started == ([[sys.executable, "groot", "serve"]] if again else [])


async def end_sign_ins() -> Lost:
    return Lost(sign_in_again=["ChatGPT"])


def group(home: Home) -> Group:
    others: Any = SimpleNamespace()
    return Group(
        home.devices,
        home.sync,
        home.master,
        others,
        Restarts(),
        end_sign_ins=end_sign_ins,
        borrowed=lambda: "",
    )


async def test_a_code_the_user_was_shown_is_not_lost_to_a_restart(tmp_path: Path) -> None:
    async with homes(tmp_path, "mac", "phone", joined=False) as (mac, phone):
        # Arrange
        before = group(mac).busy()

        # Act
        code = await mac.devices.invite()

        # Assert
        assert code
        assert (before, group(mac).busy()) == (False, True)
        await phone.join(mac)
        assert not group(mac).busy()


async def test_no_restart_cuts_off_a_device_that_is_joining(tmp_path: Path) -> None:
    async with homes(tmp_path, "mac", "phone", joined=False) as (mac, phone):
        # Arrange
        code = await mac.devices.invite()

        # Act
        joining = asyncio.create_task(phone.sync.join(code, "add"))
        await asyncio.sleep(0)

        # Assert
        assert group(phone).busy()
        joining.cancel()
        await asyncio.wait({joining})
        assert not group(phone).busy()


@pytest.mark.parametrize(
    ("lost", "left"),
    [
        (False, Lost()),
        (
            True,
            Lost(
                sign_in_again=["ChatGPT"],
                change=["sign-ins made for phone alone, if there are any"],
            ),
        ),
    ],
)
@pytest.mark.parametrize("never_lead", [{"phone"}, set()])
async def test_a_lost_device_still_has_the_sign_ins_made_on_it(
    tmp_path: Path, lost: bool, left: Lost, never_lead: set[str]
) -> None:
    async with homes(tmp_path, "pc", "phone", never_lead=never_lead) as (pc, phone):
        # Act
        told = await group(pc).remove(await phone.devices.id(), lost=lost)

        # Assert
        assert told == left
