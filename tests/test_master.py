"""One device at a time looks after what must happen once (core/master.py)."""

import asyncio
from collections.abc import AsyncIterator, Callable, Coroutine, Sequence
from contextlib import asynccontextmanager
from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest

from groot.core.devices import Devices
from groot.core.master import Master
from groot.storage.database import connect
from groot.storage.devices import DeviceStore
from groot.storage.master import MasterStore
from tests.fake_network import Network, device

pytestmark = pytest.mark.anyio


class Box:
    """One device, with its time and hellos given by the test."""

    def __init__(
        self, network: Network, folder: Path, name: str, *, battery: bool, can_lead: bool
    ) -> None:
        self.name = name
        self.network = network
        self.folder = folder
        self.up = True
        self.busy = False
        self.caught_up = 0
        self.store = DeviceStore(connect(folder / name / "groot.db"))
        self.devices: Devices = device(network, folder, name, battery=battery, can_lead=can_lead)
        self.master = self.new_master(can_lead)

    def new_master(
        self, can_lead: bool = True, catch_up: Callable[[], Coroutine[Any, Any, None]] | None = None
    ) -> Master:
        master = Master(
            self.devices,
            MasterStore(connect(self.folder / self.name / "groot.db")),
            can_lead=can_lead,
            catch_up=catch_up or self._catch_up,
            clock=lambda: self.network.now,
            sleep=self._sleep,
        )
        master.busy = lambda: self.busy
        return master

    async def _sleep(self, seconds: float) -> None:
        """By the network's clock, and for as long as the device itself sleeps."""
        until = self.network.passed + seconds
        while self.network.passed < until or not self.up:
            await self.network.moved.wait()

    async def _catch_up(self) -> None:
        self.caught_up += 1
        for other in self.devices.live():
            self.master.caught_up(other.id, self.network.now)


async def go(boxes: Sequence[Box], seconds: float, *, every: float = 5.0) -> None:
    """Time passes, with a hello every few seconds from each device that is up."""
    for step in range(round(seconds / every)):
        boxes[0].network.later(seconds=every)
        for box in boxes:
            if box.up and step % 2 == 0:
                await box.devices.ask_around()
        for _ in range(30):
            await asyncio.sleep(0)


async def sleeps(box: Box) -> None:
    box.up = False
    box.network.away.add(await box.devices.id())


async def wakes(box: Box, *, online: bool = True) -> None:
    box.up = True
    if online:
        box.network.away.discard(await box.devices.id())


def leading(boxes: Sequence[Box]) -> list[str]:
    return [box.name for box in boxes if box.up and box.master.leads()]


@asynccontextmanager
async def group(
    folder: Path, *names: str, batteries: Sequence[str] = (), never: Sequence[str] = ()
) -> AsyncIterator[list[Box]]:
    network = Network()
    boxes = [
        Box(network, folder, name, battery=name in batteries, can_lead=name not in never)
        for name in names
    ]
    try:
        for box in boxes[1:]:
            code = await boxes[0].devices.invite()
            joining = asyncio.create_task(box.devices.join(code))
            while not joining.done():
                await asyncio.sleep(0)
                for newcomer in boxes[0].devices.listing().waiting:
                    boxes[0].devices.decide(newcomer.id, yes=True)
            await joining
        for box in boxes:
            for number, name in enumerate(names):
                added = network.now + timedelta(seconds=number) if number else None
                box.store.note_added(f"{name}-data", added)
            await box.master.start()
        await go(boxes, 15)
        yield boxes
    finally:
        for box in boxes:
            await box.master.close()
            await box.devices.close()


async def test_alone_a_device_looks_after_everything(tmp_path: Path) -> None:
    # Arrange
    box = Box(Network(), tmp_path, "mac", battery=True, can_lead=False)

    # Act
    await box.master.start()

    # Assert
    assert box.master.leads()
    assert box.master.may_renew("chatgpt")
    assert box.network.lines == {}


async def test_it_starts_with_the_device_the_code_came_from(tmp_path: Path) -> None:
    # Act
    async with group(tmp_path, "mac", "pi", "office") as boxes:
        # Assert
        assert leading(boxes) == ["mac"]
        assert {box.master.holder for box in boxes} == {"mac-data"}


