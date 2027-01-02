"""Whole devices for tests: Groot's own stores in a folder each, on the in-memory network."""

import asyncio
from collections.abc import AsyncIterator, Collection
from contextlib import asynccontextmanager
from datetime import UTC, date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from groot.config import Settings
from groot.core.devices import Devices
from groot.core.master import Master
from groot.core.shared_files import shared_files
from groot.core.sync import Joining, Sync
from groot.servers.memory.server import append_fact, learned_facts
from groot.servers.reminders.store import ReminderStore
from groot.servers.todos.store import TodoStore
from groot.servers.workspace.store import Notebook
from groot.storage.database import connect
from groot.storage.journal import Journal
from groot.storage.master import MasterStore
from groot.storage.shared import SharedStore, open_shared
from groot.storage.synced import synced_databases
from groot.storage.trace import TraceLog
from tests.fake_network import Network, device, until

DAY = date(2027, 1, 4)
NOW = datetime(2027, 1, 4, 9, 0, tzinfo=UTC)


class Home:
    def __init__(
        self,
        network: Network,
        folder: Path,
        name: str,
        here: str | None = None,
        *,
        can_lead: bool = True,
    ) -> None:
        self.name = name
        self.network = network
        data = folder / name
        data.mkdir()
        self.env = data / ".env"
        self.env.write_text(
            f"GROOT_DATA_DIR={data}\nGROOT_TIMEZONE=UTC\n"
            f"GROOT_CAN_BE_MASTER={str(can_lead).lower()}\n"
        )
        self.settings = self.settings_now()
        connect(self.settings.db_path).close()
        self.todos = TodoStore(self.settings.todos_path)
        self.reminders = ReminderStore(self.settings.reminders_path)
        self.notebook = Notebook(
            self.settings.workspace_path, ZoneInfo("UTC"), self.settings.workspace_files
        )
        self.journal = Journal(self.settings.journal_path)
        TraceLog(self.settings.trace_db_path).close()
        self.changed: list[str] = []
        self.restarts = 0
        self.devices: Devices = device(network, folder, name, here=here, can_lead=can_lead)
        self.sync = self.new_sync()
        self.master = self.new_master()

    def new_master(self) -> Master:
        """Also as it is when Groot starts again."""
        return Master(
            self.devices,
            MasterStore(connect(self.settings.db_path)),
            can_lead=self.settings.can_be_master,
            catch_up=self.sync.catch_up,
            clock=lambda: self.network.now,
            sleep=lambda _: asyncio.sleep(0.005),
        )

    def new_sync(self) -> Sync:
        return Sync(
            self.settings,
            self.devices,
            # The others are made by their servers when they are first needed.
            [db for db in synced_databases(self.settings) if db.path.exists()],
            SharedStore(
                open_shared(self.settings.sync_path), shared_files(self.settings, self.env)
            ),
            env=self.env,
            changed=self.changed.append,
            restart=self._restart,
            clock=lambda: self.network.now,
            look_every=0.005,
            sleep=lambda _: asyncio.sleep(0),
        )

    def settings_now(self) -> Settings:
        """As Groot would have them if it started now."""
        return Settings(_env_file=self.env)

    def _restart(self) -> None:
        self.restarts += 1

    async def join(self, other: "Home", how: Joining = "add") -> None:
        code = await other.devices.invite()
        joining = asyncio.create_task(self.sync.join(code, how))
        while not joining.done():
            await asyncio.sleep(0)
            for newcomer in other.devices.listing().waiting:
                other.devices.decide(newcomer.id, yes=True)
        await joining

    async def meet(self) -> None:
        """Says hello to the others, as every few seconds."""
        await self.devices.ask_around()

    async def go_away(self) -> None:
        """Out of reach from now on, with nothing left on its way."""
        self.network.away.add(await self.sync.id())
        await until(lambda: self.network.asking == 0)

    def add(self, text: str) -> None:
        self.todos.add(text, None, NOW)

    def todo(self) -> list[str]:
        return sorted(todo.text for todo in self.todos.open())

    def learn(self, fact: str) -> None:
        append_fact(self.settings.profile_path, fact, DAY)

    def facts(self) -> list[str]:
        return sorted(learned_facts(self.settings.profile_path))


@asynccontextmanager
async def homes(
    folder: Path, *names: str, joined: bool = True, never_lead: Collection[str] = ()
) -> AsyncIterator[list[Home]]:
    """Devices by these names, all the user's, the first being where it began. Those that
    `never_lead` are as a phone is."""
    network = Network()
    found = [Home(network, folder, name, can_lead=name not in never_lead) for name in names]
    try:
        for home in found:
            await home.sync.start()
            await home.master.start()
        if joined:
            for home in found[1:]:
                await home.join(found[0])
            for _ in range(2):
                for home in found:
                    await home.meet()
        yield found
    finally:
        for home in found:
            await home.master.close()
            await home.sync.close()
            await home.devices.close()


async def same_todos(*found: Home) -> None:
    await until(lambda: len({tuple(home.todo()) for home in found}) == 1)
