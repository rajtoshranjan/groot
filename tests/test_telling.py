"""Where Groot speaks up by itself, when the user has several devices (core/telling.py)."""

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

import pytest

from groot.core.events import EventResult, UserMessage
from groot.core.finished import Finished
from groot.core.presence import Presence
from groot.core.telling import Telling
from groot.domain.devices import Message
from groot.errors import DeviceError, NotifyError
from groot.notify.base import Notifier, NullNotifier
from tests.fake_network import Network, device, until
from tests.test_jobs import RecordingNotifier

pytestmark = pytest.mark.anyio


class Banners(RecordingNotifier):
    down = False

    async def _deliver(self, title: str, body: str) -> None:
        if self.down:
            raise NotifyError("no screen")
        await super()._deliver(title, body)


class Spot:
    """One of the user's devices, with banners and a client that tells answers."""

    def __init__(
        self,
        network: Network,
        folder: Path,
        name: str,
        *,
        shows: bool = True,
        where: str = "used",
        chosen: tuple[str, ...] = (),
        discord: Notifier | None = None,
    ) -> None:
        self.network = network
        self.banners = Banners()
        # Seconds since somebody touched it, on one that can tell.
        self.idle: float | None = None
        here: Notifier = self.banners if shows else NullNotifier()
        self.devices = device(network, folder, name, shows=here.enabled)
        self.presence = Presence(self.devices, clock=lambda: network.now, idle=self._idle)
        self.finished = Finished()
        self.telling = Telling(
            self.devices,
            self.presence,
            self.finished,
            here=here,
            once=discord or NullNotifier(),
            where=where,
            chosen=chosen,
        )

    async def _idle(self) -> float | None:
        return self.idle

    def use(self) -> None:
        self.presence.asked(UserMessage(text="hello", client="cli"))

    @property
    def sent(self) -> list[tuple[str, str]]:
        return self.banners.sent


@asynccontextmanager
async def spots(network: Network, *found: Spot) -> AsyncIterator[None]:
    try:
        for spot in found[1:]:
            code = await found[0].devices.invite()
            joining = asyncio.create_task(spot.devices.join(code))
            while not joining.done():
                await asyncio.sleep(0)
                for newcomer in found[0].devices.listing().waiting:
                    found[0].devices.decide(newcomer.id, yes=True)
            await joining
        for spot in (*found, *found):
            await spot.devices.ask_around()
        yield
    finally:
        for spot in found:
            await spot.telling.close()
            await spot.devices.close()


RING = ("Reminder", "Call Ariel")


async def test_it_is_told_where_the_user_was_last(tmp_path: Path) -> None:
    # Arrange
    network = Network()
    mac, pi, desk = (Spot(network, tmp_path, name) for name in ("mac", "pi", "desk"))
    async with spots(network, mac, pi, desk):
        mac.use()
        network.later(seconds=5)
        pi.use()

        # Act
        await mac.telling.send(*RING)

    # Assert
    assert (mac.sent, pi.sent, desk.sent) == ([], [RING], [])


async def test_touching_the_keyboard_counts_as_use(tmp_path: Path) -> None:
    # Arrange
    network = Network()
    mac, pi = Spot(network, tmp_path, "mac"), Spot(network, tmp_path, "pi")
    async with spots(network, mac, pi):
        mac.idle = 3
        pi.use()
        network.later(seconds=20)

        # Act
        await pi.telling.send(*RING)

    # Assert
    assert (mac.sent, pi.sent) == ([RING], [])


async def test_when_nothing_was_used_lately_all_of_them_tell(tmp_path: Path) -> None:
    # Arrange
    network = Network()
    mac, pi = Spot(network, tmp_path, "mac"), Spot(network, tmp_path, "pi")
    async with spots(network, mac, pi):
        mac.use()
        network.later(minutes=11)
        await mac.devices.ask_around()

        # Act
        await mac.telling.send(*RING)
        await mac.telling.announce("Reminder: Call Ariel")
        await until(lambda: bool(pi.banners.spoken))

    # Assert
    assert (mac.sent, pi.sent) == ([RING], [RING])
    assert mac.banners.spoken == pi.banners.spoken == ["Reminder: Call Ariel"]


@pytest.mark.parametrize(
    ("where", "chosen", "told"),
    [
        ("everywhere", (), ["mac", "pi", "desk"]),
        ("chosen", ("Desk", "nowhere"), ["desk"]),
        # A chosen one that isn't there can't be waited for.
        ("chosen", ("attic",), ["mac", "pi", "desk"]),
    ],
)
async def test_the_user_can_choose_where(
    tmp_path: Path, where: str, chosen: tuple[str, ...], told: list[str]
) -> None:
    # Arrange
    network = Network()
    found = {
        name: Spot(network, tmp_path, name, where=where, chosen=chosen)
        for name in ("mac", "pi", "desk")
    }
    async with spots(network, *found.values()):
        found["mac"].use()

        # Act
        await found["mac"].telling.send(*RING)

    # Assert
    assert [name for name, spot in found.items() if spot.sent] == told


async def test_one_that_cant_show_it_is_passed_over(tmp_path: Path) -> None:
    # Arrange
    network = Network()
    mac = Spot(network, tmp_path, "mac")
    pi = Spot(network, tmp_path, "pi", shows=False)
    async with spots(network, mac, pi):
        pi.use()

        # Act
        await pi.telling.send(*RING)

    # Assert
    assert mac.sent == [RING]
    assert pi.telling.enabled


