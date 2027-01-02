"""One set of data on all of the user's devices.

Every device has a full copy and reads only that. A change is made here at once, and the
others are told that there is something new; each asks for what it doesn't have yet
(`storage/sync.py`), from any device that is there. So a device that was away catches up
from whoever it meets first, and nothing ever waits for the network.

Nothing another device says makes this one let go of what it has. Being removed only ends the
sharing. A device that joins, and takes the others' data instead of its own, has all of that
here first. And before a device shares anything, a copy is put aside (`core/backups.py`).

With one device none of this runs. What goes over the line is only read by the user's own
devices (`core/devices.py`), and nothing of it is ever logged: names of databases and counts.
"""

import asyncio
import base64
import json
import logging
import shutil
import sqlite3
import threading
from collections.abc import Callable, Coroutine, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from functools import partial
from pathlib import Path
from typing import Any, Literal, TypeAlias

from pydantic import ValidationError

from groot.config import Settings
from groot.core.backups import SETTINGS, Backups
from groot.core.devices import Ask, Devices
from groot.core.shared_files import PROFILE, RENEWED, renewed_as
from groot.domain.devices import FORMAT, Follower, Hello, Message
from groot.domain.sync import Cursor, Page
from groot.errors import DeviceCopied, DeviceError, DeviceUnreachable, SyncError
from groot.settings_catalog import banners, change
from groot.shared_settings import checked, move_back, move_out, only_here
from groot.storage.shared import STORE, Kept, SharedStore
from groot.storage.sync import Lost, SyncedDatabase, size_of
from groot.storage.this_device import another_device

log = logging.getLogger(__name__)

# What a device that joins does with what it already has: brings it along, or lets it go.
Joining: TypeAlias = Literal["add", "replace"]

PULL, NEWS, FILE = "pull", "news", "file"
# Seconds between two looks for changes, while another device is there, and how many times
# longer it takes while none is.
LOOK_EVERY = 0.5
ALONE_FOR_NOW = 10
# Seconds an answer may take, and how long a device is left alone that was just asked.
PULL_SECONDS = 90.0
NEWS_SECONDS = 5.0
ASK_AGAIN_AFTER = timedelta(seconds=9)
# About how much one answer holds, in bytes, and how much of a file.
REPLY_BYTES = 400_000
FILE_CHUNK = 1_000_000
NOTEBOOK, JOURNAL, TRACE = "notebook", "journal", "trace"
# Where the others' data waits until all of it is here, and how often a newcomer that is cut
# off asks again, with so many seconds in between.
ARRIVING = "arriving"
TRIES, TRY_AGAIN_AFTER = 5, 2.0
# Where what the user said or asked for is, so that a device with nothing in it is new.
OF_THE_USER = {
    "todos": "todos",
    "reminders": "reminders",
    "schedules": "tasks",
    NOTEBOOK: "entries",
    "toolbox": "tools",
    "skills": "skills",
    "approvals": "rules",
    JOURNAL: "entries",
}
# What there is in each database, for the user.
IN_WORDS = {
    STORE: "memory, settings and sign-ins",
    "todos": "to-dos",
    "reminders": "reminders",
    "schedules": "scheduled tasks",
    "tasks": "tasks",
    NOTEBOOK: "the notebook",
    "board": "the whiteboard",
    "toolbox": "made tools",
    "skills": "skills",
    "approvals": "what you always allow",
    "groot": "activity",
    JOURNAL: "past conversations",
    TRACE: "the timeline",
}


@dataclass(frozen=True)
class KeptText:
    """What a later change on another device replaced, as the user sees it."""

    id: str
    at: str
    # What kind of thing it was, by the name of its database or file.
    of: str
    text: str
    # The name of the device it was written on.
    by: str


@dataclass(frozen=True)
class _Arrived:
    """All that another device has, waiting in a file."""

    device: str
    path: Path
    # Which databases are the same here and there, and whether anything in them is worth
    # letting go of what is here for.
    names: frozenset[str]
    has_data: bool