async def test_a_device_that_was_removed_starts_its_own_group_as_master(tmp_path: Path) -> None:
    async with group(tmp_path, "mac", "pi") as boxes:
        # Arrange
        mac, pi = boxes
        await mac.devices.remove(await pi.devices.id())
        await pi.devices.ask_around()

        # Act
        code = await pi.devices.invite()
        joining = asyncio.create_task(mac.devices.join(code))
        while not joining.done():
            await asyncio.sleep(0)
            for newcomer in pi.devices.listing().waiting:
                pi.devices.decide(newcomer.id, yes=True)
        await joining

        # Assert
        assert {box.master.holder for box in boxes} == {"pi-data"}


async def test_a_device_that_wakes_to_hear_it_was_removed_forgets_the_master(
    tmp_path: Path,
) -> None:
    async with group(tmp_path, "mac", "pi") as boxes:
        # Arrange
        mac, pi = boxes
        await sleeps(pi)
        await mac.devices.remove(await pi.devices.id())
        mac.network.later(seconds=60)
        await wakes(pi)

        # Act
        for _ in range(12):
            # Nobody asks but the master itself, as it wakes.
            mac.network.later(seconds=5)
            for _ in range(30):
                await asyncio.sleep(0)

        # Assert
        assert pi.devices.others() == []
        assert MasterStore(connect(tmp_path / "pi" / "groot.db")).read().holder == ""


async def test_one_without_a_battery_takes_over_after_two_minutes(tmp_path: Path) -> None:
    async with group(tmp_path, "mac", "pi", batteries=["mac"]) as boxes:
        # Act
        await go(boxes, 90)
        before = leading(boxes)
        await go(boxes, 60)

        # Assert
        assert before == ["mac"]
        assert leading(boxes) == ["pi"]


async def test_the_next_one_takes_over_when_the_master_is_gone(tmp_path: Path) -> None:
    async with group(tmp_path, "mac", "pi", "office") as boxes:
        # Arrange
        await sleeps(boxes[0])

        # Act
        await go(boxes, 25)
        too_early = leading(boxes)
        await go(boxes, 60)

        # Assert
        assert too_early == []
        assert leading(boxes) == ["pi"]


async def test_at_no_time_do_two_lead_when_one_comes_back(tmp_path: Path) -> None:
    async with group(tmp_path, "mac", "pi") as boxes:
        # Arrange
        await sleeps(boxes[0])
        await go(boxes, 100)
        await wakes(boxes[0])

        # Act
        seen = []
        for _ in range(50):
            await go(boxes, 5)
            seen.append(leading(boxes))

        # Assert
        assert all(len(names) <= 1 for names in seen)
        assert seen[0] == ["pi"]
        assert seen[-1] == ["mac"]


async def test_a_device_that_just_woke_does_not_think_it_still_leads(tmp_path: Path) -> None:
    async with group(tmp_path, "mac", "pi") as boxes:
        # Arrange
        mac = boxes[0]
        await sleeps(mac)
        await go(boxes, 100)

        # Act
        await wakes(mac)

        # Assert
        assert mac.master.holder == "mac-data"
        assert not mac.master.leads()


async def test_a_short_wake_changes_nothing(tmp_path: Path) -> None:
    async with group(tmp_path, "mac", "pi") as boxes:
        # Arrange
        mac = boxes[0]
        await sleeps(mac)
        await go(boxes, 100)

        # Act
        for _ in range(3):
            await wakes(mac)
            await go(boxes, 45)
            await sleeps(mac)
            await go(boxes, 60)

        # Assert
        assert leading(boxes) == ["pi"]


async def test_the_role_is_not_given_up_during_a_job(tmp_path: Path) -> None:
    async with group(tmp_path, "mac", "pi", batteries=["mac"]) as boxes:
        # Arrange
        boxes[0].busy = True
        await go(boxes, 200)
        during = leading(boxes)

        # Act
        boxes[0].busy = False
        await go(boxes, 15)

        # Assert
        assert during == ["mac"]
        assert leading(boxes) == ["pi"]


async def test_the_user_decides_who_comes_first(tmp_path: Path) -> None:
    async with group(tmp_path, "mac", "pi", "office") as boxes:
        # Act
        for box in boxes:
            box.devices.set_order(["office-data", "mac-data", "pi-data"])
        await go(boxes, 150)

        # Assert
        assert leading(boxes) == ["office"]


