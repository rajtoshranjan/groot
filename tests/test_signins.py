"""Sign-ins that several devices share (core/signins.py)."""

import asyncio
import json
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs

import httpx2
import pytest

from groot.config import Settings
from groot.core.signins import SignIns, only_others_renew
from groot.domain.signins import LeftToTheService
from groot.errors import AuthError, SignInElsewhere
from groot.llm.chatgpt import ChatGPTProvider
from groot.llm.chatgpt_auth import ChatGPTTokens
from groot.storage.files import write_private
from tests.fake_network import until
from tests.homes import Home, homes

pytestmark = pytest.mark.anyio


# How a sign-in is renewed, whichever it is.
CHATGPT = "chatgpt"


class OpenAI:
    """Renews a sign-in once with each refresh token, as the real one does."""

    def __init__(self) -> None:
        self.good = "refresh-0"
        self.asked = 0
        self.renewed = 0
        self.ended = False

    def answer(self, request: httpx2.Request) -> httpx2.Response:
        self.asked += 1
        sent = {k: v[0] for k, v in parse_qs(request.content.decode()).items()}
        if self.ended or sent["refresh_token"] != self.good:
            self.ended = True
            return httpx2.Response(400, json={"error": "refresh_token_reused"})
        self.renewed += 1
        self.good = f"refresh-{self.renewed}"
        return httpx2.Response(
            200,
            json={
                "access_token": f"access-{self.renewed}",
                "refresh_token": self.good,
                "expires_in": 3600,
            },
        )


def sign_in(home: Home, *, expires_in: float) -> None:
    write_private(
        home.settings.chatgpt_auth_path,
        json.dumps(
            {
                "host_id": f"host-{home.name}",
                "client_id": "app",
                "access_token": "access-0",
                "refresh_token": "refresh-0",
                "expires_at": time.time() + expires_in,
            }
        ),
    )


def stored(home: Home) -> dict[str, Any]:
    data: dict[str, Any] = json.loads(home.settings.chatgpt_auth_path.read_text())
    return data


def tokens(home: Home, openai: OpenAI) -> ChatGPTTokens:
    signins = SignIns(home.devices, home.master, share=home.sync.take_in, fetch=home.sync.fetch)
    held = ChatGPTTokens(
        home.settings.chatgpt_auth_path,
        transport=httpx2.MockTransport(openai.answer),
        renewals=signins,
    )
    signins.renews(CHATGPT, held.access_token)
    return held


async def goes_on(home: Home, seconds: float) -> None:
    """Time passes while the devices are up."""
    for _ in range(round(seconds / 5)):
        home.network.later(seconds=5)
        await asyncio.sleep(0.01)


@asynccontextmanager
async def signed_in(folder: Path, *, expires_in: float) -> AsyncIterator[list[Home]]:
    async with homes(folder, "mac", "pi", joined=False) as (mac, pi):
        sign_in(mac, expires_in=expires_in)
        await pi.join(mac)
        await until(lambda: mac.master.may_renew(CHATGPT) and pi.master.holder == "mac-data")
        yield [mac, pi]


async def test_each_device_uses_the_one_sign_in(tmp_path: Path) -> None:
    async with signed_in(tmp_path, expires_in=3600) as (mac, pi):
        # Arrange
        openai = OpenAI()

        # Act
        got = [await tokens(home, openai).access_token() for home in (mac, pi)]

        # Assert
        assert got == ["access-0", "access-0"]
        assert stored(pi).get("host_id") != "host-mac"


async def test_the_master_renews_it_for_the_others(tmp_path: Path) -> None:
    async with signed_in(tmp_path, expires_in=10) as (mac, pi):
        # Arrange
        openai = OpenAI()
        here, there = tokens(mac, openai), tokens(pi, openai)

        # Act
        got = [await there.access_token(), await here.access_token(), await there.access_token()]

        # Assert
        assert got == ["access-1"] * 3
        assert (openai.renewed, openai.ended) == (1, False)