class Sync(Follower):
    def __init__(
        self,
        settings: Settings,
        devices: Devices,
        databases: Sequence[SyncedDatabase],
        shared: SharedStore,
        *,
        env: Path,
        make: Callable[[], None] = lambda: None,
        changed: Callable[[str], None] = lambda name: None,
        restart: Callable[[], None],
        clock: Callable[[], datetime],
        look_every: float = LOOK_EVERY,
        sleep: Callable[[float], Coroutine[Any, Any, None]] = asyncio.sleep,
    ) -> None:
        """`make` makes every database that isn't there yet, and brings the others up to
        date: those of a server that is off are the same everywhere too."""
        self._settings = settings
        self._make = make
        self._devices = devices
        self._shared = shared
        self._env = env
        self._databases = {STORE: shared.db} | {db.name: db for db in databases}
        # Told what kind of thing came from another device.
        self.changed = changed
        self._restart = restart
        self._clock = clock
        self._look_every = look_every
        self._sleep = sleep
        self.backups = Backups(
            settings, {db.name: db for db in databases}, shared, env=env, clock=clock
        )
        self._site = devices.here
        self._attaching = asyncio.Lock()
        # Held on the threads that read and write what is shared, which nothing can stop:
        # none of that goes on once this device is on its own.
        self._gate = threading.Lock()
        self._attached = False
        # What joins others right now, if anything does.
        self._joining: asyncio.Task[Any] | None = None
        self._had_timers = False
        # The files of the workspaces that make way for the others'.
        self._let_go: set[str] = set()
        # What each database here is made of; and of each device that has some made of other
        # things, which.
        self._shapes: dict[str, str] = {}
        self._apart: dict[str, frozenset[str]] = {}
        self._looking: asyncio.Task[None] | None = None
        # Of each device: what is being asked of it, whether it has news meanwhile, and when
        # it was last asked.
        self._pulls: dict[str, asyncio.Task[None]] = {}
        # One at a time from each: whoever waits for it then has all of it, files included.
        self._turns: dict[str, asyncio.Lock] = {}
        self._news_from: set[str] = set()
        self._asked: dict[str, datetime] = {}
        # Up to where the others were told of changes, and deletions were followed up. Two
        # marks: what is made here while another device's changes are taken in is still news.
        self._told: dict[str, int] = {}
        self._swept: dict[str, int] = {}
        # Those whose log still holds what was deleted: somebody was reading them.
        self._uncleared: set[str] = set()
        self._beside: set[asyncio.Task[Any]] = set()
        devices.followers.append(self)
        devices.answers |= {
            PULL: self._answer_pull,
            NEWS: self._answer_news,
            FILE: self._answer_file,
        }

    # The service's side

    async def start(self) -> None:
        """Goes on where it was. Alone, the databases are as if there had never been others."""
        if self._devices.others():
            await asyncio.to_thread(self.backups.finish)
            await self._ready()
        else:
            await self._go_alone()

    async def close(self) -> None:
        if (joining := self._joining) is not None:
            # It puts everything back first, which needs the databases.
            if not joining.cancelling():
                joining.cancel()
            await asyncio.wait({joining})
        tasks = [*self._pulls.values(), *self._beside]
        if self._looking is not None:
            tasks.append(self._looking)
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        for db in self._databases.values():
            db.close()

    # What the user does

    async def join(self, code: str, how: Joining) -> None:
        """Joins other devices. If it doesn't come to that, all is here as it was."""
        if self._joining is not None:
            raise DeviceError("this device is already waiting to be let in")
        self._joining = asyncio.current_task()
        self._had_timers = checked(self._env).scheduler_enabled
        try:
            device = await self._devices.join(code, partial(self._prepare, how))
            # It belongs with them now: that goes on also when nobody waits for it any more.
            await asyncio.shield(self._do(self._first_copy(device)))
        except DeviceCopied as exc:
            await asyncio.to_thread(another_device, self._settings.data_dir)
            self._restart()
            raise DeviceCopied(
                f"{exc}. It has one of its own now, and Groot starts again: use the code once "
                "more in a few seconds"
            ) from None
        except BaseException:
            if not self._devices.others():
                await self._go_alone()
            raise
        finally:
            self._joining = None

    @property
    def joining(self) -> bool:
        """Whether this device is on its way to others, its first copy of all they have included."""
        return self._joining is not None

    async def has_data(self) -> bool:
        """Whether anything of the user's is on this device yet."""
        return await asyncio.to_thread(self._has_data)

    def _has_data(self) -> bool:
        return self._shared.holds(PROFILE) or any(
            db.holds(OF_THE_USER[name])
            for name, db in self._databases.items()
            if name in OF_THE_USER
        )

    async def id(self) -> str:
        return await self._devices.id()

    async def catch_up(self) -> None:
        """Gets what the others that are there have and this device doesn't."""
        await asyncio.gather(*(self.fetch(device.id) for device in self._devices.live()))

    async def fetch(self, device: str) -> None:
        """The same from one of them."""
        self._pull_soon(device)
        await asyncio.wait({self._pulls[device]})

    async def take_in(self) -> None:
        """Has what was just written to a file ready for the others."""

        def look() -> None:
            with self._gate:
                if self._attached:
                    self._shared.look(now=True)

        await asyncio.to_thread(look)

    def apart(self) -> dict[str, frozenset[str]]:
        """The devices with another version of Groot, and the databases that aren't shared
        with each for now."""
        return dict(self._apart)

    def problem(self, device: str) -> str:
        """What isn't shared with a device and why, for the user. Empty: everything is."""
        apart = self._apart.get(device, frozenset())
        if not apart:
            return ""
        if apart >= self._databases.keys():
            return "It has another version of Groot. Update both to share data again."
        what = ", ".join(words for name, words in IN_WORDS.items() if name in apart)
        return f"It has another version of Groot. Update both to share these again: {what}."

    def cleared(self, store: str) -> None:
        """The user deleted all of a database here."""
        if self._attached:
            db = self._databases[store]
            self._shared.note_read(self._site, {store: (db.epoch(), db.upto())})

    def still_have(self, store: str) -> list[str]:
        """The names of the devices that have yet to hear that the user deleted all of a
        database here."""
        if not self._attached or store not in self._databases:
            return []
        epoch, upto = self._shared.read_by(self._site).get(store, ("", 0))
        if epoch != self._databases[store].epoch():
            return []
        read = {d.name: self._shared.read_by(d.id).get(store) for d in self._devices.others()}
        return [name for name, at in read.items() if at is None or at[0] != epoch or at[1] < upto]

    async def bring_back(self) -> None:
        """Adds what was here before this device shared it, and isn't any more."""

        def add() -> set[str]:
            self._make()
            with self._gate:
                return self.backups.bring_back()

        for name in sorted(await asyncio.to_thread(add)):
            self.changed(name)

    async def purge(self, now: datetime, retention: timedelta) -> None:
        """Drops what was kept or backed up longer ago than that."""

        def drop() -> None:
            self._shared.purge_kept((now - retention).astimezone(UTC).isoformat())
            self.backups.purge(now - retention)

        await asyncio.to_thread(drop)

    def shares(self) -> bool:
        """Whether there are other devices to share with."""
        return self._attached

    def kept(self) -> list[KeptText]:
        """What later changes replaced unseen, the latest first. A short read, on the event
        loop, where the devices are known."""
        return [
            KeptText(
                id=kept.id,
                at=kept.at,
                of=_kind(kept),
                text=_text(kept),
                by=self._devices.name_of(kept.site),
            )
            for kept in self._shared.kept()
        ]

    async def put_back(self, kept_id: str) -> None:
        """Writes a replaced text again, as if the user had just written it."""
        kept = next((one for one in self._shared.kept() if one.id == kept_id), None)
        if kept is None:
            raise DeviceError("that is no longer kept")
        for name in await asyncio.to_thread(self._put_back, kept):
            self.changed(name)

    def _put_back(self, kept: Kept) -> list[str]:
        value = json.loads(kept.value)
        lost = Lost(kept.store, kept.table, kept.key, kept.column, value, 0, kept.site)
        with self._gate:
            if kept.store == STORE and not self._attached:
                self._shared.start_over()
            if not self._databases[kept.store].put_back(lost):
                raise DeviceError("what it was part of has been deleted")
            self._shared.let_go(kept.id)
            return self._in_files([kept.store])

    # Who comes and goes

    def heard(self, device: str, hello: Hello) -> None:
        if self._joining is not None:
            # It is about to get everything (`join`).
            return
        asked = self._asked.get(device)
        if asked is None or not timedelta() <= self._clock() - asked < ASK_AGAIN_AFTER:
            self._pull_soon(device)

    def dropped(self, device: str) -> None:
        self._apart.pop(device, None)
        self._turns.pop(device, None)
        self._asked.pop(device, None)
        if (pull := self._pulls.pop(device, None)) is not None:
            pull.cancel()

    async def left(self) -> None:
        await self._go_alone()
        # The others go on with these: two that renew one would end it.
        await asyncio.to_thread(self._shared.forget_files, RENEWED)

    async def alone(self) -> None:
        await self._go_alone()

    async def removed(self) -> None:
        """The user took this device off the list on another one. Whatever that one has or
        hasn't got, what is here is the user's, and stays."""
        await self.left()
        self._restart()

    # Getting ready

    async def _prepare(self, how: Joining, device: str, ask: Ask) -> None:
        """What a newcomer does before it belongs with the others."""
        arrived = await self._get_ahead(device, ask) if how == "replace" else None
        async with self._attaching:
            await asyncio.to_thread(self._attach_newcomer, arrived)

    async def _ready(self) -> None:
        async with self._attaching:
            if not self._devices.others():
                raise DeviceError("this device shares nothing: it is on its own")
            if not self._attached:
                await asyncio.to_thread(self._attach)
            if self._looking is None:
                self._looking = asyncio.create_task(self._look_forever())

    async def _go_alone(self) -> None:
        await self._stop_looking()
        await self._stop_asking()
        async with self._attaching:
            await asyncio.to_thread(self._detach)

    def _attach_newcomer(self, arrived: _Arrived | None) -> None:
        # Not for nothing: a device that joined the wrong way round loses nothing by it.
        instead = arrived if arrived is not None and arrived.has_data else None
        if instead is not None and NOTEBOOK in instead.names:
            self._let_go = self._folders()
        for db in self._databases.values():
            # What was noted among others says nothing to these.
            if db.attached():
                db.detach()
        self._attach(newcomer=True, instead=instead.names if instead else frozenset())
        if instead is not None:
            self._take_ahead(instead)
        if arrived is not None:
            arrived.path.unlink(missing_ok=True)

    def _attach(self, *, newcomer: bool = False, instead: frozenset[str] = frozenset()) -> None:
        """Shares what is here from now on. The databases to be had from the others `instead`
        make way."""
        with self._gate:
            self._make()
            if not self._shared.db.attached():
                backup = self.backups.make()
                if newcomer:
                    self.backups.begin(backup, instead)
                move_out(
                    self._env,
                    self._settings.shared_settings_path,
                    backup=backup / SETTINGS,
                    newcomer=newcomer,
                )
            for name, db in self._databases.items():
                if name == STORE:
                    continue
                if name in instead:
                    db.empty()
                db.attach(self._site, newcomer=newcomer)
            # The last one: with it, all of them are.
            self._shared.start(self._site, newcomer=newcomer, replace=STORE in instead)
            self._shapes = self._made_of()
            self._told = {name: db.upto() for name, db in self._databases.items()}
            # From the start: Groot may have stopped before it was done with that.
            self._swept = dict.fromkeys(self._databases, 0)
            for name in self._databases:
                self._sweep(name)
            self._attached = True

    def _made_of(self) -> dict[str, str]:
        return {name: db.shape() for name, db in self._databases.items()}

    def _detach(self) -> None:
        with self._gate:
            self._attached = False
            (self._settings.data_dir / ARRIVING).unlink(missing_ok=True)
            self.backups.undo()
            for db in self._databases.values():
                if db.attached():
                    db.detach()
            move_back(self._env, self._settings.shared_settings_path)

    async def _stop_looking(self) -> None:
        looking, self._looking = self._looking, None
        if looking is not None:
            looking.cancel()
            await asyncio.gather(looking, return_exceptions=True)

    async def _stop_asking(self) -> None:
        going = [task for task in self._pulls.values() if task is not asyncio.current_task()]
        for task in going:
            task.cancel()
        await asyncio.gather(*going, return_exceptions=True)
        self._pulls.clear()
        self._turns.clear()
        self._asked.clear()
        self._apart.clear()

    # A newcomer's first copy

    async def _get_ahead(self, device: str, ask: Ask) -> _Arrived:
        """All that the others have, before anything here makes way for it."""
        await asyncio.to_thread(self._make)
        shapes = await asyncio.to_thread(self._made_of)
        path = self._settings.data_dir / ARRIVING
        path.unlink(missing_ok=True)
        path.touch(mode=0o600)
        names: frozenset[str] = frozenset()
        at: dict[str, Cursor] = {}
        has_data, more = False, True
        with path.open("w") as file:
            while more:
                reply = await self._ask_again(
                    ask, {"ask": PULL, "format": FORMAT, "shapes": shapes, "at": at}
                )
                names = _alike(shapes, reply)
                pages = _read_pages(reply.get("pages", {}))
                await asyncio.to_thread(file.write, json.dumps(reply) + "\n")
                at |= {name: (page.epoch, page.upto) for name, page in pages.items()}
                has_data = has_data or any(_of_the_user(name, page) for name, page in pages.items())
                more = bool(reply.get("more"))
        return _Arrived(device, path, names, has_data)

    async def _ask_again(self, ask: Ask, message: Message) -> Message:
        """Asks until there is an answer, for as long as somebody would wait for it."""
        for _ in range(TRIES - 1):
            try:
                return await ask(message, PULL_SECONDS)
            except DeviceUnreachable:
                await self._sleep(TRY_AGAIN_AFTER)
        try:
            return await ask(message, PULL_SECONDS)
        except DeviceUnreachable:
            raise DeviceError(
                "the connection broke off before everything was here, so nothing here was "
                "changed; try again with a new code"
            ) from None

    def _take_ahead(self, arrived: _Arrived) -> None:
        with self._gate, arrived.path.open() as file:
            for line in file:
                reply = json.loads(line)
                pages, has = _read_pages(reply.get("pages", {})), _read_cursors(reply["has"])
                self._write(arrived.device, pages, has)

    async def _first_copy(self, device: str) -> None:
        await asyncio.to_thread(self._settle_in)
        try:
            await self._pull(device)
        except DeviceUnreachable:
            log.warning("the first copy broke off; the rest comes when the devices meet")
        if self._had_timers and not checked(self._env).scheduler_enabled:
            await asyncio.to_thread(change, self._env, "scheduler_enabled", "true")
            await self.take_in()
        if any(device.shows for device in self._devices.others()):
            await asyncio.to_thread(self._show_too)
        # What this one brought along.
        await self._send_news(device)
        self._restart()

    def _settle_in(self) -> None:
        with self._gate:
            self.backups.finish()
            self._shared.write_files()
            self._drop_files(self._let_go - self._folders())

    def _show_too(self) -> None:
        """The others show notifications, so this one does, unless the user has said here
        whether it does."""
        name = "notify_channel"
        if not only_here(self._env, name):
            change(self._env, name, banners())

    # Noticing changes here

    async def _look_forever(self) -> None:
        while True:
            # Also while nobody is there: an edit counts from when it is noticed.
            there = bool(self._devices.live())
            await asyncio.sleep(self._look_every * (1 if there else ALONE_FOR_NOW))
            try:
                news, sign_ins = await asyncio.to_thread(self._look)
                for kind in sign_ins:
                    for follower in self._devices.followers:
                        follower.signed_in(kind)
                if news:
                    self._tell()
            except (SyncError, sqlite3.Error, OSError) as exc:
                log.warning("changes here couldn't be read: %s", exc)
            except Exception:
                log.exception("looking for changes failed")

    def _look(self) -> tuple[bool, set[str]]:
        """Whether anything changed here since the last look, by anyone, and by what names
        the sign-ins are renewed that are new here."""
        with self._gate:
            if not self._attached:
                return False, set()
            self._shared.look()
            news = False
            for name, db in self._databases.items():
                upto = db.upto()
                if upto != self._told[name]:
                    news = True
                    self._told[name] = upto
                    self._sweep(name)
            self._uncleared = {n for n in self._uncleared if not self._databases[n].empty_log()}
            edited = (renewed_as(kind, key) for kind, key in self._shared.edited())
            return news, {sign_in for sign_in in edited if sign_in}

    def _sweep(self, name: str) -> None:
        """What was deleted takes with it all that was kept of it."""
        db = self._databases[name]
        upto = db.upto()
        gone = db.deleted(self._swept[name])
        self._shared.erase(name, gone)
        self._swept[name] = upto
        if gone and not db.empty_log():
            self._uncleared.add(name)

    def _tell(self) -> None:
        for device in self._devices.live():
            self._do(self._send_news(device.id))

    async def _send_news(self, device: str) -> None:
        try:
            await self._devices.ask(device, {"ask": NEWS}, wait=NEWS_SECONDS)
        except DeviceError:
            # It asks by itself once it is back, and is asked at once.
            self._asked.pop(device, None)

    # Asking the others

    def _pull_soon(self, device: str) -> None:
        going = self._pulls.get(device)
        if going is not None and not going.done():
            self._news_from.add(device)
            return
        self._pulls[device] = asyncio.create_task(self._pull_quietly(device))

    async def _pull_quietly(self, device: str) -> None:
        while True:
            self._news_from.discard(device)
            try:
                await self._pull(device)
            except DeviceUnreachable:
                self._asked.pop(device, None)
                return
            except (DeviceError, SyncError, sqlite3.Error, OSError) as exc:
                log.warning("device %s: its changes couldn't be taken: %s", device[:8], exc)
                return
            except Exception:
                log.exception("device %s: taking its changes failed", device[:8])
                return
            if device not in self._news_from:
                return

    async def _pull(self, device: str) -> None:
        """Gets all that `device` has and this one doesn't."""
        async with self._turns.setdefault(device, asyncio.Lock()):
            await self._get_all(device)

    async def _get_all(self, device: str) -> None:
        await self._ready()
        since = self._asked[device] = self._clock()
        more = True
        while more:
            at = await asyncio.to_thread(self._cursors, device)
            reply = await self._devices.ask(
                device,
                {"ask": PULL, "format": FORMAT, "shapes": self._shapes, "at": at},
                wait=PULL_SECONDS,
            )
            alike = self._shared_with(device, reply)
            if not alike:
                return
            pages, has = _read_pages(reply.get("pages")), _read_cursors(reply.get("has"))
            await asyncio.to_thread(self._shared.note_read, device, has)
            for name in await asyncio.to_thread(self._take, device, pages, has):
                self.changed(name)
            more = bool(reply.get("more"))
        if STORE in alike:
            for follower in self._devices.followers:
                follower.caught_up(device, since)
        await self._get_files(device)

    def _shared_with(self, device: str, message: Message) -> frozenset[str]:
        """The databases that are made of the same things there. The others aren't shared
        rather than guessed at."""
        alike = _alike(self._shapes, message)
        apart = frozenset(self._shapes) - alike
        if apart != self._apart.get(device, frozenset()):
            if apart:
                log.warning(
                    "device %s has another version of: %s", device[:8], ", ".join(sorted(apart))
                )
                self._apart[device] = apart
            else:
                del self._apart[device]
        return alike

    def _cursors(self, device: str) -> dict[str, Cursor]:
        return {name: db.cursor(device) for name, db in self._databases.items()}

    def _take(self, device: str, pages: dict[str, Page], has: dict[str, Cursor]) -> list[str]:
        """Writes what came. The databases that changed."""
        with self._gate:
            if not self._attached:
                raise DeviceError("this device is on its own now")
            return self._in_files(self._write(device, pages, has))

    def _write(self, device: str, pages: dict[str, Page], has: dict[str, Cursor]) -> list[str]:
        changed: list[str] = []
        for name, page in pages.items():
            db = self._databases.get(name)
            if db is None:
                raise SyncError(f"there is no shared {name[:40]!r} here")
            folders = self._folders() if name == NOTEBOOK else set()
            keep = partial(self._shared.keep, at=self._clock().astimezone(UTC).isoformat())
            came = db.apply(device, page, peer_has=has.get(name, ("", 0)), keep=keep)
            self._sweep(name)
            if name == NOTEBOOK:
                self._drop_files(folders - self._folders())
            if came.tables:
                changed.append(name)
        return changed

    def _drop_files(self, folders: set[str]) -> None:
        for gone in folders:
            shutil.rmtree(self._settings.workspace_files / gone, ignore_errors=True)

    def _in_files(self, changed: list[str]) -> list[str]:
        """What changed, by the kinds of files where it is one of those, once written."""
        if STORE not in changed:
            return changed
        kinds = self._shared.write_files()
        return [*(name for name in changed if name != STORE), *sorted(kinds)]

    # What the others ask

    async def _answer_pull(self, device: str, message: Message) -> Message:
        await self._ready()
        alike = self._shared_with(device, message)
        ours: Message = {"format": FORMAT, "shapes": self._shapes}
        if not alike:
            return ours
        at = _read_cursors(message.get("at"))
        await asyncio.to_thread(self._shared.note_read, device, at)
        return ours | await asyncio.to_thread(self._pages, device, at, alike)

    def _pages(self, device: str, at: dict[str, Cursor], names: frozenset[str]) -> Message:
        with self._gate:
            if not self._attached:
                raise DeviceError("this device is on its own now")
            pages: dict[str, Any] = {}
            left, more = REPLY_BYTES, False
            for name in (name for name in self._databases if name in names):
                if left <= 0:
                    more = True
                    break
                page = self._databases[name].changes(*at.get(name, ("", 0)), limit=left)
                if page.rows or page.more or page.upto != at.get(name, ("", 0))[1]:
                    pages[name] = page.model_dump(mode="json")
                    left -= size_of(page)
                more = more or page.more
            return {"pages": pages, "has": self._cursors(device), "more": more}

    async def _answer_news(self, device: str, message: Message) -> Message:
        self._pull_soon(device)
        return {}

    # The files of workspaces

    def _folders(self) -> set[str]:
        return {folder for folder, _, _ in self._files()}

    def _files(self) -> list[tuple[str, str, int]]:
        db = self._databases.get(NOTEBOOK)
        if db is None:
            return []
        with db.reading() as conn:
            rows = conn.execute("SELECT folder, name, size FROM files").fetchall()
        return [(row["folder"], row["name"], row["size"]) for row in rows]

    async def _get_files(self, device: str) -> None:
        """Copies the files this device has only heard of."""
        for folder, name, _ in await asyncio.to_thread(self._files):
            path = self._file(folder, name)
            if path.exists():
                continue
            draft = path.with_name(f".{path.name}.part")
            path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            draft.touch(mode=0o600)
            try:
                at, more = 0, True
                with draft.open("wb") as file:
                    while more:
                        ask = {"ask": FILE, "folder": folder, "name": name, "at": at}
                        reply = await self._devices.ask(device, ask, wait=PULL_SECONDS)
                        data = base64.b64decode(str(reply.get("data", "")))
                        await asyncio.to_thread(file.write, data)
                        at, more = at + len(data), bool(reply.get("more")) and bool(data)
                draft.replace(path)
            except DeviceUnreachable:
                raise
            except DeviceError:
                # It hasn't got it either: another device may.
                continue
            finally:
                draft.unlink(missing_ok=True)

    def _file(self, folder: str, name: str) -> Path:
        if any(Path(part).name != part or part in ("", ".", "..") for part in (folder, name)):
            raise DeviceError("that is no file of a workspace")
        return self._settings.workspace_files / folder / name

    async def _answer_file(self, device: str, message: Message) -> Message:
        folder, name, at = message.get("folder"), message.get("name"), message.get("at")
        if not (isinstance(folder, str) and isinstance(name, str) and isinstance(at, int)):
            raise DeviceError("that question for a file can't be read")
        path = self._file(folder, name)
        known = await asyncio.to_thread(self._files)
        if not any((folder, name) == file[:2] for file in known) or not path.is_file():
            raise DeviceError("that file isn't here")

        def read() -> tuple[bytes, bool]:
            with path.open("rb") as file:
                file.seek(max(at, 0))
                return file.read(FILE_CHUNK), bool(file.read(1))

        data, more = await asyncio.to_thread(read)
        return {"data": base64.b64encode(data).decode(), "more": more}

    # Below

    def _do(self, work: Coroutine[Any, Any, None]) -> asyncio.Task[None]:
        task = asyncio.create_task(work)
        self._beside.add(task)
        task.add_done_callback(self._beside.discard)
        return task


