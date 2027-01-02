"""Devices of one user: joining with a code, who is trusted, who is live, and removing."""

import asyncio
import stat
from pathlib import Path
from typing import Any

import pytest

from groot.core.devices import (
    ASK_EVERY,
    GONE_AFTER,
    INVITATION_LASTS,
    TELL_FOR,
    Devices,
    this_machine,
)
from groot.domain.devices import FORMAT, Admission, Answers, Contact, Follower, Invitation, Message
from groot.errors import DeviceCopied, DeviceError, DeviceUnreachable
from tests.fake_network import FakeLine, Network, device, until

pytestmark = pytest.mark.anyio


async def let_in(host: Devices, *, yes: bool = True) -> None:
    """The user answers, on `host`, whoever knocks first."""
    await until(lambda: bool(host.listing().waiting))
    host.decide(host.listing().waiting[0].id, yes=yes)


async def join(host: Devices, newcomer: Devices) -> None:
    code = await host.invite()
    await asyncio.gather(newcomer.join(code), let_in(host))


def names(devices: Devices) -> list[str]:
    return sorted(d.name for d in devices.listing().devices if not d.this)


async def ids(devices: Devices) -> dict[str, str]:
    return {d.name: d.id for d in devices.listing().devices}


def test_code_brings_back_the_invitation() -> None:
    # Arrange
    invitation = Invitation(
        device="ab" * 32,
        secret="s" * 32,
        contact=Contact(relay="https://relay.test/", addresses=("10.0.0.2:5000",)),
    )

    # Act
    read = Invitation.read(f"  {invitation.code}\n")

    # Assert
    assert read == invitation


@pytest.mark.parametrize("code", ["", "hello", "groot-", "groot-e30", "groot-%%%"])
def test_what_is_not_a_code_is_refused_in_plain_words(code: str) -> None:
    # Act & Assert
    with pytest.raises(DeviceError, match="isn't a code"):
        Invitation.read(code)


async def test_newcomer_and_host_know_each_other_after_a_yes(tmp_path: Path) -> None:
    # Arrange
    network = Network()
    laptop, desktop = device(network, tmp_path, "laptop"), device(network, tmp_path, "desktop")

    # Act
    await join(laptop, desktop)

    # Assert
    assert names(laptop) == ["desktop"]
    assert names(desktop) == ["laptop"]


async def test_nobody_joins_without_the_users_yes(tmp_path: Path) -> None:
    # Arrange
    network = Network()
    laptop, desktop = device(network, tmp_path, "laptop"), device(network, tmp_path, "desktop")
    code = await laptop.invite()

    # Act
    with pytest.raises(DeviceError, match="said no"):
        await asyncio.gather(desktop.join(code), let_in(laptop, yes=False))

    # Assert
    assert names(laptop) == names(desktop) == []


async def test_the_user_sees_who_knocks_before_saying_yes(tmp_path: Path) -> None:
    # Arrange
    network = Network()
    laptop = device(network, tmp_path, "laptop")
    desktop = device(network, tmp_path, "desktop", system="macOS")
    code = await laptop.invite()

    # Act
    joining = asyncio.create_task(desktop.join(code))
    await until(lambda: bool(laptop.listing().waiting))
    waiting = laptop.listing().waiting

    # Assert
    assert [(w.name, w.system) for w in waiting] == [("desktop", "macOS")]
    assert names(laptop) == []
    joining.cancel()


async def test_code_runs_out(tmp_path: Path) -> None:
    # Arrange
    network = Network()
    laptop, desktop = device(network, tmp_path, "laptop"), device(network, tmp_path, "desktop")
    code = await laptop.invite()
    network.now += INVITATION_LASTS

    # Act & Assert
    with pytest.raises(DeviceError, match="no longer works"):
        await desktop.join(code)


async def test_code_works_for_one_device_only(tmp_path: Path) -> None:
    # Arrange
    network = Network()
    laptop, desktop, other = (device(network, tmp_path, n) for n in ("laptop", "desktop", "other"))
    code = await laptop.invite()
    first = asyncio.create_task(desktop.join(code))
    await until(lambda: bool(laptop.listing().waiting))

    # Act & Assert
    with pytest.raises(DeviceError, match="no longer works"):
        await other.join(code)
    assert [w.name for w in laptop.listing().waiting] == ["desktop"]
    first.cancel()


