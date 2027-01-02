"""The user's devices: adding one with a code, whom to trust, who is there, and removing.

Every device keeps the whole list. They say hello to each other every few seconds, and tell
each other then who was added and who was removed, so a change made on one reaches all. No
device is special.

A device is trusted because its key is on the list, and gets on it only when the user says
yes on a device that is. A removed key never counts again, whoever still lists it: a device
that comes back gets a new one. Alone, a device opens no connection at all, unless one it
removed has yet to hear of it.
"""

import asyncio
import contextlib
import logging
import os
import platform
import secrets
import subprocess
from collections.abc import Awaitable, Callable, Iterable
from dataclasses import dataclass
from datetime import datetime, timedelta
from functools import cache, partial
from pathlib import Path
from typing import TypeAlias

from pydantic import BaseModel, ValidationError

from groot.domain.devices import (
    FORMAT,
    About,
    Admission,
    Device,
    Follower,
    Hello,
    Invitation,
    Line,
    Message,
    OpenLine,
    WaitingRun,
    clean_name,
)
from groot.errors import (
    DeviceCopied,
    DeviceError,
    DeviceRemoved,
    DeviceUnknown,
    DeviceUnreachable,
)
from groot.integrations import android
from groot.llm.agent_cli import NAMES
from groot.machine import on_android
from groot.storage.devices import DeviceStore

log = logging.getLogger(__name__)

# Seconds between two hellos, and how long one may take.
ASK_EVERY = 10.0
HELLO_SECONDS = 8.0
# A device that answered this recently is there: one hello may get lost.
LIVE_FOR = timedelta(seconds=25)
# Everybody was asked this recently: who didn't answer isn't there.
JUST_ASKED = timedelta(seconds=ASK_EVERY + HELLO_SECONDS)
# Seconds between two looks at whether a device that takes long to answer is still there.
STILL_THERE_EVERY = 3.0
INVITATION_LASTS = timedelta(minutes=10)
# Seconds between two looks at whether the user has said yes, and how long one may take.
KNOCK_EVERY = 2.0
KNOCK_SECONDS = 20.0
# A newcomer that hasn't looked for this long has given up.
GONE_AFTER = timedelta(seconds=30)
# How long a device alone stays reachable for one it removed that hasn't heard of it.
TELL_FOR = timedelta(days=30)
KEY_BYTES = 32
# Before the name of an MCP server that works on a device, among what it `can`.
SERVER = "server:"
# After any date: a device nobody has told this one about yet.
UNKNOWN = "~"

CODE_IS_SPENT = "that code no longer works; make a new one on the other device"
OLDER_GROOT = "an older version of Groot; update it, then try again. Nothing was changed"

HELLO, JOIN, LEAVE = "hello", "join", "leave"
# Seconds a device that couldn't join after all takes to say so.
GOODBYE_SECONDS = 3.0


Answer: TypeAlias = Callable[[str, Message], Awaitable[Message]]
# Asks the device that let this one in, before it belongs with it.
Ask: TypeAlias = Callable[[Message, float], Awaitable[Message]]
Prepare: TypeAlias = Callable[[str, Ask], Awaitable[None]]


def this_machine() -> tuple[str, str]:
    """What it is called on the network, and its operating system."""
    if on_android():
        return android.phone()
    name = platform.node().split(".")[0] or "Groot"
    if version := platform.mac_ver()[0]:
        return name, f"macOS {version}"
    try:
        return name, platform.freedesktop_os_release()["PRETTY_NAME"]
    except (OSError, KeyError):
        return name, platform.system() or "Unknown system"


@cache
def has_battery() -> bool:
    """Whether this machine runs on one: it is off more often than one that doesn't."""
    if on_android():
        return True
    if platform.system() == "Darwin":
        try:
            asked = subprocess.run(
                ["/usr/bin/pmset", "-g", "batt"], capture_output=True, text=True, timeout=5
            )
        except (OSError, subprocess.TimeoutExpired):
            return False
        return "InternalBattery" in asked.stdout
    return any(Path("/sys/class/power_supply").glob("BAT*"))