async def test_a_device_that_came_back_alone_leaves_the_sign_in_alone(tmp_path: Path) -> None:
    async with signed_in(tmp_path, expires_in=10) as (mac, pi):
        # Arrange
        openai = OpenAI()
        there = tokens(pi, openai)
        pi.network.away.add(await mac.devices.id())

        # Act & Assert
        with pytest.raises(AuthError, match="mac"):
            await there.access_token()
        assert openai.renewed == 0
        assert stored(pi)["refresh_token"] == "refresh-0"


async def test_a_command_beside_the_service_renews_nothing_that_is_shared(tmp_path: Path) -> None:
    async with signed_in(tmp_path, expires_in=10) as (mac, _):
        # Arrange
        openai = OpenAI()
        beside = ChatGPTTokens(
            mac.settings.chatgpt_auth_path,
            transport=httpx2.MockTransport(openai.answer),
            renewals=LeftToTheService(),
        )

        # Act & Assert
        with pytest.raises(AuthError, match="service"):
            await beside.access_token()
        assert openai.renewed == 0


async def test_a_provider_knows_when_its_sign_in_is_shared(tmp_path: Path) -> None:
    async with signed_in(tmp_path, expires_in=10) as (mac, _):
        # Act & Assert
        with pytest.raises(AuthError, match="service"):
            await ChatGPTProvider(mac.settings).tokens.access_token()


def test_with_one_device_a_command_may_renew(tmp_path: Path) -> None:
    # Act
    provider = ChatGPTProvider(Settings(_env_file=None, timezone="UTC", data_dir=tmp_path))

    # Assert
    assert provider.tokens.renewals is None


async def test_signing_in_again_on_any_device_reaches_all(tmp_path: Path) -> None:
    async with signed_in(tmp_path, expires_in=10) as (mac, pi):
        # Act
        write_private(
            pi.settings.chatgpt_auth_path,
            json.dumps(stored(pi) | {"refresh_token": "new", "access_token": "new"}),
        )

        # Assert
        await until(lambda: stored(mac)["refresh_token"] == "new")
        assert stored(mac)["host_id"] == "host-mac"


async def test_a_sign_in_refused_here_is_not_taken_from_a_device_that_is_away(
    tmp_path: Path,
) -> None:
    async with signed_in(tmp_path, expires_in=10) as (mac, pi):
        # Arrange: the two were cut off from each other, and the pi renewed it on its own.
        openai = OpenAI()
        here = tokens(mac, openai)
        await pi.go_away()
        await goes_on(mac, 60)
        openai.good = "refresh-of-the-pi"
        write_private(
            pi.settings.chatgpt_auth_path,
            json.dumps(stored(pi) | {"refresh_token": openai.good, "access_token": "of-the-pi"}),
        )

        # Act
        with pytest.raises(AuthError, match="ended"):
            await here.access_token()
        with pytest.raises(AuthError, match="ended"):
            await here.access_token()
        asked = openai.asked
        pi.network.away.clear()
        await pi.meet()

        # Assert
        assert asked == 1
        await until(lambda: stored(mac).get("refresh_token") == "refresh-of-the-pi")
        assert stored(pi)["refresh_token"] == "refresh-of-the-pi"


async def test_a_sign_in_that_has_ended_has_ended_on_every_device(tmp_path: Path) -> None:
    async with signed_in(tmp_path, expires_in=10) as (mac, pi):
        # Arrange
        openai = OpenAI()
        openai.ended = True

        # Act
        with pytest.raises(AuthError, match="ended"):
            await tokens(mac, openai).access_token()

        # Assert
        assert "refresh_token" not in stored(mac)
        await until(lambda: "refresh_token" not in stored(pi))


async def test_signing_in_to_one_thing_says_nothing_about_another(tmp_path: Path) -> None:
    async with signed_in(tmp_path, expires_in=10) as (mac, pi):
        # Arrange: the mac can't know whether the pi has renewed something meanwhile.
        folder = mac.settings.mcp_auth_dir
        folder.mkdir(exist_ok=True)
        await pi.go_away()
        mac.network.later(hours=8)
        await goes_on(mac, 60)
        await until(mac.master.leads)

        # Act
        write_private(folder / "jira.json", json.dumps({"tokens": {"access_token": "new"}}))

        # Assert
        await until(lambda: mac.master.may_renew("mcp jira"))
        assert not mac.master.may_renew(CHATGPT)