async def test_a_device_the_user_said_no_to_never_leads(tmp_path: Path) -> None:
    async with group(tmp_path, "mac", "pi", never=["pi"]) as boxes:
        # Act
        await sleeps(boxes[0])
        await go(boxes, 300)

        # Assert
        assert leading(boxes) == []


async def test_a_phones_alarm_is_left_to_the_master_while_that_is_there(tmp_path: Path) -> None:
    # Arrange
    async with group(tmp_path, "mac", "phone", never=["phone"]) as boxes:
        mac, phone = boxes
        await go(boxes, 60)
        # Act
        with_the_mac = await phone.master.left_to_this_device()
        await sleeps(mac)
        phone.network.later(seconds=60)
        without_it = await phone.master.left_to_this_device()

    # Assert
    assert (with_the_mac, without_it) == (False, True)


async def test_cut_off_each_side_has_one_and_afterwards_there_is_one(tmp_path: Path) -> None:
    async with group(tmp_path, "mac", "pi") as boxes:
        # Arrange
        mac, pi = boxes
        cut = await pi.devices.id()
        pi.network.away.add(cut)
        await go(boxes, 120)
        apart = leading(boxes)

        # Act
        pi.network.away.discard(cut)
        await go(boxes, 20)

        # Assert
        assert apart == ["mac", "pi"]
        assert len(leading(boxes)) == 1
        assert mac.master.holder == pi.master.holder


async def test_one_that_sees_the_master_through_another_does_not_take_over(tmp_path: Path) -> None:
    async with group(tmp_path, "mac", "pi", "office") as boxes:
        # Arrange
        mac, pi, _ = boxes
        blocked = {await mac.devices.id(), await pi.devices.id()}
        pi.network.apart.append(blocked)

        # Act
        await go(boxes, 120)

        # Assert
        assert leading(boxes) == ["mac"]


async def test_a_restart_is_no_reason_to_lead_with_a_lower_number(tmp_path: Path) -> None:
    async with group(tmp_path, "mac", "pi") as boxes:
        # Arrange
        mac, pi = boxes
        await sleeps(mac)
        await go(boxes, 100)

        # Act
        await pi.master.close()
        pi.master = pi.new_master()
        await pi.master.start()
        await go(boxes, 60)

        # Assert
        assert leading(boxes) == ["pi"]
        assert pi.master.term == 2


async def test_a_removed_master_is_replaced(tmp_path: Path) -> None:
    async with group(tmp_path, "mac", "pi", "office") as boxes:
        # Act
        await boxes[1].devices.remove(await boxes[0].devices.id())
        await go(boxes[1:], 60)

        # Assert
        assert leading(boxes[1:]) == ["pi"]


async def test_alone_again_it_leads_at_once(tmp_path: Path) -> None:
    async with group(tmp_path, "mac", "pi") as boxes:
        # Act
        await boxes[1].devices.leave()

        # Assert
        assert boxes[0].master.leads()
        assert boxes[1].master.leads()


# Renewing sign-ins


async def test_only_the_master_renews(tmp_path: Path) -> None:
    async with group(tmp_path, "mac", "pi") as boxes:
        # Assert
        assert [box.master.may_renew("chatgpt") for box in boxes] == [True, False]


async def test_one_that_watched_the_master_go_renews_in_its_place(tmp_path: Path) -> None:
    async with group(tmp_path, "mac", "pi") as boxes:
        # Act
        await sleeps(boxes[0])
        await go(boxes, 100)

        # Assert
        assert boxes[1].master.may_renew("chatgpt")


async def test_one_that_comes_back_alone_leads_but_does_not_renew(tmp_path: Path) -> None:
    async with group(tmp_path, "mac", "pi") as boxes:
        # Arrange
        mac, pi = boxes
        await sleeps(pi)
        await go(boxes, 300)
        await sleeps(mac)

        # Act
        await wakes(pi)
        await go(boxes, 120)

        # Assert
        assert pi.master.leads()
        assert not pi.master.may_renew("chatgpt")
        assert pi.master.waits_for() == ["mac"]


async def test_the_last_master_renews_when_nobody_saw_it_go(tmp_path: Path) -> None:
    async with group(tmp_path, "mac", "pi") as boxes:
        # Arrange
        mac, pi = boxes
        await sleeps(pi)
        await go(boxes, 300)
        await sleeps(mac)
        mac.network.later(hours=8)

        # Act
        await wakes(mac)
        await go(boxes, 60)

        # Assert
        assert mac.master.may_renew("chatgpt")