async def test_guessed_secret_never_reaches_the_user(tmp_path: Path) -> None:
    # Arrange
    laptop = device(Network(), tmp_path, "laptop")
    real = Invitation.read(await laptop.invite())
    asked = {"ask": "join", "format": FORMAT, "me": {"name": "desktop", "system": "Linux"}}

    # Act
    with pytest.raises(DeviceError, match="no longer works"):
        await laptop.answer("cd" * 32, {**asked, "secret": "x" * len(real.secret)})
    guessed = laptop.listing().waiting
    await laptop.answer("cd" * 32, {**asked, "secret": real.secret})

    # Assert
    assert guessed == []
    assert [w.name for w in laptop.listing().waiting] == ["desktop"]


async def test_stranger_is_heard_only_while_a_code_is_out(tmp_path: Path) -> None:
    # Arrange
    network, stranger = Network(), "cd" * 32
    laptop = device(network, tmp_path, "laptop")

    # Act
    before = laptop.admit(stranger)
    await laptop.invite()
    meanwhile = laptop.admit(stranger)
    network.now += INVITATION_LASTS
    after = laptop.admit(stranger)

    # Assert
    assert (before, meanwhile, after) == (Admission.UNKNOWN, Admission.YES, Admission.UNKNOWN)


async def test_stranger_may_only_ask_to_join(tmp_path: Path) -> None:
    # Arrange
    network = Network()
    laptop = device(network, tmp_path, "laptop")
    await laptop.invite()

    # Act & Assert
    with pytest.raises(DeviceError, match="not one of"):
        await laptop.answer("cd" * 32, {"ask": "hello", "devices": [], "removed": []})


async def test_name_from_another_machine_cannot_hold_control_characters(tmp_path: Path) -> None:
    # Arrange
    network = Network()
    laptop = device(network, tmp_path, "laptop")
    desktop = device(network, tmp_path, "desk\x1b[2Jtop")

    # Act
    await join(laptop, desktop)

    # Assert
    assert names(laptop) == ["desk[2Jtop"]


async def test_third_device_is_known_to_all(tmp_path: Path) -> None:
    # Arrange
    network = Network()
    laptop, desktop, pi = (device(network, tmp_path, n) for n in ("laptop", "desktop", "pi"))
    await join(laptop, desktop)

    # Act
    await join(desktop, pi)
    await desktop.ask_around()

    # Assert
    assert names(laptop) == ["desktop", "pi"]
    assert names(pi) == ["desktop", "laptop"]


async def test_newcomer_one_device_has_not_heard_of_is_not_taken_for_removed(
    tmp_path: Path,
) -> None:
    # Arrange
    network = Network()
    laptop, desktop, pi = (device(network, tmp_path, n) for n in ("laptop", "desktop", "pi"))
    await join(laptop, desktop)
    network.away.add((await ids(desktop))["laptop"])
    await join(desktop, pi)
    network.away.clear()

    # Act
    await pi.ask_around()

    # Assert
    assert names(pi) == ["desktop", "laptop"]
    assert not pi.listing().was_removed


async def test_device_is_live_while_it_answers(tmp_path: Path) -> None:
    # Arrange
    network = Network()
    laptop, desktop = device(network, tmp_path, "laptop"), device(network, tmp_path, "desktop")
    await join(laptop, desktop)
    await laptop.ask_around()
    before = [d.live for d in laptop.listing().devices if not d.this]
    network.away.add((await ids(laptop))["desktop"])

    # Act
    for _ in range(3):
        network.later(seconds=ASK_EVERY)
        await laptop.ask_around()
    after = [d.live for d in laptop.listing().devices if not d.this]

    # Assert
    assert (before, after) == ([True], [False])


