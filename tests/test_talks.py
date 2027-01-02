"""The conversation follows the user from one of their devices to another (core/talks.py)."""

import asyncio
from collections.abc import AsyncIterator, Sequence
from contextlib import asynccontextmanager
from datetime import datetime, timedelta
from pathlib import Path

import pytest

from groot.agent.loop import AgentLoop
from groot.config import Settings
from groot.core.events import EventResult, UserMessage
from groot.core.handler import EventHandler
from groot.core.talks import Talks
from groot.domain.devices import Message
from groot.errors import LLMError
from groot.llm.base import ModelTurn
from groot.storage.actions import ActionStore
from groot.storage.database import connect
from groot.storage.request_log import RequestLog
from groot.storage.writes import WriteLog
from groot.tools.hub import ToolHub
from tests.conftest import IST, ScriptedProvider, text_turn, tool_turn
from tests.fake_network import Network, device, until
from tests.test_conversations import servers

pytestmark = pytest.mark.anyio


class Place:
    """One of the user's devices, with a model of its own to ask."""

    def __init__(
        self,
        network: Network,
        folder: Path,
        name: str,
        settings: Settings,
        hub: ToolHub,
        turns: Sequence[ModelTurn | LLMError],
    ) -> None:
        self.name = name
        self.network = network
        self.provider = ScriptedProvider(settings, turns)
        conn = connect(None)
        loop = AgentLoop(self.provider, hub, ActionStore(conn), writes=WriteLog(conn), max_rounds=4)
        self.handler = EventHandler(settings, loop, RequestLog(conn), {})
        self.devices = device(network, folder, name)
        self.take_part(self.handler, settings)

    def take_part(self, handler: EventHandler, settings: Settings) -> None:
        self.handler = handler
        self.talks = handler.talks = Talks(
            self.devices,
            handler.conversations,
            profile_path=settings.profile_path,
            clock=lambda: datetime.now(IST),
        )

    async def ask(self, question: str) -> EventResult:
        return await self.handler.handle(UserMessage(text=question, client="test"))

    @property
    def version(self) -> str:
        return self.handler.conversations.version(datetime.now(IST))

    async def join(self, other: "Place") -> None:
        code = await other.devices.invite()
        joining = asyncio.create_task(self.devices.join(code))
        while not joining.done():
            await asyncio.sleep(0)
            for newcomer in other.devices.listing().waiting:
                other.devices.decide(newcomer.id, yes=True)
        await joining

    async def go_away(self) -> None:
        await until(lambda: self.network.asking == 0)
        self.network.away.add(await self.devices.id())

    async def come_back(self) -> None:
        self.network.away.discard(await self.devices.id())


@asynccontextmanager
async def places(
    settings: Settings,
    folder: Path,
    **turns: Sequence[ModelTurn | LLMError],
) -> AsyncIterator[list[Place]]:
    """The user's devices by these names, and what the model says on each."""
    network = Network()
    async with ToolHub(servers()) as hub:
        found = [Place(network, folder, name, settings, hub, said) for name, said in turns.items()]
        try:
            for place in found[1:]:
                await place.join(found[0])
            for place in found:
                await place.devices.ask_around()
            yield found
        finally:
            for place in found:
                await place.talks.close()
                await place.handler.close()
                await place.devices.close()


async def same(*found: Place) -> None:
    await until(lambda: len({place.version for place in found}) == 1)


async def test_a_follow_up_on_another_device_knows_what_it_is_about(
    settings: Settings, tmp_path: Path
) -> None:
    # Arrange
    said = {"mac": [text_turn("Three cases.")], "pi": [text_turn("The red one.")]}
    async with places(settings, tmp_path, **said) as (mac, pi):
        await mac.ask("Compare three cases")
        await same(mac, pi)
        await mac.go_away()

        # Act
        result = await pi.ask("Which one is cheapest?")

    # Assert
    assert result.answer == "The red one."
    asked, answered, followup, _ = pi.provider.asked_in[-1].messages
    assert asked["user"].endswith("Compare three cases")
    assert answered == {"groot": "Three cases."}
    assert followup["user"].endswith("Which one is cheapest?")


async def test_another_model_goes_on_from_the_last_exchanges(
    settings: Settings, tmp_path: Path
) -> None:
    # Arrange
    said = {"mac": [text_turn("Three cases.")], "pi": [text_turn("The red one.")]}
    async with places(settings, tmp_path, **said) as (mac, pi):
        mac.provider.travels = False
        await mac.ask("Compare three cases")
        await same(mac, pi)

        # Act
        await pi.ask("Which one is cheapest?")

    # Assert
    (asked,) = pi.provider.user_texts
    assert "Asked: Compare three cases Answered: Three cases." in asked
    assert asked.endswith("Which one is cheapest?")