async def test_the_last_master_waits_for_those_who_saw_it_go(tmp_path: Path) -> None:
    async with group(tmp_path, "mac", "pi") as boxes:
        # Arrange
        mac, pi = boxes
        await sleeps(mac)
        await go(boxes, 100)
        await sleeps(pi)

        # Act
        await wakes(mac)
        await go(boxes, 120)
        alone = mac.master.may_renew("chatgpt")
        await wakes(pi)
        await go(boxes, 60)

        # Assert
        assert not alone
        assert sum(box.master.may_renew("chatgpt") for box in boxes) == 1


async def test_a_master_that_slept_waits_for_none_that_could_not_take_over(tmp_path: Path) -> None:
    async with group(tmp_path, "mac", "pi", never=["pi"]) as boxes:
        # Arrange
        mac, pi = boxes
        await sleeps(mac)
        await go(boxes, 100)
        await sleeps(pi)

        # Act
        await wakes(mac)
        await go(boxes, 60)

        # Assert
        assert mac.master.may_renew("chatgpt")


async def test_a_master_that_slept_goes_by_those_who_could_have_taken_over(tmp_path: Path) -> None:
    async with group(tmp_path, "mac", "office", "pi", never=["pi"]) as boxes:
        # Arrange: they all sleep, and the pi stays away.
        mac, office, _ = boxes
        for box in boxes:
            await sleeps(box)
        mac.network.later(hours=8)

        # Act
        await wakes(mac)
        await wakes(office)
        await go(boxes, 60)

        # Assert
        assert mac.master.may_renew("chatgpt")


async def test_one_that_never_leads_is_waited_for_when_another_may_have_met_it(
    tmp_path: Path,
) -> None:
    async with group(tmp_path, "mac", "office", "pi", never=["pi"]) as boxes:
        # Arrange: the office gets the newest sign-ins from the pi, and takes over.
        mac, office, pi = boxes
        await sleeps(office)
        await go(boxes, 60)
        await sleeps(mac)
        await wakes(office)
        await go(boxes, 120)
        renewed_there = office.master.may_renew("chatgpt")
        await sleeps(office)
        await sleeps(pi)

        # Act
        await wakes(mac)
        await go(boxes, 120)

        # Assert
        assert renewed_there
        assert mac.master.leads()
        assert not mac.master.may_renew("chatgpt")
        assert mac.master.waits_for() == ["pi"]


async def test_one_that_joined_and_lost_the_others_does_not_renew(tmp_path: Path) -> None:
    async with group(tmp_path, "mac", "pi") as boxes:
        # Arrange
        mac, pi = boxes
        await sleeps(mac)
        await pi.master.joins()

        # Act
        await go(boxes, 200)

        # Assert
        assert pi.master.leads()
        assert not pi.master.may_renew("chatgpt")


async def missed_by_two(boxes: list[Box]) -> None:
    """Only the office saw how things went on; then it sleeps and the others wake."""
    mac, pi, office = boxes
    await sleeps(mac)
    await sleeps(pi)
    await go(boxes, 200)
    await sleeps(office)
    await wakes(pi)
    await go(boxes, 120)
    await wakes(mac)


async def test_one_that_missed_it_all_learns_nothing_from_another_that_did(tmp_path: Path) -> None:
    async with group(tmp_path, "mac", "pi", "office") as boxes:
        # Arrange
        _, pi, office = boxes
        await missed_by_two(boxes)

        # Act
        await go(boxes, 30)
        pi.master.caught_up(await boxes[0].devices.id(), boxes[0].network.now)
        led, renewed = leading(boxes), pi.master.may_renew("chatgpt")
        waited_for = pi.master.waits_for()
        await wakes(office)
        await go(boxes, 20)
        pi.master.caught_up(await office.devices.id(), boxes[0].network.now)

        # Assert
        assert (led, renewed) == (["pi"], False)
        assert waited_for == ["office"]
        assert pi.master.may_renew("chatgpt")


async def test_that_it_missed_something_is_known_after_a_restart(tmp_path: Path) -> None:
    async with group(tmp_path, "mac", "pi", "office") as boxes:
        # Arrange
        _, pi, _ = boxes
        await missed_by_two(boxes)
        await pi.master.close()
        pi.devices.followers.remove(pi.master)

        # Act
        pi.master = pi.new_master()
        await pi.master.start()
        await go(boxes, 60)

        # Assert
        assert leading(boxes) == ["pi"]
        assert not pi.master.may_renew("chatgpt")