@asynccontextmanager
async def with_a_phone(folder: Path, *, expires_in: float) -> AsyncIterator[list[Home]]:
    """A computer that is signed in, and a phone that joined it."""
    async with homes(folder, "pc", "phone", joined=False, never_lead={"phone"}) as (pc, phone):
        sign_in(pc, expires_in=expires_in)
        await phone.join(pc)
        await until(lambda: pc.master.may_renew(CHATGPT) and phone.master.holder == "pc-data")
        yield [pc, phone]


async def test_a_phone_says_at_once_that_the_computer_is_off(tmp_path: Path) -> None:
    async with with_a_phone(tmp_path, expires_in=10) as (pc, phone):
        # Arrange
        openai = OpenAI()
        there = tokens(phone, openai)
        await pc.go_away()
        await goes_on(phone, 60)
        asked = phone.network.lines[await phone.devices.id()].asked
        asked.clear()

        # Act
        with pytest.raises(SignInElsewhere, match=r"pc.*can't be reached"):
            await there.access_token()

        # Assert: nothing waits for an answer that can't come.
        assert [message["ask"] for _, message in asked if message["ask"] == "renew"] == []
        assert openai.asked == 0


async def test_a_phone_uses_what_is_left_of_the_access_while_the_computer_is_off(
    tmp_path: Path,
) -> None:
    async with with_a_phone(tmp_path, expires_in=60) as (pc, phone):
        # Arrange: due to be renewed, and still good for a minute.
        there = tokens(phone, OpenAI())
        await pc.go_away()
        await goes_on(phone, 60)

        # Act
        got = await there.access_token()

        # Assert
        assert got == "access-0"


async def test_a_phone_finds_the_computer_it_has_not_heard_from_for_a_while(
    tmp_path: Path,
) -> None:
    async with with_a_phone(tmp_path, expires_in=10) as (pc, phone):
        # Arrange: Android let the app sleep, and it has asked nobody since.
        openai = OpenAI()
        tokens(pc, openai)
        there = tokens(phone, openai)
        phone.network.later(hours=1)
        pc.master.beat()
        await until(lambda: pc.master.may_renew(CHATGPT))

        # Act
        got = await there.access_token()

        # Assert
        assert got == "access-1"


async def test_another_computer_renews_it_once_it_has_taken_over(tmp_path: Path) -> None:
    names = ("pc", "mac", "phone")
    async with homes(tmp_path, *names, joined=False, never_lead={"phone"}) as (pc, mac, phone):
        # Arrange
        sign_in(pc, expires_in=10)
        await mac.join(pc)
        await phone.join(pc)
        await until(lambda: pc.master.may_renew(CHATGPT) and phone.master.holder == "pc-data")
        for home in (mac, phone, pc):
            await home.meet()
        openai = OpenAI()
        tokens(mac, openai)
        there = tokens(phone, openai)
        await pc.go_away()
        for _ in range(20):
            await goes_on(mac, 5)
            await mac.meet()
        await until(mac.master.leads)

        # Act
        got = await there.access_token()

        # Assert
        assert got == "access-1"


async def test_a_phone_with_a_sign_in_of_its_own_needs_no_computer(tmp_path: Path) -> None:
    async with with_a_phone(tmp_path, expires_in=10) as (pc, phone):
        # Arrange
        openai = OpenAI()
        own = phone.settings.chatgpt_device_auth_path
        shared = phone.settings.chatgpt_auth_path
        write_private(own, json.dumps(stored(phone) | {"client_id": "app", "expires_at": 0}))
        await pc.go_away()
        provider = ChatGPTProvider(phone.settings)
        provider.share_sign_in(
            SignIns(phone.devices, phone.master, share=phone.sync.take_in, fetch=phone.sync.fetch)
        )
        held = ChatGPTTokens(own, transport=httpx2.MockTransport(openai.answer))

        # Act
        got = await held.access_token()

        # Assert
        assert provider.tokens.renewals is None
        assert got == "access-1"
        assert json.loads(shared.read_text())["refresh_token"] == "refresh-0"