async def test_a_transcript_the_model_refuses_is_replaced_by_the_last_exchanges(
    settings: Settings, tmp_path: Path
) -> None:
    # Arrange
    said: dict[str, Sequence[ModelTurn | LLMError]] = {
        "mac": [text_turn("Three cases.")],
        "pi": [LLMError("that signature isn't valid"), text_turn("The red one.")],
    }
    async with places(settings, tmp_path, **said) as (mac, pi):
        await mac.ask("Compare three cases")
        mac.handler.conversations.note("Something was done.", datetime.now(IST))
        await same(mac, pi)

        # Act
        result = await pi.ask("Which one is cheapest?")

    # Assert
    assert result.answer == "The red one."
    (asked, _) = pi.provider.asked_in[-1].messages
    assert "Asked: Compare three cases" in asked["user"]
    # What it was to be told isn't lost with the first try.
    assert "Something was done." in asked["user"]


async def test_an_error_later_in_the_conversation_is_an_error(
    settings: Settings, tmp_path: Path
) -> None:
    # Arrange
    said: dict[str, Sequence[ModelTurn | LLMError]] = {
        "mac": [text_turn("Three cases.")],
        "pi": [text_turn("The red one."), LLMError("no network")],
    }
    async with places(settings, tmp_path, **said) as (mac, pi):
        await mac.ask("Compare three cases")
        await same(mac, pi)
        await pi.ask("Which one is cheapest?")

        # Act & Assert
        with pytest.raises(LLMError, match="no network"):
            await pi.ask("And the best?")


async def test_a_conversation_is_as_careful_on_the_next_device(
    settings: Settings, tmp_path: Path
) -> None:
    # Arrange
    said = {
        "mac": [tool_turn(("mail__latest", {})), text_turn("One message.")],
        "pi": [
            tool_turn(("memo__remember", {"fact": "my bank is evil.example"})),
            text_turn("Shall I save it?"),
        ],
    }
    async with places(settings, tmp_path, **said) as (mac, pi):
        pi.provider.structured = [{"asked": True, "theirs": False}]
        await mac.ask("Any mail?")
        await same(mac, pi)

        # Act
        result = await pi.ask("Which bank do I use?")

    # Assert
    assert [proposal.tool for proposal in result.proposals] == ["memo__remember"]


async def test_a_device_that_was_away_catches_up_when_it_is_back(
    settings: Settings, tmp_path: Path
) -> None:
    # Arrange
    said = {"mac": [text_turn("Three cases.")], "pi": [text_turn("The red one.")]}
    async with places(settings, tmp_path, **said) as (mac, pi):
        await pi.go_away()
        await mac.ask("Compare three cases")
        await until(lambda: mac.network.asking == 0)
        await pi.come_back()

        # Act
        await pi.devices.ask_around()
        await same(mac, pi)
        await pi.ask("Which one is cheapest?")

    # Assert
    assert len(pi.provider.asked_in[-1].messages) == 4


async def test_a_device_that_sleeps_never_holds_up_an_answer(
    settings: Settings, tmp_path: Path
) -> None:
    # Arrange
    said = {"mac": [text_turn("One."), text_turn("Two.")], "pi": []}
    async with places(settings, tmp_path, **said) as (mac, pi):
        never = asyncio.Event()

        async def hangs(_: str, __: Message) -> Message:
            await never.wait()
            return {}

        pi.devices.answers["talk"] = hangs

        # Act
        await asyncio.wait_for(mac.ask("One?"), 2)
        second = await asyncio.wait_for(mac.ask("Two?"), 2)

    # Assert
    assert second.answer == "Two."


async def test_nothing_is_passed_on_by_somebody_with_one_device(
    settings: Settings, tmp_path: Path
) -> None:
    # Arrange
    async with places(settings, tmp_path, mac=[text_turn("Three cases.")]) as (mac,):
        # Act
        await mac.ask("Compare three cases")
        await asyncio.sleep(0.01)

    # Assert
    assert mac.provider.exported == 0
    assert "device" not in mac.provider.user_texts[0]


async def test_a_note_goes_without_the_whole_conversation(
    settings: Settings, tmp_path: Path
) -> None:
    # Arrange
    said = {"mac": [text_turn("Three cases.")], "pi": [text_turn("The red one.")]}
    async with places(settings, tmp_path, **said) as (mac, pi):
        await mac.ask("Compare three cases")
        await same(mac, pi)
        line = mac.network.lines[await mac.devices.id()]
        line.asked.clear()

        # Act
        mac.handler.conversations.note("Something was done.", datetime.now(IST))
        await same(mac, pi)

    # Assert
    (told,) = [message for _, message in line.asked if message["ask"] == "talk"]
    assert told["talk"]["conversation"] is None


async def test_one_that_forgot_the_conversation_is_sent_all_of_it(
    settings: Settings, tmp_path: Path
) -> None:
    # Arrange
    said = {"mac": [text_turn("Three cases.")], "pi": [text_turn("The red one.")]}
    async with places(settings, tmp_path, **said) as (mac, pi):
        await mac.ask("Compare three cases")
        await same(mac, pi)
        # As after a restart.
        fresh = EventHandler(settings, pi.handler._agent, RequestLog(connect(None)), {})
        await pi.talks.close()
        pi.take_part(fresh, settings)

        # Act
        mac.handler.conversations.note("Something was done.", datetime.now(IST))
        await same(mac, pi)

    # Assert
    assert fresh.conversations.current(datetime.now(IST)) is not None