def _alike(shapes: dict[str, str], message: Message) -> frozenset[str]:
    theirs = message.get("shapes")
    if message.get("format") != FORMAT or not isinstance(theirs, dict):
        return frozenset()
    return frozenset(name for name, shape in shapes.items() if theirs.get(name) == shape)


def _of_the_user(name: str, page: Page) -> bool:
    """Whether there is anything in a page that the user keeps: more than questions asked."""
    rows = [row for row in page.rows if not row.gone and name != JOURNAL]
    if name == STORE:
        return any(row.table == STORE and json.loads(row.key)[0] == PROFILE for row in rows)
    return any(row.table == OF_THE_USER.get(name) for row in rows)


def _read_pages(pages: object) -> dict[str, Page]:
    if not isinstance(pages, dict):
        raise SyncError("what another device sent can't be read")
    try:
        return {str(name): Page.model_validate(page) for name, page in pages.items()}
    except ValidationError:
        raise SyncError("what another device sent can't be read") from None


def _read_cursors(at: object) -> dict[str, Cursor]:
    if not isinstance(at, dict):
        raise DeviceError("how far a device has read can't be understood")
    try:
        return {str(name): (str(epoch), int(after)) for name, (epoch, after) in at.items()}
    except (ValueError, TypeError):
        raise DeviceError("how far a device has read can't be understood") from None


def _kind(kept: Kept) -> str:
    return str(json.loads(kept.key)[0]) if kept.store == STORE else kept.store


def _text(kept: Kept) -> str:
    """The text in it: a card or a tool is kept as the JSON it is made of."""
    value = json.loads(kept.value)
    if kept.column in ("face", "plan"):
        made = json.loads(value)
        return "\n".join(str(made[k]) for k in ("title", "name", "body", "script") if made.get(k))
    return str(value)