async def test_a_master_that_wakes_renews_as_soon_as_it_knows_it_still_is(tmp_path: Path) -> None:
    async with with_a_phone(tmp_path, expires_in=10) as (pc, phone):
        # Arrange: the phone is off, and the pc has slept.
        openai = OpenAI()
        held = tokens(pc, openai)
        await phone.go_away()
        pc.network.later(hours=8)

        # Act: the first question after it woke.
        asked = asyncio.create_task(held.access_token())
        await goes_on(pc, 20)

        # Assert
        assert await asked == "access-1"


async def test_a_computer_left_alone_by_the_one_that_renews_may_have_its_own(
    tmp_path: Path,
) -> None:
    async with signed_in(tmp_path, expires_in=3600) as (mac, pi):
        # Arrange
        await pi.meet()
        await until(lambda: pi.master.may_renew(CHATGPT) or not only_others_renew(pi.settings))
        before = only_others_renew(pi.settings)
        await mac.go_away()
        pi.network.later(hours=8)

        # Act
        await until(lambda: only_others_renew(pi.settings))

        # Assert
        assert not before


@pytest.mark.parametrize("away", [False, True])
async def test_what_could_not_be_renewed_at_the_start_is_once_it_can_be(
    tmp_path: Path, away: bool
) -> None:
    async with with_a_phone(tmp_path, expires_in=3600) as (pc, phone):
        # Arrange
        renewed: list[str] = []
        there = SignIns(pc.devices, pc.master, share=pc.sync.take_in, fetch=pc.sync.fetch)
        here = SignIns(
            phone.devices, phone.master, share=phone.sync.take_in, fetch=phone.sync.fetch
        )

        async def renew() -> None:
            renewed.append("jira")

        there.renews("mcp jira", renew)
        if away:
            await pc.go_away()
            await goes_on(phone, 60)

        async def later(_: float) -> None:
            pc.network.away.clear()
            await phone.meet()

        # Act
        await here.get_back(["mcp jira"], sleep=later)

        # Assert
        assert renewed == ["jira"]


async def test_a_device_that_cant_renew_just_now_is_asked_again_and_not_all_the_time(
    tmp_path: Path,
) -> None:
    async with with_a_phone(tmp_path, expires_in=3600) as (pc, phone):
        # Arrange: the pc is there, and can't renew it until its 4th try.
        tries: list[int] = []
        looks: list[float] = []
        there = SignIns(pc.devices, pc.master, share=pc.sync.take_in, fetch=pc.sync.fetch)
        here = SignIns(
            phone.devices, phone.master, share=phone.sync.take_in, fetch=phone.sync.fetch
        )

        async def renew() -> None:
            tries.append(len(looks))
            if len(tries) < 5:
                raise AuthError("could not reach Jira")

        async def later(seconds: float) -> None:
            looks.append(seconds)

        there.renews("mcp jira", renew)

        # Act
        with pytest.raises(SignInElsewhere, match="could not reach Jira"):
            await here.renewed_elsewhere("mcp jira")
        await here.get_back(["mcp jira"], sleep=later)

        # Assert
        assert tries == [0, 0, 2, 6, 14]


async def test_one_that_is_this_devices_to_renew_is_renewed_here(tmp_path: Path) -> None:
    async with with_a_phone(tmp_path, expires_in=3600) as (pc, _):
        # Arrange
        renewed: list[str] = []
        here = SignIns(pc.devices, pc.master, share=pc.sync.take_in, fetch=pc.sync.fetch)

        async def renew() -> None:
            renewed.append("jira")

        here.renews("mcp jira", renew)

        # Act
        await here.get_back(["mcp jira"])

        # Assert
        assert renewed == ["jira"]