class Newcomer(BaseModel):
    """A device that has the code and waits for the user's yes."""

    id: str
    name: str
    system: str


class DeviceView(BaseModel):
    # Empty for this device while it is the only one.
    id: str
    # The name its data goes by, for putting the devices in order.
    here: str
    name: str
    system: str
    this: bool
    live: bool
    seen_at: datetime | None = None
    battery: bool = False
    # Whether it may be the master, and take work from the others: set on it.
    leads: bool = True
    takes_work: bool = True
    # What it can do that not every device can, in words.
    can: list[str] = []
    # It is the master for the time being (core/master.py).
    master: bool = False
    # Why data isn't shared with it, or not all, as a sentence (core/sync.py).
    problem: str = ""


class DevicesView(BaseModel):
    # In the order in which they become master.
    devices: list[DeviceView]
    waiting: list[Newcomer]
    # Until when the code made here can be used.
    inviting_until: datetime | None = None
    # The user removed this device from another one, and it hasn't joined since.
    was_removed: bool = False
    # Whether one of them needs no battery. If none does, reminders wait while all sleep.
    always_on: bool = True
    # What Groot here needs the others for to answer at all, as a sentence (core/group.py).
    borrowed: str = ""
    # Agent runs that wait for a device that can do them.
    work: list[WaitingRun] = []
    # While this device is alone: whether there is anything of the user's on it.
    has_data: bool = False


@dataclass
class _Open:
    """The invitation that is out, and who came with it."""

    secret: str
    until: datetime
    knock: "_Knock | None" = None


@dataclass
class _Knock:
    device: str
    about: About
    at: datetime
    refused: bool = False


