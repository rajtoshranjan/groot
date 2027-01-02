"""Which device looks after what must happen once: timers, the chat app, renewing sign-ins.

It is one of the user's devices, no different from the others, serving as master for the
time being. Each device says in its hellos who that is, under a number that counts up with
every change; the highest number is right. When the master is gone, the next one in the
user's order takes over, and one that comes before it takes the role back once it has been
up for a while.

A device that slept can't know what happened meanwhile. So it does nothing that must happen
once until it has asked the others. And it renews no sign-in as long as another device may
have done so unseen: a spent one is refused, and could end the sign-in everywhere.
"""

import asyncio
import contextlib
import logging
from collections.abc import Awaitable, Callable, Coroutine
from dataclasses import replace
from datetime import datetime, timedelta
from typing import Any

from groot.core.devices import LIVE_FOR, Devices
from groot.domain.devices import Claim, Follower, Hello, Message
from groot.errors import DeviceError
from groot.storage.master import MasterState, MasterStore

log = logging.getLogger(__name__)

LEAD = "lead"
# Seconds between two looks at how things stand, and how long another may take to answer.
BEAT = 5.0
LEAD_SECONDS = 8.0
# A longer time than this between two beats means that the device slept.
SLEPT_AFTER = timedelta(seconds=20)
# How long the master may be gone before the next one takes over, and how much longer each
# further one waits for those before it.
TAKE_OVER_AFTER = timedelta(seconds=30)
EACH_WAITS = timedelta(seconds=20)
# How long a device has to be up before it takes the role back.
BACK_AFTER = timedelta(minutes=2)
# How long a device that woke looks for those who may have taken over.
LOOK_FOR = timedelta(seconds=45)
# How long it may take before it decides with what it has: what still comes is taken in beside.
CATCH_UP_SECONDS = 20.0
# How long one that gave up the role waits for the other to take it.
YIELDS_FOR = timedelta(seconds=30)


