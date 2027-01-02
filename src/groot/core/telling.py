"""Where Groot speaks up by itself: reminders, briefings, and answers that took long.

The master sends what is due. With one device it does so as ever; with several, the text
goes to the one the user used last, or to all of them when that was a while ago and nobody
knows where they are. The user can choose *everywhere* or some of their devices instead. A
device that can't show it is passed over, and when none of those meant can be reached, the
others tell. The user's chat app gets each message once, from the master.
"""

import asyncio
import logging
from collections.abc import Awaitable, Callable, Sequence

from pydantic import ValidationError

from groot.core.devices import Devices
from groot.core.finished import Finished, FinishedWork
from groot.core.presence import Presence
from groot.domain.devices import Device, Message
from groot.errors import DeviceError, NotifyError
from groot.notify.base import Notifier

log = logging.getLogger(__name__)

NOTIFY, FINISHED = "notify", "finished"
# How long another device may take to show something.
SHOW_SECONDS = 15.0
EVERYWHERE, CHOSEN = "everywhere", "chosen"


class Telling(Notifier):
    name = "your devices"

    def __init__(
        self,
        devices: Devices,
        presence: Presence,
        finished: Finished,
        *,
        here: Notifier,
        once: Notifier,
        where: str,
        chosen: Sequence[str],
    ) -> None:
        """`here` shows something on this device, `once` is the user's chat app. `where` and
        `chosen` are the settings `notify_where` and `notify_devices`."""
        self._devices = devices
        self._presence = presence
        self._finished = finished
        self._here = here
        self._once = once
        self._where = where
        self._chosen = {name.casefold() for name in chosen}
        self._beside: set[asyncio.Task[None]] = set()
        devices.answers[NOTIFY] = self._answer_notify
        devices.answers[FINISHED] = self._answer_finished
        finished.hand_over = self._hand_over

    async def close(self) -> None:
        going = tuple(self._beside)
        for task in going:
            task.cancel()
        await asyncio.gather(*going, return_exceptions=True)

    @property
    def enabled(self) -> bool:
        return self._here.enabled or self._once.enabled or any(self._showing())

    @property
    def enabled_later(self) -> bool:
        """Whether one of the user's devices that is away could show something."""
        return any(device.shows for device in self._devices.others())

    # What jobs send

    async def _deliver(self, title: str, body: str) -> None:
        why: list[str] = []

        async def show(device: Device | None) -> bool:
            if device is None:
                return await self._sent(self._here, title, body, why)
            return await self._ask(device, {"title": title, "body": body})

        told, sent = await asyncio.gather(
            self._tell(show), self._sent(self._once, title, body, why)
        )
        if not (told or sent):
            raise NotifyError("; ".join(why) or "none of your devices could show it")

    async def _speak(self, text: str) -> None:
        async def say(device: Device | None) -> bool:
            if device is None:
                await self._here.announce(text)
                return True
            return await self._ask(device, {"aloud": text})

        await self._tell(say)

    async def _tell(self, how: Callable[[Device | None], Awaitable[bool]]) -> bool:
        """Whether the user was told where they are, or else anywhere."""
        every = self._showing()
        first = await self._meant(every)
        if any(await asyncio.gather(*(how(device) for device in first))):
            return True
        rest = [device for device in every if device not in first]
        return any(await asyncio.gather(*(how(device) for device in rest)))

    def _showing(self) -> list[Device | None]:
        """Those that are there and can show something. None is this one."""
        here: list[Device | None] = [None] if self._here.enabled else []
        return [*here, *(device for device in self._devices.live() if device.shows)]

    async def _meant(self, every: list[Device | None]) -> list[Device | None]:
        if len(every) < 2 or self._where == EVERYWHERE:
            return every
        if self._where == CHOSEN:
            names = [device.name if device else self._devices.name for device in every]
            pairs = zip(every, names, strict=True)
            return [device for device, name in pairs if name.casefold() in self._chosen] or every
        return [device for device in await self._presence.lately() if device in every][:1] or every

    async def _sent(self, by: Notifier, title: str, body: str, why: list[str]) -> bool:
        try:
            await by.send(title, body)
        except NotifyError as exc:
            log.warning("a notification couldn't be shown: %s", exc)
            why.append(str(exc))
            return False
        return by.enabled

    async def _ask(self, device: Device, told: Message) -> bool:
        try:
            reply = await self._devices.ask(device.id, {"ask": NOTIFY, **told}, wait=SHOW_SECONDS)
        except DeviceError as exc:
            log.warning("device %s wasn't told: %s", device.id[:8], exc)
            return False
        return reply.get("shown") is True

    async def _answer_notify(self, device: str, message: Message) -> Message:
        if aloud := str(message.get("aloud", "")):
            # Saying it takes a while: nobody waits for that.
            task = asyncio.create_task(self._here.announce(aloud))
            self._beside.add(task)
            task.add_done_callback(self._said)
            return {"shown": True}
        title, body = str(message.get("title", "")), str(message.get("body", ""))
        return {"shown": await self._sent(self._here, title, body, [])}

    def _said(self, task: asyncio.Task[None]) -> None:
        self._beside.discard(task)
        if not task.cancelled() and (exc := task.exception()) is not None:
            log.warning("a reminder wasn't read aloud (%s)", type(exc).__name__)

    # Answers that took long

    async def _hand_over(self, work: FinishedWork, device: str) -> bool:
        """Whether another device tells it: the user asked here, and has turned to that one."""
        if device != self._devices.here or not self._devices.live():
            return False
        for other in await self._presence.lately():
            if other is None:
                return False
            told = {"ask": FINISHED, "work": work.model_dump(mode="json")}
            try:
                reply = await self._devices.ask(other.id, told, wait=SHOW_SECONDS)
            except DeviceError:
                continue
            if reply.get("taken") is True:
                return True
        return False

    async def _answer_finished(self, device: str, message: Message) -> Message:
        here = self._devices.here
        if not self._finished.listening(here):
            return {"taken": False}
        try:
            work = FinishedWork.model_validate(message.get("work"))
        except ValidationError:
            raise DeviceError("an answer couldn't be read; one may need an update") from None
        self._finished.keep(work, device=here)
        return {"taken": True}