async def test_a_master_that_was_replaced_needs_the_data_of_the_one_that_did(
    tmp_path: Path,
) -> None:
    async with group(tmp_path, "mac", "pi") as boxes:
        # Arrange: they meet only for a moment, too short to fetch anything.
        async def fetches_nothing() -> None:
            return None

        mac, pi = boxes
        await mac.master.close()
        mac.devices.followers.remove(mac.master)
        mac.master = mac.new_master(catch_up=fetches_nothing)
        await mac.master.start()
        await go(boxes, 20)
        await sleeps(mac)
        await go(boxes, 100)
        await wakes(mac)
        await go(boxes, 10)
        await sleeps(pi)
        await go(boxes, 100)
        led = leading(boxes)

        # Act
        await wakes(pi)
        await mac.devices.ask_around()
        after_a_hello = mac.master.may_renew("chatgpt")
        mac.master.caught_up(await pi.devices.id(), boxes[0].network.now)

        # Assert
        assert led == ["mac"]
        assert not after_a_hello
        assert mac.master.may_renew("chatgpt")


async def test_what_was_asked_for_before_a_sleep_says_nothing_of_afterwards(tmp_path: Path) -> None:
    async with group(tmp_path, "mac", "pi") as boxes:
        # Arrange: the mac sleeps while it takes in what the pi sent.
        mac, pi = boxes
        asked = mac.network.now
        await sleeps(pi)
        mac.network.later(hours=8)
        await go(boxes, 60)
        led = leading(boxes)

        # Act
        mac.master.caught_up(await pi.devices.id(), asked)
        after_the_old = mac.master.may_renew("chatgpt")
        mac.master.caught_up(await pi.devices.id(), mac.network.now)

        # Assert
        assert led == ["mac"]
        assert not after_the_old
        assert mac.master.may_renew("chatgpt")


async def test_one_that_sleeps_while_it_catches_up_asks_again(tmp_path: Path) -> None:
    async with group(tmp_path, "mac", "pi") as boxes:
        # Arrange: it is put away half way, and the pi is gone when it wakes.
        mac, pi = boxes
        going, done = asyncio.Event(), asyncio.Event()

        async def takes_long() -> None:
            going.set()
            await done.wait()

        await mac.master.close()
        mac.devices.followers.remove(mac.master)
        mac.master = mac.new_master(catch_up=takes_long)
        await mac.master.start()
        await going.wait()

        # Act
        await sleeps(pi)
        mac.network.later(hours=8)
        done.set()
        await go(boxes, 60)

        # Assert
        assert leading(boxes) == ["mac"]
        assert not mac.master.may_renew("chatgpt")


async def test_those_that_are_left_have_the_newest_there_is(tmp_path: Path) -> None:
    async with group(tmp_path, "mac", "pi", "office") as boxes:
        # Arrange: the one that saw it is no longer one of them.
        mac, pi, office = boxes
        await missed_by_two(boxes)
        await go(boxes, 20)

        # Act
        await pi.devices.remove(await office.devices.id())
        pi.master.caught_up(await mac.devices.id(), boxes[0].network.now)

        # Assert
        assert pi.master.may_renew("chatgpt")


async def test_a_new_sign_in_here_can_be_renewed_here(tmp_path: Path) -> None:
    async with group(tmp_path, "mac", "pi") as boxes:
        # Arrange
        mac, pi = boxes
        await sleeps(pi)
        await go(boxes, 60)
        await sleeps(mac)
        await wakes(pi)
        await go(boxes, 120)

        # Act
        pi.master.signed_in("chatgpt")

        # Assert
        assert pi.master.may_renew("chatgpt")
        assert not pi.master.may_renew("mcp jira")


async def test_a_new_sign_in_is_known_to_be_the_newest_where_it_goes(tmp_path: Path) -> None:
    async with group(tmp_path, "mac", "pi", "office") as boxes:
        # Arrange: both have been away, and only the office saw how things went on.
        mac, pi, office = boxes
        await sleeps(mac)
        await sleeps(pi)
        await go(boxes, 200)
        await sleeps(office)
        await wakes(mac)
        await wakes(pi)
        await go(boxes, 120)

        # Act
        pi.master.signed_in("chatgpt")
        await go(boxes, 20)
        mac.master.caught_up(await pi.devices.id(), boxes[0].network.now)

        # Assert
        assert leading(boxes) == ["mac"]
        assert mac.master.may_renew("chatgpt")
        assert not mac.master.may_renew("mcp jira")