class Master(Follower):
    def __init__(
        self,
        devices: Devices,
        store: MasterStore,
        *,
        can_lead: bool,
        catch_up: Callable[[], Coroutine[Any, Any, None]],
        clock: Callable[[], datetime],
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ) -> None:
        self._devices = devices
        self._store = store
        self._can_lead = can_lead
        self._catch_up = catch_up
        self._clock = clock
        self._sleep = sleep
        self._here = devices.here
        self._state = store.read()
        # Whether something runs right now that must not be handed over half way.
        self.busy: Callable[[], bool] = lambda: False
        self._beat_at: datetime | None = None
        self._up_since = clock()
        self._settled = False
        self._holder_seen: datetime | None = None
        self._yields_until: datetime | None = None
        # Who was in touch since this device started or woke.
        self._reached: set[str] = set()
        # Whose data is all here since then.
        self._caught: set[str] = set()
        # What each of the others said last.
        self._claims: dict[str, Claim] = {}
        self._beating: asyncio.Task[None] | None = None
        self._settling: asyncio.Task[None] | None = None
        self._asking: asyncio.Task[None] | None = None
        self._beside: set[asyncio.Task[Any]] = set()
        self._changed = asyncio.Event()
        devices.followers.append(self)
        devices.answers[LEAD] = self._answer_lead

    async def start(self) -> None:
        if self._devices.others():
            self._keep_beating()

    async def close(self) -> None:
        tasks = [self._beating, self._settling, self._asking, *self._beside]
        # One of these may be what heard that this device is on its own now: it goes on.
        going = [task for task in tasks if task not in (None, asyncio.current_task())]
        for task in going:
            task.cancel()
        await asyncio.gather(*going, return_exceptions=True)
        self._beating = self._settling = self._asking = None

    # What the rest of Groot asks

    def leads(self) -> bool:
        """Whether what must happen once is this device's to do right now."""
        if not self._devices.others():
            return True
        return (
            self._state.holder == self._here
            and self._knows()
            and (self._yields_until is None or self._clock() >= self._yields_until)
        )

    async def left_to_this_device(self) -> bool:
        """Whether nobody else is there to do what must happen once. A device that can't be
        the master asks before it does something in its place: a phone, once its alarm rings."""
        if self.leads():
            return True
        try:
            await self._devices.ask_around()
        except DeviceError as exc:
            log.warning("the other devices can't be asked: %s", exc)
        return not any(device.leads for device in self._devices.live())

    async def while_leading(self, work: Callable[[], Coroutine[Any, Any, None]]) -> None:
        """Does `work` for as long as this device is the master, each time it is."""
        while True:
            await self._until(leads=True)
            task = asyncio.create_task(work())
            try:
                await self._until(leads=False)
            finally:
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)

    async def _until(self, *, leads: bool) -> None:
        while self.leads() != leads:
            self._changed.clear()
            # Alone it is only over once there is another device.
            wait = BEAT if self._devices.others() else None
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(self._changed.wait(), wait)

    def may_renew(self, kind: str) -> bool:
        """Whether this device renews that sign-in, and knows it has the newest."""
        if not self._devices.others():
            return True
        return self.leads() and (not self._state.stale or kind in self._state.fresh)

    async def find_out(self, wait: float) -> None:
        """Waits while this device, the master until now, asks the others how things stand
        after a start or a sleep: until it has, it can't say what it may do."""
        if self._beating is None or self._state.holder != self._here:
            return
        with contextlib.suppress(TimeoutError):
            async with asyncio.timeout(wait):
                while not self._knows():
                    self._changed.clear()
                    await self._changed.wait()

    def _knows(self) -> bool:
        now = self._clock()
        awake = self._beat_at is not None and _within(SLEPT_AFTER, self._beat_at, now)
        return self._settled and awake

    def waits_for(self) -> list[str]:
        """Whom this device has to hear from before it renews a sign-in, by name."""
        others = self._devices.others()
        if self._state.overtaken:
            missing = frozenset(d.here for d in others) - self._caught
        else:
            missing = self._missing()
        return [d.name for d in others if d.here in missing] or [d.name for d in others]

    def signed_in(self, kind: str) -> None:
        """The user signed in here just now: nobody has a newer one."""
        if self._state.stale:
            self._keep(replace(self._state, fresh=self._state.fresh | {kind}))

    @property
    def holder(self) -> str:
        """The master, by the name its data goes by. Empty while nobody is known to be it."""
        return self._state.holder if self._devices.others() else self._here

    @property
    def term(self) -> int:
        return self._state.term

    # What the devices tell

    def says(self) -> dict[str, Any]:
        state = self._state
        ago: float | None = None
        if state.holder == self._here:
            ago = 0.0 if self._settled else None
        elif (seen := self._seen_directly()) is not None:
            ago = max((self._clock() - seen).total_seconds(), 0.0)
        return {
            "master": Claim(
                term=state.term,
                holder=state.holder,
                stale=state.stale,
                fresh=tuple(sorted(state.fresh)),
                seen_ago=ago,
            )
        }

    def heard(self, device: str, hello: Hello) -> None:
        self._keep_beating()
        self._reached.add(hello.me.here)
        claim = hello.master
        if claim is None:
            return
        self._claims[device] = claim
        if (claim.term, claim.holder) > (self._state.term, self._state.holder):
            if self._state.holder == self._here:
                log.info("another device is the master now")
            self._holder_seen = None
            state = self._state
            overtaken = state.overtaken or state.stale
            self._keep(replace(state, term=claim.term, holder=claim.holder, overtaken=overtaken))
        if claim.holder == self._state.holder and claim.seen_ago is not None:
            seen = self._clock() - timedelta(seconds=claim.seen_ago)
            self._holder_seen = max(seen, self._holder_seen or seen)

    def caught_up(self, device: str, since: datetime) -> None:
        """All that `device` has is here now, its sign-ins too."""
        if since < self._up_since:
            # It was asked before this one slept, and may have renewed one meanwhile.
            return
        others = {other.id: other.here for other in self._devices.others()}
        claim = self._claims.get(device)
        if claim is None or device not in others:
            return
        self._caught.add(others[device])
        if not self._state.stale:
            return
        if not claim.stale or self._caught >= set(others.values()):
            self._has_the_newest()
        else:
            self._keep(replace(self._state, fresh=self._state.fresh | set(claim.fresh)))

    def dropped(self, device: str) -> None:
        self._claims.pop(device, None)

    def welcomes(self) -> None:
        if not self._state.holder:
            # It has been on its own until now.
            self._claim()
        self._keep_beating()

    async def joins(self) -> None:
        # Who the master is, the others know: it wasn't this device.
        self._keep(MasterState(stale=True, overtaken=True))
        self._holder_seen = None

    async def alone(self) -> None:
        await self.close()
        self._settled = False
        self._beat_at = None
        self._keep(MasterState(term=self._state.term))
        self._changed.set()

    async def removed(self) -> None:
        # Who the master was there is nothing to those it is with next.
        await self.alone()

    # The beat

    def _keep_beating(self) -> None:
        self._changed.set()
        if self._beating is None or self._beating.done():
            self._beating = asyncio.create_task(self._beat_forever())

    async def _beat_forever(self) -> None:
        while self._devices.others():
            try:
                self.beat()
            except Exception:
                log.exception("looking after who is the master failed")
            await self._sleep(BEAT)

    def beat(self) -> None:
        now = self._clock()
        if self._beat_at is None or not _within(SLEPT_AFTER, self._beat_at, now):
            self._woke(now)
        self._beat_at = now
        if self._settled:
            self._decide(now)

    def _woke(self, now: datetime) -> None:
        """Started, slept, or the clock was set: others may have gone on without this device,
        and no time from before counts."""
        slept = self._beat_at is not None
        state = self._state
        followed = state.holder not in ("", self._here)
        self._keep(
            replace(
                state,
                stale=state.stale or followed or bool(state.holder and state.witnesses),
                overtaken=state.overtaken or followed,
                # What nobody else has had cannot have been renewed by another.
                fresh=state.fresh if slept and not self._reached else frozenset(),
            )
        )
        self._up_since = now
        self._settled = False
        self._holder_seen = self._yields_until = None
        self._reached.clear()
        self._caught.clear()
        if self._settling is not None:
            self._settling.cancel()
        self._settling = asyncio.create_task(self._settle(now + LOOK_FOR))

    async def _settle(self, until: datetime) -> None:
        """Asks the others how things stand, before anything is decided here."""
        try:
            await self._look_around(until)
            # Never cut off: a device may be put away half way, and nobody would lead meanwhile.
            catching_up = self._do(self._catch_up())
            await asyncio.wait({catching_up}, timeout=CATCH_UP_SECONDS)
            if catching_up.done():
                catching_up.result()
        except Exception:
            # It goes on with what it knows, or nobody would do what must happen once.
            log.exception("catching up with the other devices failed")
        self._settled = True
        if self._knows():
            # Not when it slept meanwhile: the next beat finds that out, and asks again.
            self._decide(self._clock())
        self._changed.set()

    async def _look_around(self, until: datetime) -> None:
        while True:
            await self._tell()
            if self._state.holder != self._here or not self._missing():
                return
            if self._clock() >= until:
                return
            await self._sleep(BEAT)

    def _missing(self) -> frozenset[str]:
        """Who may know of another master, and wasn't in touch since this device woke."""
        others = self._devices.others()
        if all(device.here in self._reached for device in others if device.leads):
            # Only these could have taken over, and each has said whether it did.
            return frozenset()
        # One that never leads may have given the newest sign-ins to one that then took over.
        return (self._state.witnesses & {device.here for device in others}) - self._reached

    def _decide(self, now: datetime) -> None:
        state = self._state
        if state.holder == self._here:
            if state.stale and not state.overtaken and not self._missing():
                # It slept, and none of those who could have taken over has.
                self._has_the_newest()
            self._note_witnesses()
            return
        order = self._devices.in_order()
        seen = max(filter(None, (self._seen_directly(), self._holder_seen)), default=None)
        if seen is not None and _within(LIVE_FOR, seen, now):
            if self._comes_before(self._here, state.holder, order) and (
                now - self._up_since >= BACK_AFTER
            ):
                self._ask_to_lead(state.holder)
            return
        if not self._can_lead:
            return
        live = {device.here for device in self._devices.live() if device.leads}
        ahead = sum(name in live for name in order[: order.index(self._here)])
        gone_for = now - max(filter(None, (seen, self._up_since)))
        if gone_for >= TAKE_OVER_AFTER + ahead * EACH_WAITS:
            self._claim()

    def _claim(self) -> None:
        log.info("this device is the master now")
        self._yields_until = None
        self._keep(replace(self._state, term=self._state.term + 1, holder=self._here))
        self._note_witnesses()
        self._do(self._tell())

    async def _tell(self) -> None:
        try:
            await self._devices.ask_around()
        except DeviceError as exc:
            log.warning("the other devices can't be asked: %s", exc)

    def _note_witnesses(self) -> None:
        """Who is there now could take over from here on."""
        if self._state.stale:
            return
        there = frozenset(device.here for device in self._devices.live())
        if there != self._state.witnesses:
            self._keep(replace(self._state, witnesses=there))

    # Handing over

    def _comes_before(self, one: str, other: str, order: list[str]) -> bool:
        """Whether `one` is to be the master rather than `other`."""
        can = {device.here: device.leads for device in self._devices.others()}
        can[self._here] = self._can_lead
        if other not in order or not can.get(one, False):
            return False
        return not can.get(other, False) or order.index(one) < order.index(other)

    def _ask_to_lead(self, holder: str) -> None:
        if self._asking is None or self._asking.done():
            self._asking = asyncio.create_task(self._take_back(holder))

    async def _take_back(self, holder: str) -> None:
        device = next((d.id for d in self._devices.others() if d.here == holder), None)
        if device is None:
            return
        try:
            reply = await self._devices.ask(device, {"ask": LEAD}, wait=LEAD_SECONDS)
        except DeviceError:
            return
        if reply.get("yes") is True:
            # With all that the other one did until now.
            await self._catch_up()
            self._claim()

    async def _answer_lead(self, device: str, message: Message) -> Message:
        asking = next((d.here for d in self._devices.others() if d.id == device), "")
        if (
            not self.leads()
            or self.busy()
            or not self._comes_before(asking, self._here, self._devices.in_order())
        ):
            return {"yes": False}
        self._yields_until = self._clock() + YIELDS_FOR
        return {"yes": True}

    # Below

    def _seen_directly(self) -> datetime | None:
        """When the master itself was last in touch with this device."""
        holder = next((d for d in self._devices.others() if d.here == self._state.holder), None)
        return self._devices.last_seen(holder.id) if holder else None

    def _has_the_newest(self) -> None:
        """Of every sign-in."""
        self._keep(replace(self._state, stale=False, overtaken=False, fresh=frozenset()))

    def _keep(self, state: MasterState) -> None:
        if state != self._state:
            self._state = state
            self._store.keep(state)

    def _do(self, work: Coroutine[Any, Any, None]) -> asyncio.Task[None]:
        task = asyncio.create_task(work)
        self._beside.add(task)
        task.add_done_callback(self._beside.discard)
        return task


def _within(limit: timedelta, since: datetime, now: datetime) -> bool:
    """Whether that was less than `limit` ago, and not in a future the clock was set back from."""
    return timedelta() <= now - since < limit