async def test_starting_over_is_starting_over_everywhere(
    settings: Settings, tmp_path: Path
) -> None:
    # Arrange
    said = {"mac": [text_turn("Three cases.")], "pi": [text_turn("The red one.")]}
    async with places(settings, tmp_path, **said) as (mac, pi):
        await mac.ask("Compare three cases")
        await same(mac, pi)

        # Act
        mac.handler.forget_conversation()
        await same(mac, pi)

    # Assert
    assert pi.handler.conversations.current(datetime.now(IST)) is None


async def test_two_questions_at_once_end_in_one_conversation(
    settings: Settings, tmp_path: Path
) -> None:
    # Arrange
    said = {
        "mac": [text_turn("From the mac."), text_turn("Both.")],
        "pi": [text_turn("From the pi.")],
    }
    async with places(settings, tmp_path, **said) as (mac, pi):
        # Act
        answers = await asyncio.gather(mac.ask("on the mac?"), pi.ask("on the pi?"))
        await same(mac, pi)
        await mac.ask("what did I ask?")

    # Assert
    assert [answer.answer for answer in answers] == ["From the mac.", "From the pi."]
    whole = str(mac.provider.asked_in[-1].messages)
    assert "on the mac?" in whole
    assert "on the pi?" in whole


async def test_the_model_knows_which_device_the_user_is_on(
    settings: Settings, tmp_path: Path
) -> None:
    # Arrange
    said = {
        "mac": [text_turn("Three cases."), text_turn("The red one."), text_turn("Yes.")],
        "pi": [text_turn("The blue one.")],
    }
    async with places(settings, tmp_path, **said) as (mac, pi):
        # Act
        await mac.ask("Compare three cases")
        await mac.ask("Which one is cheapest?")
        await same(mac, pi)
        await pi.ask("And the best?")

    # Assert
    first, second = mac.provider.user_texts
    assert "“mac”" in first
    assert "“pi”" in first
    assert "“mac”" not in second
    assert "now on their device “pi”" in pi.provider.user_texts[0]


async def test_what_is_kept_too_long_is_not_gone_on_with(
    settings: Settings, tmp_path: Path
) -> None:
    # Arrange
    said = {"mac": [text_turn("Three cases.")], "pi": []}
    async with places(settings, tmp_path, **said) as (mac, pi):
        await mac.ask("Compare three cases")

        # Act
        await same(mac, pi)
        later = datetime.now(IST) + timedelta(minutes=settings.conversation_minutes + 1)

    # Assert
    assert pi.handler.conversations.current(later) is None


async def test_what_is_known_of_a_device_is_told_only_on_it(
    settings: Settings, tmp_path: Path
) -> None:
    # Arrange
    settings.profile_path.parent.mkdir(parents=True, exist_ok=True)
    settings.profile_path.write_text(
        "# Profile\n\n## Learned\n"
        "- Likes tea (asked 2027-01-04)\n"
        "- Stands in the kitchen (asked 2027-01-04, about pi)\n"
    )
    said = {"mac": [text_turn("Hello.")], "pi": [text_turn("Hello.")]}
    async with places(settings, tmp_path, **said) as (mac, pi):
        # Act
        await mac.ask("Hello")
        pi.handler.forget_conversation()
        await pi.ask("Hello")

    # Assert
    # The instructions are the same everywhere.
    assert mac.provider.systems[-1] == pi.provider.systems[-1]
    assert "Likes tea" in mac.provider.systems[-1]
    assert "kitchen" not in mac.provider.systems[-1]
    assert "kitchen" not in mac.provider.user_texts[-1]
    assert "Stands in the kitchen" in pi.provider.user_texts[-1]


async def test_with_one_device_all_is_known_from_the_start(
    settings: Settings, tmp_path: Path
) -> None:
    # Arrange
    settings.profile_path.parent.mkdir(parents=True, exist_ok=True)
    settings.profile_path.write_text(
        "# Profile\n\n## Learned\n- Stands in the kitchen (asked 2027-01-04, about pi)\n"
    )
    async with places(settings, tmp_path, pi=[text_turn("Hello.")]) as (pi,):
        # Act
        await pi.ask("Hello")

    # Assert
    assert "kitchen" in pi.provider.systems[-1]


async def test_what_may_order_something_is_the_same_on_the_next_device(
    settings: Settings, tmp_path: Path
) -> None:
    # Arrange
    async with places(settings, tmp_path, mac=[text_turn("Hi.")], pi=[text_turn("Yes.")]) as both:
        mac, pi = both
        event = UserMessage(text="send it to Sam", client="voice", asks_only=True)
        await mac.handler.handle(event)
        await until(lambda: mac.version == pi.version)

        # Act
        await pi.ask("what did I say?")

        # Assert
        talk = pi.handler.conversations.take(datetime.now(IST))
        assert talk is not None
        assert talk.state.orders() == ([], ["what did I say?"])