async def test_when_the_one_in_use_fails_the_others_tell(tmp_path: Path) -> None:
    # Arrange
    network = Network()
    mac, pi = Spot(network, tmp_path, "mac"), Spot(network, tmp_path, "pi")
    async with spots(network, mac, pi):
        pi.use()
        pi.banners.down = True

        # Act
        await mac.telling.send(*RING)

    # Assert
    assert mac.sent == [RING]


async def test_a_device_without_banners_knows_whether_another_has_them(tmp_path: Path) -> None:
    # Arrange
    network = Network()
    pi, mac = Spot(network, tmp_path, "pi", shows=False), Spot(network, tmp_path, "mac")
    alone = pi.telling.enabled

    # Act
    async with spots(network, pi, mac):
        together = pi.telling.enabled
        network.later(seconds=60)
        asleep = pi.telling.enabled

    # Assert
    assert (alone, together, asleep) == (False, True, False)


async def test_nobody_told_is_an_error_so_it_is_tried_again(tmp_path: Path) -> None:
    # Arrange
    network = Network()
    mac, pi = Spot(network, tmp_path, "mac"), Spot(network, tmp_path, "pi")
    async with spots(network, mac, pi):
        mac.banners.down = pi.banners.down = True

        # Act & Assert
        with pytest.raises(NotifyError, match="no screen"):
            await mac.telling.send(*RING)


async def test_the_chat_app_gets_it_once(tmp_path: Path) -> None:
    # Arrange
    network = Network()
    discord = Banners()
    mac = Spot(network, tmp_path, "mac", discord=discord)
    pi = Spot(network, tmp_path, "pi", discord=discord)
    async with spots(network, mac, pi):
        # Act
        await mac.telling.send(*RING)

    # Assert
    assert discord.sent == [RING]
    assert (mac.sent, pi.sent) == ([RING], [RING])


async def test_with_one_device_all_is_as_before(tmp_path: Path) -> None:
    # Arrange
    network = Network()
    mac = Spot(network, tmp_path, "mac", where="chosen", chosen=("pi",))
    off = Spot(network, tmp_path, "off", shows=False)
    async with spots(network, mac):
        # Act
        await mac.telling.send(*RING)
        await mac.telling.announce("Reminder: Call Ariel")

    # Assert
    assert mac.sent == [RING]
    assert mac.banners.spoken == ["Reminder: Call Ariel"]
    assert (mac.telling.enabled, off.telling.enabled) == (True, False)
    assert network.lines == {}


@pytest.mark.parametrize(
    "message",
    [
        UserMessage(text="hi", client="discord", away=True),
        UserMessage(text="hi", client="phone"),
        # A yes, which may have been said on another device.
        UserMessage(text="Yes, open it", client="card"),
        # A machine that only listens and speaks for this one.
        UserMessage(text="hi", client="voice", device="0" * 32),
    ],
)
async def test_a_question_from_elsewhere_says_nothing_of_this_device(
    tmp_path: Path, message: UserMessage
) -> None:
    # Arrange
    network = Network()
    mac = Spot(network, tmp_path, "mac")

    # Act
    mac.presence.asked(message)

    # Assert
    assert await mac.presence.since() is None


ANSWER = EventResult(request_id="r1", answer="It is 92.", outcome="ok")


async def listens(spot: Spot) -> None:
    await spot.finished.next(spot.devices.here, after=None, wait=0)


async def test_a_finished_answer_goes_where_the_user_is_now(tmp_path: Path) -> None:
    # Arrange
    network = Network()
    mac, pi = Spot(network, tmp_path, "mac"), Spot(network, tmp_path, "pi")
    async with spots(network, mac, pi):
        await listens(pi)
        mac.use()
        network.later(seconds=10)
        pi.use()

        # Act
        await mac.finished.tell(ANSWER, device="mac-data", question="The dollar", client="voice")
        there = await pi.finished.next("pi-data", after=None, wait=1)
        here = await mac.finished.next("mac-data", after=None, wait=0)

    # Assert
    assert there is not None
    assert (there.question, there.result.answer) == ("The dollar", "It is 92.")
    assert here is None


@pytest.mark.parametrize("why", ["used here last", "nobody tells it there", "asked in a chat"])
async def test_a_finished_answer_else_stays_where_it_was_asked(tmp_path: Path, why: str) -> None:
    # Arrange
    network = Network()
    mac, pi = Spot(network, tmp_path, "mac"), Spot(network, tmp_path, "pi")
    asked = "chat" if why == "asked in a chat" else "mac-data"
    async with spots(network, mac, pi):
        if why != "nobody tells it there":
            await listens(pi)
        pi.use()
        network.later(seconds=5)
        if why == "used here last":
            mac.use()

        # Act
        await mac.finished.tell(ANSWER, device=asked, question="The dollar", client="voice")
        here = await mac.finished.next(asked, after=None, wait=0)

    # Assert
    assert here is not None


async def test_a_slow_device_does_not_hold_up_a_reminder(tmp_path: Path) -> None:
    # Arrange
    network = Network()
    mac, pi = Spot(network, tmp_path, "mac"), Spot(network, tmp_path, "pi")

    async def refuses(_: str, __: Message) -> Message:
        raise DeviceError("busy")

    async with spots(network, mac, pi):
        pi.devices.answers["used"] = refuses
        mac.use()

        # Act
        await mac.telling.send(*RING)

    # Assert
    assert (mac.sent, pi.sent) == ([RING], [])