class Devices:
    def __init__(
        self,
        store: DeviceStore,
        *,
        key_path: Path,
        name: str,
        system: str,
        here: str,
        battery: Callable[[], bool] = lambda: False,
        leads: bool = True,
        takes_work: bool = True,
        shows: bool = False,
        open_line: OpenLine,
        clock: Callable[[], datetime],
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ) -> None:
        self._store = store
        self._key_path = key_path
        self._name = clean_name(name)
        self._system = system
        self._here = here
        self._battery = battery
        self._leads = leads
        self.takes_work = takes_work
        self.shows = shows
        # What this device can do that others may not (core/work.py).
        self.can: Callable[[], tuple[str, ...]] = lambda: ()
        self._open_line = open_line
        self._clock = clock
        self._sleep = sleep
        self._line: Line | None = None
        self._opening = asyncio.Lock()
        self._invitation: _Open | None = None
        self._seen: dict[str, datetime] = {}
        self._asked_at: datetime | None = None
        self._started = False
        self._joining = False
        self._asking: asyncio.Task[None] | None = None
        self._parting: asyncio.Task[None] | None = None
        self._news = asyncio.Event()
        # What else devices ask each other than to be let in and who is there, by name.
        self.answers: dict[str, Answer] = {}
        self.followers: list[Follower] = []

    # The service's side

    async def start(self) -> None:
        """Keeps in touch with the others from now on, if there are any."""
        self._started = True
        if not self._expects():
            return
        try:
            await self._line_up()
        except DeviceError as exc:
            # Groot works without the others, and it is tried again.
            log.warning("no connection to your other devices yet: %s", exc)
        self._keep_in_touch()

    async def close(self) -> None:
        self._started = False
        if self._asking is not None:
            self._asking.cancel()
            await asyncio.gather(self._asking, return_exceptions=True)
        if self._parting is not None:
            await asyncio.wait({self._parting})
        self._keep_seen()
        await self._hang_up_all()

    # What the user does

    def listing(self) -> DevicesView:
        now, can = self._clock(), self.can()
        invitation, waiting = self._current(), self._waiting()
        listed = self._store.listed()
        # What all of them can do says nothing about one.
        everywhere = set(can).intersection(*(device.can for device in listed))
        this = DeviceView(
            id=self._line.id if self._line else "",
            here=self._here,
            name=self._name,
            system=self._system,
            this=True,
            live=True,
            seen_at=now,
            battery=self._battery(),
            leads=self._leads,
            takes_work=self.takes_work,
            can=_in_words(can, everywhere),
        )
        others = [
            DeviceView(
                id=device.id,
                here=device.here,
                name=device.name,
                system=device.system,
                this=False,
                live=self.is_live(device.id, now),
                seen_at=self._seen.get(device.id, device.seen_at),
                battery=device.battery,
                leads=device.leads,
                takes_work=device.takes_work,
                can=_in_words(device.can, everywhere),
            )
            for device in listed
        ]
        order = self.in_order()
        found = sorted([this, *others], key=lambda device: order.index(device.here))
        return DevicesView(
            devices=found,
            waiting=[
                Newcomer(id=waiting.device, name=waiting.about.name, system=waiting.about.system)
            ]
            if waiting
            else [],
            inviting_until=invitation.until if invitation else None,
            was_removed=self._store.was_removed(),
            always_on=any(device.leads and not device.battery for device in found),
        )

    @property
    def inviting(self) -> bool:
        """Whether a code is out that another device may join with."""
        return self._current() is not None

    async def invite(self) -> str:
        """The code for adding a device. It works once, for ten minutes; an earlier one stops."""
        line = await self._line_up()
        contact = await line.contact()
        secret = secrets.token_urlsafe(24)
        self._invitation = _Open(secret, self._clock() + INVITATION_LASTS)
        self._keep_in_touch()
        return Invitation(device=line.id, secret=secret, contact=contact).code

    def decide(self, device: str, *, yes: bool) -> None:
        """The user's answer to a newcomer."""
        waiting = self._waiting()
        if waiting is None or waiting.device != device:
            raise DeviceError("no device by that id is waiting; it may have given up")
        if not yes:
            waiting.refused = True
            return
        self._store.note_added(self._here, None)
        self._store.note_added(waiting.about.here, self._clock())
        self._add(device, waiting.about)
        self._invitation = None
        self._store.note_was_removed(None)
        for follower in self.followers:
            follower.welcomes()
        log.info("device %s joined", device[:8])
        self._news.set()

    async def join(self, code: str, prepare: Prepare | None = None) -> str:
        """Joins the devices the code is from, once the user has said yes over there. What is
        here is prepared first: if that fails, this device stays on its own. The device it
        joined."""
        invitation = Invitation.read(code)
        if self._store.listed():
            raise DeviceError("this device already belongs with others; leave them first")
        if self._joining:
            raise DeviceError("this device is already waiting to be let in")
        self._joining, let_in, joined = True, False, False
        ask = partial(self._ask_inviter, invitation)
        try:
            await self._start_afresh()
            line = await self._line_up()
            while (hello := await self._knock(line, invitation)) is None:
                await self._sleep(KNOCK_EVERY)
            let_in = True
            if prepare is not None:
                await prepare(invitation.device, ask)
            for follower in self.followers:
                await follower.joins()
            self._add(invitation.device, hello.me)
            self._merge(hello)
            joined = True
        finally:
            self._joining = False
            if not joined:
                if let_in:
                    with contextlib.suppress(DeviceError):
                        await ask({"ask": LEAVE}, GOODBYE_SECONDS)
                await self._start_afresh()
        self._saw(invitation.device)
        for follower in self.followers:
            follower.heard(invitation.device, hello)
        self._keep_in_touch()
        self._news.set()
        return invitation.device

    async def remove(self, device: str) -> None:
        """Takes a device off the list, here at once and elsewhere as they hear of it."""
        if self._store.find(device) is None:
            raise DeviceError("no device by that id")
        self._drop(device)
        self._line_down(device)
        try:
            await self.ask_around()
        except DeviceError as exc:
            # It is off the list here: the others hear of that when there is a connection.
            log.warning("no connection to your other devices: %s", exc)
        await self._if_alone()

    async def leave(self) -> list[str]:
        """This device goes its own way. The names of those that couldn't be told."""
        others = self._store.listed()
        if not others:
            raise DeviceError("this device is the only one")
        line = await self._line_up()
        # On its own before anybody is told: one that knows it has left would answer a hello
        # as if the user had removed it.
        await self._forget_group()
        try:
            for follower in self.followers:
                await follower.left()
            await self._if_alone()
            told = await asyncio.gather(
                *(line.ask(d.id, d.contact, {"ask": LEAVE}, wait=HELLO_SECONDS) for d in others),
                return_exceptions=True,
            )
        finally:
            await line.close()
        return [d.name for d, how in zip(others, told, strict=True) if _failed(how)]

    # What the rest of Groot does with the others

    @property
    def name(self) -> str:
        return self._name

    @property
    def system(self) -> str:
        return self._system

    @property
    def here(self) -> str:
        """The name this device's data goes by."""
        return self._here

    async def id(self) -> str:
        """This device's key, by which the others know it."""
        return (await self._line_up()).id

    def others(self) -> list[Device]:
        return self._store.listed()

    def name_of(self, here: str) -> str:
        """What the user calls the device whose data goes by `here`."""
        if here == self._here:
            return self.name
        names = (device.name for device in self.others() if device.here == here)
        return next(names, "a device you removed")

    def live(self) -> list[Device]:
        """The others that are there right now."""
        now = self._clock()
        return [device for device in self._store.listed() if self.is_live(device.id, now)]

    async def is_there(self, device: str) -> bool:
        """Whether it can be asked something now. It is looked for first, unless everybody was
        asked a moment ago: nobody is to wait long for a device that is off."""
        now = self._clock()
        if self.is_live(device, now):
            return True
        if self._asked_at is None or not timedelta() <= now - self._asked_at < JUST_ASKED:
            try:
                await self.ask_around()
            except DeviceError as exc:
                log.warning("the other devices can't be asked: %s", exc)
        return self.is_live(device)

    def last_seen(self, device: str) -> datetime | None:
        """When it was last in touch, since this one started. None, too, when the clock has
        been set back since."""
        seen = self._seen.get(device)
        return seen if seen is not None and seen <= self._clock() else None

    def in_order(self) -> list[str]:
        """All the user's devices, in the order in which they become master: as the user put
        them, or else those without a battery first and then as they were added."""
        batteries = {device.here: device.battery for device in self._store.listed()}
        batteries[self._here] = self._battery()
        places = self._store.places()

        def key(here: str) -> tuple[bool, int, bool, str, str]:
            place, added = places.get(here, (None, UNKNOWN))
            return place is None, place or 0, batteries[here], added or "", here

        return sorted(batteries, key=key)

    def set_order(self, order: list[str]) -> None:
        """The user's order. Those it leaves out come after."""
        known = self.in_order()
        if len(set(order)) != len(order) or not set(order) <= set(known):
            raise DeviceError("the order must name your devices, each once")
        self._store.set_places([*order, *(here for here in known if here not in order)])

    async def ask(self, device: str, message: Message, *, wait: float) -> Message:
        """Asks another device something it has an answer for (`answers`)."""
        known = self._store.find(device)
        if known is None:
            raise DeviceError("no device by that id")
        line = await self._line_up()
        since = self._clock()
        asking = asyncio.ensure_future(line.ask(known.id, known.contact, message, wait=wait))
        try:
            while not (await asyncio.wait({asking}, timeout=STILL_THERE_EVERY))[0]:
                if self._is_gone(device, since):
                    raise DeviceUnreachable("it went away")
            return asking.result()
        finally:
            asking.cancel()

    def _is_gone(self, device: str, since: datetime) -> bool:
        """Whether nothing was heard of it for too long, and since it was asked something."""
        heard = max(since, self._seen.get(device, since))
        return self._clock() - heard >= LIVE_FOR

    # What other devices ask

    def admit(self, device: str) -> Admission:
        if self._store.is_removed(device):
            self._store.told(device, self._clock())
            return Admission.REMOVED
        if self._store.find(device) is not None or self._current() is not None:
            return Admission.YES
        return Admission.UNKNOWN

    async def answer(self, device: str, message: Message) -> Message:
        ask = message.get("ask")
        if ask == JOIN:
            return await self._answer_join(device, message)
        if self._store.find(device) is None:
            raise DeviceError("this is not one of the user's devices")
        match ask:
            case "hello":
                self._heard(device, _read_hello(message))
                return await self._hello()
            case "leave":
                # It closes the connection itself, once it has the answer.
                self._drop(device)
                self._store.told(device, self._clock())
                await self._if_alone()
                return {}
            case str() if (known := self.answers.get(ask)) is not None:
                return await known(device, message)
            case _:
                raise DeviceError("this device doesn't know that question; it may need an update")

    async def _answer_join(self, device: str, message: Message) -> Message:
        if self._store.find(device) is not None:
            return {"state": "yes", "format": FORMAT, **await self._hello()}
        invitation = self._current()
        given = str(message.get("secret", ""))
        if invitation is None or not secrets.compare_digest(
            given.encode(), invitation.secret.encode()
        ):
            raise DeviceError(CODE_IS_SPENT)
        now, knock = self._clock(), invitation.knock
        if knock is None or (knock.device != device and now - knock.at >= GONE_AFTER):
            try:
                about = About.model_validate(message.get("me"))
            except ValidationError:
                raise DeviceError("this device couldn't be read; it may need an update") from None
            if (older := _older(message, about.name, self._name)) is not None:
                raise DeviceError(f"“{older}” has {OLDER_GROOT}")
            self._forget_broken_off(about.here)
            if about.here in self.in_order():
                of = self.name_of(about.here)
                return {"state": "copy", "format": FORMAT, "of": of}
            knock = invitation.knock = _Knock(device, about, now)
        if knock.device != device:
            raise DeviceError(CODE_IS_SPENT)
        knock.at = now
        return {"state": "no" if knock.refused else "waiting", "format": FORMAT}

    def _forget_broken_off(self, here: str) -> None:
        """A device that was let in and never heard from since broke off then: this is the
        same one, trying again."""
        for device in self._store.listed():
            if device.here == here and device.seen_at is None and device.id not in self._seen:
                self._drop(device.id)

    # Keeping in touch

    async def ask_around(self) -> None:
        """Says hello to every other device, all at once."""
        others = self._store.listed()
        if not others:
            return
        line = await self._line_up()
        hello = await self._hello()
        heard = await asyncio.gather(*(self._say_hello(line, device, hello) for device in others))
        self._asked_at = self._clock()
        await self._if_alone()
        if not all(heard):
            if self._parting is None or self._parting.done():
                self._parting = asyncio.create_task(self._part(line))
            # Several hear of it at once, and those that follow stop what they had going, which
            # may be what heard of it: that ends the waiting, and never the parting.
            await asyncio.shield(self._parting)

    async def _part(self, line: Line) -> None:
        """The user removed this device on another one: it is on its own again."""
        if line is not self._line:
            # It has left them meanwhile, or belongs with others.
            return
        log.info("this device was removed from the others")
        await self._forget_group()
        self._store.note_was_removed(self._clock())
        try:
            for follower in self.followers:
                await follower.removed()
        finally:
            await line.close()

    async def _say_hello(self, line: Line, device: Device, hello: Message) -> bool:
        """False when `device` says that this one was removed."""
        since = self._clock()
        try:
            reply = await line.ask(device.id, device.contact, hello, wait=HELLO_SECONDS)
            # One that took longer came before this device slept, and says nothing of now.
            in_time = timedelta() <= self._clock() - since < LIVE_FOR
            if in_time and self._store.find(device.id) is not None:
                self._heard(device.id, _read_hello(reply))
        except DeviceRemoved:
            return False
        except (DeviceUnreachable, DeviceUnknown):
            # Asleep; or it hasn't heard of this one yet, and will from the others.
            pass
        except DeviceError as exc:
            log.warning("device %s: %s", device.id[:8], exc)
        return True

    def _keep_in_touch(self) -> None:
        if self._started and (self._asking is None or self._asking.done()):
            self._asking = asyncio.create_task(self._ask_forever())

    async def _ask_forever(self) -> None:
        while self._expects() or self._line is not None:
            self._news.clear()
            if not self._expects():
                # Looks once more: a code may be made meanwhile.
                await self._hang_up_all()
                continue
            try:
                await self._line_up()
                await self.ask_around()
            except DeviceError as exc:
                log.warning("no connection to your other devices: %s", exc)
            except Exception:
                log.exception("asking your other devices failed")
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(self._news.wait(), ASK_EVERY)

    def _expects(self) -> bool:
        """Whether anybody may call: the others, a newcomer, or one that was removed and
        has yet to hear of it."""
        return (
            bool(self._store.listed())
            or self._current() is not None
            or self._store.any_untold(self._clock() - TELL_FOR)
        )

    async def _hello(self) -> Message:
        hello = Hello(
            me=await self._about(),
            devices=tuple(self._store.listed()),
            removed=tuple(self._store.removed()),
            **{key: value for follower in self.followers for key, value in follower.says().items()},
        )
        return {"ask": HELLO, **hello.model_dump(mode="json")}

    async def _about(self) -> About:
        line = await self._line_up()
        contact = await line.contact()
        return About(
            name=self._name,
            system=self._system,
            contact=contact,
            here=self._here,
            battery=self._battery(),
            leads=self._leads,
            takes_work=self.takes_work,
            shows=self.shows,
            can=self.can(),
        )

    def _heard(self, device: str, hello: Hello) -> None:
        self._saw(device)
        self._add(device, hello.me)
        self._merge(hello)
        for follower in self.followers:
            follower.heard(device, hello)

    def _merge(self, hello: Hello) -> None:
        """Whom the other device knows and this one doesn't, and whom it knows to be removed."""
        this = self._line.id if self._line else ""
        for removed in hello.removed:
            if removed != this and not self._store.is_removed(removed):
                self._drop(removed)
                self._line_down(removed)
        for device in hello.devices:
            if device.id != this and self._store.find(device.id) is None:
                self._store.put(device.model_copy(update={"seen_at": None}))

    def _add(self, device: str, about: About) -> None:
        known = self._store.find(device)
        if known is not None and about == About(
            **known.model_dump(include=set(About.model_fields))
        ):
            return
        added = known.added_at if known else self._clock()
        self._store.put(Device(id=device, added_at=added, **about.model_dump()))

    def _drop(self, device: str) -> None:
        self._store.remove(device, self._clock())
        self._seen.pop(device, None)
        log.info("device %s was removed", device[:8])
        self._news.set()
        for follower in self.followers:
            follower.dropped(device)

    def _line_down(self, device: str) -> None:
        if self._line is not None:
            self._line.hang_up(device)

    async def _if_alone(self) -> None:
        if not self._store.listed():
            for follower in self.followers:
                await follower.alone()

    # Being there

    def _saw(self, device: str) -> None:
        self._seen[device] = self._clock()

    def is_live(self, device: str, now: datetime | None = None) -> bool:
        """Whether it was in touch just now."""
        seen = self._seen.get(device)
        return seen is not None and timedelta() <= (now or self._clock()) - seen < LIVE_FOR

    def _keep_seen(self) -> None:
        for device in self._store.listed():
            if (seen := self._seen.get(device.id)) is not None:
                self._store.put(device.model_copy(update={"seen_at": seen}))

    # The line and the key

    async def _knock(self, line: Line, invitation: Invitation) -> Hello | None:
        """The host's hello once the user has said yes; None while they haven't answered."""
        about = await self._about()
        message = {
            "ask": JOIN,
            "format": FORMAT,
            "secret": invitation.secret,
            "me": about.model_dump(mode="json"),
        }
        try:
            reply = await line.ask(
                invitation.device, invitation.contact, message, wait=KNOCK_SECONDS
            )
        except (DeviceUnknown, DeviceRemoved):
            raise DeviceError(CODE_IS_SPENT) from None
        except DeviceUnreachable:
            raise DeviceError(
                "the other device can't be reached; is it on, and are both online?"
            ) from None
        if (older := _older(reply, "the other device", "this device")) is not None:
            raise DeviceError(f"{older} has {OLDER_GROOT}")
        match reply.get("state"):
            case "yes":
                return _read_hello(reply)
            case "no":
                raise DeviceError("the user said no on the other device")
            case "copy":
                raise DeviceCopied(
                    f"this device goes by the same id as “{clean_name(str(reply.get('of', '')))}”,"
                    " as when its data was copied from there"
                )
            case _:
                return None

    async def _ask_inviter(self, invitation: Invitation, message: Message, wait: float) -> Message:
        line = await self._line_up()
        return await line.ask(invitation.device, invitation.contact, message, wait=wait)

    def _waiting(self) -> _Knock | None:
        """The newcomer the user has yet to answer, if it is still there."""
        invitation = self._current()
        knock = invitation.knock if invitation else None
        if knock is None or knock.refused or self._clock() - knock.at >= GONE_AFTER:
            return None
        return knock

    def _current(self) -> _Open | None:
        """The invitation, while its code still works."""
        if self._invitation is not None and self._clock() >= self._invitation.until:
            self._invitation = None
        return self._invitation

    async def _line_up(self) -> Line:
        async with self._opening:
            if self._line is None:
                self._line = await self._open_line(self._key(), self)
            return self._line

    def _key(self) -> bytes:
        """This device's private key, which never leaves it."""
        with contextlib.suppress(FileNotFoundError):
            key = self._key_path.read_bytes()
            if len(key) != KEY_BYTES:
                raise DeviceError(f"{self._key_path} is damaged; leave your devices and join again")
            return key
        key = secrets.token_bytes(KEY_BYTES)
        self._key_path.parent.mkdir(parents=True, exist_ok=True)
        # Owner-only from the first byte.
        fd = os.open(self._key_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "wb") as file:
            file.write(key)
        return key

    async def _start_afresh(self) -> None:
        """On its own, and under a new key when it next needs one."""
        line = await self._forget_group()
        if line is not None:
            await line.close()

    async def _forget_group(self) -> Line | None:
        """The same, with the line there was still open under the old key. All at once: a new
        one opened meanwhile is under the new key."""
        async with self._opening:
            line, self._line = self._line, None
            self._store.forget_all()
            self._seen.clear()
            self._invitation = None
            self._key_path.unlink(missing_ok=True)
        return line

    async def _hang_up_all(self) -> None:
        async with self._opening:
            line, self._line = self._line, None
        if line is not None:
            await line.close()


def _read_hello(message: Message) -> Hello:
    try:
        return Hello.model_validate(message)
    except ValidationError:
        raise DeviceError("a device said something unreadable; one may need an update") from None


def _older(message: Message, theirs: str, ours: str) -> str | None:
    """Which of two devices has too old a Groot to belong with the other, if one has."""
    given = message.get("format")
    if given == FORMAT:
        return None
    return ours if isinstance(given, int) and given > FORMAT else theirs


def _in_words(can: Iterable[str], everywhere: set[str]) -> list[str]:
    """The agents a device has, and the user's servers that don't work on every device."""
    agents = [name for agent, name in NAMES.items() if agent in can]
    only = [c.removeprefix(SERVER) for c in can if c.startswith(SERVER) and c not in everywhere]
    return agents + sorted(only)


def _failed(outcome: object) -> bool:
    """Whether it couldn't be told. One that calls it removed has heard it from another."""
    if isinstance(outcome, BaseException) and not isinstance(outcome, DeviceError):
        raise outcome
    return isinstance(outcome, DeviceError) and not isinstance(outcome, DeviceRemoved)