@pytest.mark.parametrize("seen", [False, True])
async def test_after_a_sleep_a_new_sign_in_is_the_newest_unless_another_device_got_it(
    tmp_path: Path, seen: bool
) -> None:
    async with group(tmp_path, "mac", "pi", "office") as boxes:
        # Arrange: only the office, which stays away, saw how things went on.
        mac, pi, office = boxes
        await sleeps(mac)
        await sleeps(pi)
        await go(boxes, 200)
        await sleeps(office)
        await wakes(pi)
        await go(boxes, 120)
        pi.master.signed_in("chatgpt")
        if seen:
            await wakes(mac)
            await go(boxes, 30)
            await sleeps(mac)
        await sleeps(pi)
        await go(boxes, 60)

        # Act
        await wakes(pi)
        await go(boxes, 120)

        # Assert
        assert leading(boxes) == ["pi"]
        assert pi.master.may_renew("chatgpt") is not seen


# What goes wrong on the way


async def test_a_copy_that_fails_does_not_keep_a_device_from_leading(tmp_path: Path) -> None:
    async with group(tmp_path, "mac", "pi") as boxes:
        # Arrange
        mac, _ = boxes

        async def fails() -> None:
            raise ValueError("something nobody thought of")

        await mac.master.close()
        mac.master = mac.new_master(catch_up=fails)

        # Act
        await mac.master.start()
        await go(boxes, 20)

        # Assert
        assert leading(boxes) == ["mac"]


@pytest.mark.parametrize("hours", [1, -1])
async def test_a_clock_that_is_set_anew_leaves_one_master(tmp_path: Path, hours: int) -> None:
    async with group(tmp_path, "mac", "pi") as boxes:
        # Act
        boxes[0].network.set_clock(hours=hours)
        seen = []
        for _ in range(20):
            await go(boxes, 5)
            seen.append(leading(boxes))

        # Assert
        assert all(len(names) <= 1 for names in seen)
        assert seen[-1] == ["mac"]


async def test_a_master_that_goes_after_the_clock_was_set_back_is_replaced(tmp_path: Path) -> None:
    async with group(tmp_path, "mac", "pi") as boxes:
        # Arrange
        await sleeps(boxes[0])
        boxes[0].network.set_clock(hours=-1)

        # Act
        await go(boxes, 100)

        # Assert
        assert leading(boxes) == ["pi"]


async def test_what_only_one_may_do_stops_when_another_takes_the_role(tmp_path: Path) -> None:
    async with group(tmp_path, "mac", "pi", batteries=["mac"]) as (mac, pi):
        # Arrange
        on: list[str] = []

        def work(name: str) -> Callable[[], Coroutine[Any, Any, None]]:
            async def stays() -> None:
                on.append(name)
                try:
                    await asyncio.Event().wait()
                finally:
                    on.remove(name)

            return stays

        doing = [asyncio.create_task(box.master.while_leading(work(box.name))) for box in (mac, pi)]
        await go([mac, pi], 5)
        first = list(on)

        # Act
        await go([mac, pi], 180)
        await asyncio.sleep(0.05)

        # Assert
        assert first == ["mac"]
        assert leading([mac, pi]) == ["pi"]
        assert on == ["pi"]
        for task in doing:
            task.cancel()
        await asyncio.gather(*doing, return_exceptions=True)


async def test_a_master_leads_though_one_it_catches_up_with_goes_away(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Arrange: the phone said hello and was put away before it had answered more.
    async with group(tmp_path, "pi", "phone", never=["phone"]) as (pi, phone):
        await go([pi, phone], 60)
        hung = asyncio.Event()

        async def never_done() -> None:
            hung.set()
            await asyncio.Event().wait()

        master = pi.new_master(catch_up=never_done)

        # Act
        monkeypatch.setattr("groot.core.master.CATCH_UP_SECONDS", 0.01)
        await master.start()
        await hung.wait()
        await asyncio.sleep(0.05)
        leads = master.leads()
        await master.close()

        # Assert
        assert leads