async def test_an_answer_from_before_a_sleep_is_no_sign_of_life(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Arrange: this device is put away while the other's answer is on its way.
    network = Network()
    laptop, desktop = device(network, tmp_path, "laptop"), device(network, tmp_path, "desktop")
    await join(laptop, desktop)
    network.later(minutes=1)
    answer = desktop.answer

    async def then_it_sleeps(device: str, message: Message) -> Message:
        reply = await answer(device, message)
        network.later(hours=8)
        return reply

    line = network.lines[(await ids(laptop))["desktop"]]
    monkeypatch.setattr(line.answers, "answer", then_it_sleeps)

    # Act
    await laptop.ask_around()

    # Assert
    assert laptop.live() == []


async def test_removed_device_is_refused_and_told(tmp_path: Path) -> None:
    # Arrange
    network = Network()
    laptop, desktop = device(network, tmp_path, "laptop"), device(network, tmp_path, "desktop")
    await join(laptop, desktop)

    # Act
    await laptop.remove((await ids(laptop))["desktop"])
    await desktop.ask_around()

    # Assert
    assert names(laptop) == names(desktop) == []
    assert desktop.listing().was_removed


async def test_removal_reaches_the_other_devices(tmp_path: Path) -> None:
    # Arrange
    network = Network()
    laptop, desktop, pi = (device(network, tmp_path, n) for n in ("laptop", "desktop", "pi"))
    await join(laptop, desktop)
    await join(laptop, pi)
    await laptop.ask_around()

    # Act
    await laptop.remove((await ids(laptop))["desktop"])

    # Assert
    assert names(pi) == ["laptop"]


async def test_removed_device_cannot_come_back_through_one_that_slept(tmp_path: Path) -> None:
    # Arrange
    network = Network()
    laptop, desktop, pi = (device(network, tmp_path, n) for n in ("laptop", "desktop", "pi"))
    await join(laptop, desktop)
    await join(laptop, pi)
    await laptop.ask_around()
    known = await ids(laptop)
    network.away.add(known["pi"])
    await laptop.remove(known["desktop"])
    network.away.clear()

    # Act: the Pi still lists the desktop when it wakes and talks to the laptop.
    await pi.ask_around()

    # Assert
    assert names(laptop) == ["pi"]
    assert names(pi) == ["laptop"]


async def test_removed_device_can_join_again_as_a_new_one(tmp_path: Path) -> None:
    # Arrange
    network = Network()
    laptop, desktop = device(network, tmp_path, "laptop"), device(network, tmp_path, "desktop")
    await join(laptop, desktop)
    old = (await ids(laptop))["desktop"]
    await laptop.remove(old)
    await desktop.ask_around()

    # Act
    await join(laptop, desktop)

    # Assert
    assert names(laptop) == ["desktop"]
    assert (await ids(laptop))["desktop"] != old
    assert not desktop.listing().was_removed


async def test_device_that_leaves_is_gone_from_the_others(tmp_path: Path) -> None:
    # Arrange
    network = Network()
    laptop, desktop = device(network, tmp_path, "laptop"), device(network, tmp_path, "desktop")
    await join(laptop, desktop)

    # Act
    await desktop.leave()

    # Assert
    assert names(laptop) == names(desktop) == []
    assert not (tmp_path / "desktop" / "device-key").exists()


async def three(network: Network, folder: Path) -> tuple[Devices, Devices, Devices]:
    laptop, desktop, tablet = (device(network, folder, n) for n in ("laptop", "desktop", "tablet"))
    await join(laptop, desktop)
    await join(laptop, tablet)
    for _ in range(2):
        for one in (laptop, desktop, tablet):
            await one.ask_around()
    return laptop, desktop, tablet


class Told(Follower):
    """What a device was told about itself."""

    def __init__(self, devices: Devices) -> None:
        self.of: list[str] = []
        devices.followers.append(self)

    async def left(self) -> None:
        self.of.append("left")

    async def removed(self) -> None:
        self.of.append("removed")


async def test_a_device_that_leaves_is_never_taken_for_removed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Arrange: one of the others takes its time, and hellos go on meanwhile.
    network = Network()
    laptop, desktop, tablet = await three(network, tmp_path)
    told, slow = Told(tablet), asyncio.Event()
    answer = desktop.answer

    async def slowly(device: str, message: Message) -> Message:
        if message["ask"] == "leave":
            await slow.wait()
        return await answer(device, message)

    monkeypatch.setattr(desktop, "answer", slowly)
    hello = asyncio.create_task(tablet.ask_around())

    # Act
    leaving = asyncio.create_task(tablet.leave())
    await until(lambda: "tablet" not in names(laptop))
    await tablet.ask_around()
    slow.set()
    missed = await leaving
    await hello

    # Assert
    assert (missed, told.of) == ([], ["left"])
    assert not tablet.listing().was_removed


async def test_a_late_no_from_the_old_devices_means_nothing_to_the_new_ones(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Arrange: a hello is on its way to a device that knows this one has left.
    network = Network()
    laptop, tablet, other = (device(network, tmp_path, n) for n in ("laptop", "tablet", "other"))
    await join(laptop, tablet)
    told, late = Told(tablet), asyncio.Event()
    line = network.lines[(await ids(laptop))["tablet"]]
    ask = line.ask

    async def lately(
        device: str, contact: Contact, message: Message, *, wait: float
    ) -> dict[str, Any]:
        if message["ask"] == "hello":
            await late.wait()
        return await ask(device, contact, message, wait=wait)

    monkeypatch.setattr(line, "ask", lately)
    hello = asyncio.create_task(tablet.ask_around())
    await asyncio.sleep(0)
    await tablet.leave()
    await join(other, tablet)

    # Act
    late.set()
    await hello

    # Assert
    assert told.of == ["left"]
    assert names(tablet) == ["other"]


async def test_a_device_that_leaves_names_only_those_that_were_not_told(tmp_path: Path) -> None:
    # Arrange
    network = Network()
    laptop, _, tablet = await three(network, tmp_path)
    network.away.add((await ids(laptop))["desktop"])

    # Act
    missed = await tablet.leave()

    # Assert
    assert missed == ["desktop"]


async def test_a_device_that_was_cut_off_while_it_left_has_left(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Arrange: nobody answers, and Groot is stopped meanwhile.
    network = Network()
    laptop, desktop = device(network, tmp_path, "laptop"), device(network, tmp_path, "desktop")
    await join(laptop, desktop)
    told = Told(desktop)

    async def never(device: str, message: Message) -> Message:
        await asyncio.Event().wait()
        return {}

    monkeypatch.setattr(laptop, "answer", never)
    leaving = asyncio.create_task(desktop.leave())
    await until(lambda: network.asking == 1)

    # Act
    leaving.cancel()
    await asyncio.gather(leaving, return_exceptions=True)

    # Assert
    assert names(desktop) == []
    assert told.of == ["left"]


async def test_a_new_key_is_never_mixed_up_with_the_old_one(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Arrange: the old line takes its time to close, and something needs one meanwhile.
    network = Network()
    laptop, desktop = device(network, tmp_path, "laptop"), device(network, tmp_path, "desktop")
    await join(laptop, desktop)
    old = (await ids(laptop))["desktop"]
    line, slow = network.lines[old], asyncio.Event()
    close = line.close

    async def slowly() -> None:
        await slow.wait()
        await close()

    monkeypatch.setattr(line, "close", slowly)
    leaving = asyncio.create_task(desktop.leave())
    await until(lambda: not desktop.listing().devices[1:])

    # Act
    opened = await desktop.id()
    slow.set()
    await leaving

    # Assert
    key = (tmp_path / "desktop" / "device-key").read_bytes()
    assert opened == key.hex() != old


async def test_a_copy_of_a_device_is_not_let_in_as_the_same_one(tmp_path: Path) -> None:
    # Arrange: its data folder was copied from the other.
    network = Network()
    laptop = device(network, tmp_path, "laptop")
    copy = device(network, tmp_path, "copy", here=laptop.here)
    code = await laptop.invite()

    # Act
    with pytest.raises(DeviceCopied, match="“laptop”"):
        await copy.join(code)

    # Assert
    assert laptop.listing().waiting == []
    assert names(laptop) == names(copy) == []


async def test_a_device_is_removed_though_nobody_can_be_told(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Arrange: this device was started anew, and its network is gone.
    network = Network()
    laptop, _, _ = await three(network, tmp_path)
    gone = (await ids(laptop))["tablet"]
    await laptop.close()

    async def offline(key: bytes, answers: Answers) -> FakeLine:
        raise DeviceError("there is no network")

    monkeypatch.setattr(laptop, "_open_line", offline)

    # Act
    await laptop.remove(gone)

    # Assert
    assert names(laptop) == ["desktop"]


async def test_device_in_a_group_cannot_join_another(tmp_path: Path) -> None:
    # Arrange
    network = Network()
    laptop, desktop, other = (device(network, tmp_path, n) for n in ("laptop", "desktop", "other"))
    await join(laptop, desktop)
    code = await other.invite()

    # Act & Assert
    with pytest.raises(DeviceError, match="already"):
        await desktop.join(code)


async def test_alone_no_line_is_opened(tmp_path: Path) -> None:
    # Arrange
    network = Network()
    laptop = device(network, tmp_path, "laptop")

    # Act
    await laptop.start()

    # Assert
    assert network.lines == {}
    assert [(d.name, d.this) for d in laptop.listing().devices] == [("laptop", True)]


async def test_after_a_restart_the_others_are_still_known(tmp_path: Path) -> None:
    # Arrange
    network = Network()
    laptop, desktop = device(network, tmp_path, "laptop"), device(network, tmp_path, "desktop")
    await join(laptop, desktop)
    known = await ids(desktop)
    await laptop.close()
    again = device(network, tmp_path, "laptop", sleep=asyncio.sleep)

    # Act
    await again.start()
    await desktop.ask_around()
    live = [d.live for d in desktop.listing().devices if not d.this]
    await again.close()

    # Assert
    assert live == [True]
    assert {d.id for d in again.listing().devices if d.name == "desktop"} == {known["desktop"]}


async def test_key_is_readable_only_by_the_user(tmp_path: Path) -> None:
    # Arrange
    laptop = device(Network(), tmp_path, "laptop")

    # Act
    await laptop.invite()

    # Assert
    assert stat.S_IMODE((tmp_path / "laptop" / "device-key").stat().st_mode) == 0o600


async def test_newcomer_that_gave_up_is_no_longer_waiting(tmp_path: Path) -> None:
    # Arrange
    network = Network()
    laptop, desktop = device(network, tmp_path, "laptop"), device(network, tmp_path, "desktop")
    code = await laptop.invite()
    joining = asyncio.create_task(desktop.join(code))
    await until(lambda: bool(laptop.listing().waiting))
    waiting = laptop.listing().waiting
    joining.cancel()
    await asyncio.gather(joining, return_exceptions=True)

    # Act
    network.later(seconds=GONE_AFTER.total_seconds())

    # Assert
    assert laptop.listing().waiting == []
    with pytest.raises(DeviceError, match="given up"):
        laptop.decide(waiting[0].id, yes=True)


async def test_code_can_be_used_again_after_a_newcomer_gave_up(tmp_path: Path) -> None:
    # Arrange
    network = Network()
    laptop, desktop = device(network, tmp_path, "laptop"), device(network, tmp_path, "desktop")
    code = await laptop.invite()
    first = asyncio.create_task(desktop.join(code))
    await until(lambda: bool(laptop.listing().waiting))
    first.cancel()
    await asyncio.gather(first, return_exceptions=True)
    network.later(seconds=GONE_AFTER.total_seconds())

    # Act
    await asyncio.gather(desktop.join(code), let_in(laptop))

    # Assert
    assert names(laptop) == ["desktop"]


async def test_running_devices_see_each_other_live_as_soon_as_one_has_joined(
    tmp_path: Path,
) -> None:
    # Arrange
    network = Network()
    laptop, desktop = device(network, tmp_path, "laptop"), device(network, tmp_path, "desktop")
    await laptop.start()
    await desktop.start()

    # Act
    await join(laptop, desktop)
    await until(lambda: all(d.live for side in (laptop, desktop) for d in side.listing().devices))

    # Assert
    assert names(laptop) == ["desktop"]
    await laptop.close()
    await desktop.close()


async def test_running_device_hangs_up_once_nobody_is_expected(tmp_path: Path, quick: None) -> None:
    # Arrange
    network = Network()
    laptop = device(network, tmp_path, "laptop")
    await laptop.start()
    await laptop.invite()

    # Act
    network.now += INVITATION_LASTS
    await until(lambda: not network.lines)

    # Assert
    assert laptop.listing().inviting_until is None
    await laptop.close()


@pytest.fixture
def quick(monkeypatch: pytest.MonkeyPatch) -> None:
    """Running devices ask around all the time."""
    monkeypatch.setattr("groot.core.devices.ASK_EVERY", 0.01)


async def test_last_other_device_hears_that_it_was_removed(tmp_path: Path, quick: None) -> None:
    # Arrange
    network = Network()
    laptop, desktop = device(network, tmp_path, "laptop"), device(network, tmp_path, "desktop")
    await laptop.start()
    await desktop.start()
    await join(laptop, desktop)

    # Act
    await laptop.remove((await ids(laptop))["desktop"])
    await until(lambda: desktop.listing().was_removed)

    # Assert: nobody is left to tell, so neither stays connected.
    await until(lambda: not network.lines)
    await laptop.close()
    await desktop.close()


async def test_that_it_was_removed_is_still_said_after_a_restart(tmp_path: Path) -> None:
    # Arrange
    network = Network()
    laptop, desktop = device(network, tmp_path, "laptop"), device(network, tmp_path, "desktop")
    await join(desktop, laptop)
    await laptop.remove(desktop_id := laptop.others()[0].id)
    await desktop.ask_around()

    # Act
    again = device(network, tmp_path, "desktop")
    said = again.listing().was_removed
    await join(again, laptop)

    # Assert
    assert said
    assert not again.listing().was_removed
    assert not device(network, tmp_path, "desktop").listing().was_removed
    assert desktop_id not in [other.id for other in laptop.others()]


async def test_device_that_slept_hears_it_was_removed_when_it_wakes(
    tmp_path: Path, quick: None
) -> None:
    # Arrange
    network = Network()
    laptop, desktop = device(network, tmp_path, "laptop"), device(network, tmp_path, "desktop")
    await join(laptop, desktop)
    await desktop.close()
    await laptop.remove((await ids(laptop))["desktop"])
    await laptop.close()

    # Act
    laptop, desktop = device(network, tmp_path, "laptop"), device(network, tmp_path, "desktop")
    await laptop.start()
    await desktop.start()
    await until(lambda: desktop.listing().was_removed)

    # Assert
    assert names(desktop) == []
    await laptop.close()
    await desktop.close()


async def test_removed_device_that_never_comes_back_is_not_waited_for_for_ever(
    tmp_path: Path, quick: None
) -> None:
    # Arrange
    network = Network()
    laptop, desktop = device(network, tmp_path, "laptop"), device(network, tmp_path, "desktop")
    await laptop.start()
    await join(laptop, desktop)
    await desktop.close()
    await laptop.remove((await ids(laptop))["desktop"])
    await asyncio.sleep(0.05)
    waited = bool(network.lines)

    # Act
    network.now += TELL_FOR
    await until(lambda: not network.lines)

    # Assert
    assert waited
    await laptop.close()


async def test_nobody_waits_for_a_device_that_left_by_itself(tmp_path: Path, quick: None) -> None:
    # Arrange
    network = Network()
    laptop, desktop = device(network, tmp_path, "laptop"), device(network, tmp_path, "desktop")
    await laptop.start()
    await desktop.start()
    await join(laptop, desktop)

    # Act
    await desktop.leave()
    await until(lambda: not network.lines)

    # Assert
    assert names(laptop) == []
    await laptop.close()
    await desktop.close()


async def test_device_joins_one_code_at_a_time(tmp_path: Path) -> None:
    # Arrange
    network = Network()
    laptop, desktop = device(network, tmp_path, "laptop"), device(network, tmp_path, "desktop")
    code = await laptop.invite()
    first = asyncio.create_task(desktop.join(code))
    await until(lambda: bool(laptop.listing().waiting))

    # Act
    with pytest.raises(DeviceError, match="already waiting"):
        await desktop.join(code)
    await asyncio.gather(first, let_in(laptop))

    # Assert
    assert names(desktop) == ["laptop"]


async def test_device_that_gave_up_can_join_again(tmp_path: Path) -> None:
    # Arrange
    network = Network()
    laptop, desktop = device(network, tmp_path, "laptop"), device(network, tmp_path, "desktop")
    first = asyncio.create_task(desktop.join(await laptop.invite()))
    await until(lambda: bool(laptop.listing().waiting))
    first.cancel()
    await asyncio.gather(first, return_exceptions=True)

    # Act
    await join(laptop, desktop)

    # Assert
    assert names(desktop) == ["laptop"]


@pytest.mark.parametrize(
    ("host", "name"),
    [
        ("Asha-MacBook.local", "Asha-MacBook"),
        ("pi", "pi"),
        ("box.lan.example", "box"),
        ("", "Groot"),
    ],
)
def test_device_without_a_name_goes_by_its_host(
    monkeypatch: pytest.MonkeyPatch, host: str, name: str
) -> None:
    # Arrange
    monkeypatch.setattr("platform.node", lambda: host)

    # Act
    found, system = this_machine()

    # Assert
    assert found == name
    assert system


async def test_what_a_device_can_do_is_told_in_words(tmp_path: Path) -> None:
    # Arrange
    network = Network()
    laptop, desktop = device(network, tmp_path, "laptop"), device(network, tmp_path, "desktop")
    laptop.can = lambda: ("claude", "server:jira", "server:web")
    desktop.can = lambda: ("codex", "server:web")
    await join(laptop, desktop)
    await desktop.ask_around()

    # Act
    can = {found.name: found.can for found in laptop.listing().devices}

    # Assert
    # What works on every device says nothing about one.
    assert can == {"laptop": ["Claude Code", "jira"], "desktop": ["Codex"]}


async def test_a_device_is_not_there_for_longer_because_the_clock_was_set_back(
    tmp_path: Path,
) -> None:
    # Arrange
    network = Network()
    mac, pi = device(network, tmp_path, "mac"), device(network, tmp_path, "pi")
    await join(mac, pi)
    await mac.ask_around()
    network.away.add(await pi.id())

    # Act
    network.later(hours=-1)

    # Assert
    assert mac.live() == []
    assert mac.last_seen(await pi.id()) is None


class Mute:
    """A device that was there a moment ago and answers nothing."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch) -> None:
        self.asked = asyncio.Event()
        monkeypatch.setattr("groot.core.devices.STILL_THERE_EVERY", 0.005)
        monkeypatch.setattr(FakeLine, "ask", self.ask)

    async def ask(self, *_: object, **__: object) -> dict[str, Any]:
        self.asked.set()
        await asyncio.Event().wait()
        raise AssertionError("nobody ends this but the one who asked")


async def test_nobody_waits_for_a_device_that_has_gone_since(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Arrange
    network = Network()
    laptop, desktop = device(network, tmp_path, "laptop"), device(network, tmp_path, "desktop")
    await join(laptop, desktop)
    mute = Mute(monkeypatch)
    asking = asyncio.create_task(laptop.ask(await desktop.id(), {"ask": "call"}, wait=150))
    await mute.asked.wait()

    # Act
    network.later(seconds=20)
    await asyncio.sleep(0.03)
    early = asking.done()
    network.later(seconds=10)

    # Assert
    with pytest.raises(DeviceUnreachable):
        await asking
    assert not early


async def test_one_that_takes_long_and_is_still_there_is_waited_for(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Arrange
    network = Network()
    laptop, desktop = device(network, tmp_path, "laptop"), device(network, tmp_path, "desktop")
    await join(laptop, desktop)
    monkeypatch.setattr("groot.core.devices.STILL_THERE_EVERY", 0.005)
    done = asyncio.Event()

    async def slow(_: str, __: Message) -> Message:
        await done.wait()
        return {"said": "here it is"}

    desktop.answers["call"] = slow
    asking = asyncio.create_task(laptop.ask(await desktop.id(), {"ask": "call"}, wait=150))

    # Act
    for _ in range(6):
        network.later(seconds=20)
        await laptop.ask_around()
        await asyncio.sleep(0.01)
    done.set()

    # Assert
    assert await asking == {"said": "here it is"}


async def test_everybody_is_asked_only_once_in_a_while_who_is_there(tmp_path: Path) -> None:
    # Arrange
    network = Network()
    laptop, desktop = device(network, tmp_path, "laptop"), device(network, tmp_path, "desktop")
    await join(laptop, desktop)
    key = await desktop.id()
    network.away.add(key)
    network.later(minutes=5)
    line = network.lines[await laptop.id()]
    line.asked.clear()

    # Act
    there = [await laptop.is_there(key) for _ in range(3)]
    asked = len(line.asked)
    network.away.clear()
    network.later(minutes=1)
    later = await laptop.is_there(key)

    # Assert
    assert (there, asked) == ([False] * 3, 1)
    assert later
