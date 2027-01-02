"""Renewing the sign-ins the user's devices share: the master does it, the others ask it."""

import asyncio
import logging
from collections import Counter
from collections.abc import Awaitable, Callable, Collection

from groot.config import Settings
from groot.core.devices import Devices
from groot.core.master import Master
from groot.domain.devices import Device, Message
from groot.domain.signins import Renew
from groot.errors import DeviceError, GrootError, SignInElsewhere
from groot.llm import chatgpt_auth
from groot.storage.database import connect
from groot.storage.master import MasterStore

log = logging.getLogger(__name__)

RENEW = "renew"
# Seconds the master may take, which asks a service elsewhere.
RENEW_SECONDS = 20.0
# Seconds this device, when it is the master, may need after a sleep to know that it still is.
WAKING_SECONDS = 20.0
# Seconds between two looks at whether a sign-in can be renewed again.
LOOK_EVERY = 10.0
# One that was tried in vain is left for twice as many looks each time, up to ten minutes.
MOST_LOOKS = 60


def only_others_renew(settings: Settings) -> bool:
    """Whether what the user's devices share can be renewed by the others alone: on a phone,
    and on a computer that slept while they went on without it and hasn't heard from them
    since. It then lasts here until a while after they go off."""
    if not settings.shared_settings_path.exists():
        return False
    if not settings.can_be_master:
        return True
    conn = connect(settings.db_path)
    try:
        return MasterStore(conn).read().stale
    finally:
        conn.close()


def borrows_chatgpt(settings: Settings) -> bool:
    return chatgpt_auth.uses_shared(settings) and only_others_renew(settings)


class SignIns:
    def __init__(
        self,
        devices: Devices,
        master: Master,
        *,
        share: Callable[[], Awaitable[None]],
        fetch: Callable[[str], Awaitable[None]],
    ) -> None:
        """`share` takes in what was just written to a file here, and `fetch` brings all that
        another device has (core/sync.py)."""
        self._devices = devices
        self._master = master
        self._share = share
        self._fetch = fetch
        self._how: dict[str, Renew] = {}
        devices.answers[RENEW] = self._answer

    def renews(self, kind: str, how: Renew) -> None:
        self._how[kind] = how

    async def renewed_elsewhere(self, kind: str) -> bool:
        if not self._master.may_renew(kind):
            await self._master.find_out(WAKING_SECONDS)
        if self._master.may_renew(kind):
            return False
        renews = await self._master_there()
        if renews is None:
            missing = " or ".join(self._master.waits_for())
            raise SignInElsewhere(
                f"the sign-in may have been renewed on {missing}, which can't be reached now. "
                "Turn it on, or sign in on this device"
            )
        try:
            await self._devices.ask(renews.id, {"ask": RENEW, "kind": kind}, wait=RENEW_SECONDS)
        except DeviceError as exc:
            # It may have started only just now itself.
            raise SignInElsewhere(f"{renews.name} renews the sign-in: {exc}") from None
        await self._fetch(renews.id)
        return True

    async def get_back(
        self, kinds: Collection[str], sleep: Callable[[float], Awaitable[None]] = asyncio.sleep
    ) -> None:
        """Waits until one of these works again, which couldn't be renewed when Groot started."""
        failed, rests = Counter[str](), Counter[str]()
        while True:
            for kind in kinds:
                if rests[kind]:
                    rests[kind] -= 1
                    continue
                renews = self._master_by_name()
                if self._master.may_renew(kind) or (renews and self._devices.is_live(renews.id)):
                    try:
                        if not await self.renewed_elsewhere(kind):
                            await self._how[kind]()
                    except GrootError as exc:
                        log.warning("the %s sign-in can't be renewed yet: %s", kind, exc)
                        failed[kind] += 1
                        rests[kind] = min(2 ** failed[kind] - 1, MOST_LOOKS)
                    else:
                        return
            await sleep(LOOK_EVERY)

    async def _master_there(self) -> Device | None:
        """The device that renews them, once it is known to be there. Raises SignInElsewhere
        when it isn't. None while that is nobody but this one, which can't yet."""
        renews = self._master_by_name()
        if renews is not None and not await self._devices.is_there(renews.id):
            # Asked just now, the others may have named the one that took over.
            renews = self._master_by_name()
        if renews is None or self._devices.is_live(renews.id):
            return renews
        raise SignInElsewhere(
            f"{renews.name} renews the sign-in, and can't be reached now. "
            "Turn it on, or sign in on this device"
        )

    def _master_by_name(self) -> Device | None:
        holder = self._master.holder
        return next((d for d in self._devices.others() if d.here == holder), None)

    def certain(self) -> bool:
        return len(self._devices.live()) == len(self._devices.others())

    async def _answer(self, device: str, message: Message) -> Message:
        kind = str(message.get("kind"))
        how = self._how.get(kind)
        if how is None:
            raise DeviceError("it isn't used there")
        if not self._master.may_renew(kind):
            raise DeviceError("it doesn't for now; try again in a minute")
        try:
            await how()
        except GrootError as exc:
            raise DeviceError(str(exc)) from None
        await self._share()
        return {}
