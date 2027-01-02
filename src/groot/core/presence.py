"""Which of the user's devices they used last: that is where Groot speaks up by itself.

Used means that they asked something there or, on a Mac, touched the keyboard or the mouse.
Only how long ago is ever told to the other devices, when one of them has something to say:
nothing of what was done, and nothing that was asked.
"""

import asyncio
import re
import sys
from collections.abc import Awaitable, Callable
from datetime import datetime, timedelta

from groot.core.devices import Devices
from groot.core.events import UserMessage
from groot.domain.devices import Device, Message
from groot.errors import DeviceError

USED = "used"
# After this long nobody knows where the user is.
LATELY = timedelta(minutes=10)
# A reminder doesn't wait longer than this for a device that is slow to answer.
USED_SECONDS = 2.0
# What the user's phone asks as (docs/always-on.md): they aren't at the device it asks.
PHONE = "phone"
# What goes on with a question after a yes on a card, which may be another device's.
CARD = "card"
_IOREG = ("/usr/sbin/ioreg", "-c", "IOHIDSystem", "-r", "-k", "HIDIdleTime", "-d", "1")
_IDLE = re.compile(rb'"HIDIdleTime" = (\d+)')


async def hands_off() -> float | None:
    """Seconds since the keyboard or the mouse was touched, on a machine that tells."""
    if sys.platform != "darwin":
        return None
    try:
        asked = await asyncio.create_subprocess_exec(
            *_IOREG, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL
        )
        said, _ = await asked.communicate()
    except OSError:
        return None
    found = _IDLE.search(said)
    return int(found[1]) / 1e9 if found else None


class Presence:
    def __init__(
        self,
        devices: Devices,
        *,
        clock: Callable[[], datetime],
        idle: Callable[[], Awaitable[float | None]] = hands_off,
    ) -> None:
        self._devices = devices
        self._clock = clock
        self._idle = idle
        self._asked_at: datetime | None = None
        devices.answers[USED] = self._answer

    def asked(self, event: UserMessage) -> None:
        """A question says that the user is here, unless it came from a chat, a phone, a
        card or another machine that speaks for this one."""
        elsewhere = event.device is not None and event.device != self._devices.here
        if not (event.away or elsewhere or event.client in (PHONE, CARD)):
            self._asked_at = self._clock()

    async def since(self) -> float | None:
        """Seconds since the user was last at this device. None: not since Groot started."""
        times = [await self._idle()]
        if self._asked_at is not None:
            times.append(max((self._clock() - self._asked_at).total_seconds(), 0.0))
        return min((ago for ago in times if ago is not None), default=None)

    async def lately(self) -> list[Device | None]:
        """The devices used in the last few minutes, the last one first. None is this one."""
        others = self._devices.live()
        found = await asyncio.gather(self.since(), *(self._ask(device) for device in others))
        used = [
            (ago, place, device)
            for place, (ago, device) in enumerate(zip(found, [None, *others], strict=True))
            if ago is not None and ago < LATELY.total_seconds()
        ]
        return [device for _, _, device in sorted(used, key=lambda one: one[:2])]

    async def _ask(self, device: Device) -> float | None:
        try:
            reply = await self._devices.ask(device.id, {"ask": USED}, wait=USED_SECONDS)
        except DeviceError:
            return None
        ago = reply.get("ago")
        return float(ago) if isinstance(ago, int | float) and ago >= 0 else None

    async def _answer(self, device: str, message: Message) -> Message:
        return {"ago": await self.since()}
