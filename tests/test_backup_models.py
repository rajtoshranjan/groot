"""Models that stand in for the one the user chose (llm/backup.py)."""

import asyncio
import json
import sqlite3
from collections.abc import AsyncIterator, Callable, Sequence
from contextlib import asynccontextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest
from mcp.server.mcpserver import MCPServer

from groot.agent.loop import AgentLoop
from groot.cli import _ocp_health_url
from groot.config import Settings
from groot.core.events import UserMessage
from groot.core.handler import EventHandler
from groot.domain.permissions import PermissionLevel
from groot.errors import ConfigError, LLMError, ModelUnavailable
from groot.llm.agent_cli import ClaudeCode
from groot.llm.backup import (
    AGAIN_AFTER,
    ANY_MODEL,
    LONG_REST,
    LONGEST_REST,
    NONE_COULD,
    SHORT_REST,
    Lineup,
    StructuredWithBackups,
    WithBackups,
)
from groot.llm.base import (
    PICTURE_ELSEWHERE,
    SCREENSHOT_LIMIT,
    SCREENSHOT_REMOVED,
    SCREENSHOTS_KEPT,
    BaseLLMProvider,
    ImageInput,
    LLMSession,
    ModelTurn,
    StandIn,
    StopReason,
    ToolCall,
    ToolOutcome,
    Usage,
)
from groot.llm.chatgpt import ChatGPTProvider
from groot.llm.registry import build_answering, build_provider, build_writer, providers_used
from groot.settings_catalog import catalog, change
from groot.storage.actions import ActionStore
from groot.storage.database import connect
from groot.storage.request_log import RequestLog
from groot.storage.writes import WriteLog
from groot.tools.hub import ToolHub
from groot.tools.registry import ServerSpec
from tests.conftest import ScriptedProvider, text_turn, tool_turn

pytestmark = pytest.mark.anyio

LIMIT = "Your plan's limit is reached."
PICTURE = ImageInput("image/jpeg", "AAAA")
ZONE = "GROOT_TIMEZONE=UTC\n"


class Model(ScriptedProvider):
    """A scripted model that goes by a name of its own."""

    def __init__(
        self, settings: Settings, name: str, turns: Sequence[ModelTurn | LLMError] = (), **more: Any
    ) -> None:
        super().__init__(settings, list(turns), **more)
        self._name = name

    @property
    def model(self) -> str:
        return self._name


class Clock:
    def __init__(self) -> None:
        self.now = 1000.0
        self.slept: list[float] = []

    def __call__(self) -> float:
        return self.now

    async def sleep(self, seconds: float) -> None:
        self.slept.append(seconds)
        self.now += seconds


def limit(wait: float | None = None) -> ModelUnavailable:
    return ModelUnavailable(LIMIT, wait=wait)


def dropped() -> ModelUnavailable:
    return ModelUnavailable("Could not reach it.", passing=True, again=True)


@pytest.fixture
def clock() -> Clock:
    return Clock()


Backed = Callable[..., WithBackups]


@pytest.fixture
def backed(clock: Clock) -> Backed:
    def make(*models: BaseLLMProvider) -> WithBackups:
        return WithBackups(models, Lineup(models, clock=clock, sleep=clock.sleep))

    return make


def open_session(provider: BaseLLMProvider) -> LLMSession:
    return provider.open_session(system="be brief", tools=[])


async def ask(session: LLMSession, question: str = "hello?") -> ModelTurn:
    session.add_user_text(question)
    return await session.complete()


# Who answers


async def test_the_chosen_model_answers_and_no_other_hears_of_it(
    settings: Settings, backed: Backed
) -> None:
    # Arrange
    main, spare = Model(settings, "main", [text_turn("Hi.")]), Model(settings, "spare")

    # Act
    turn = await ask(open_session(backed(main, spare)))

    # Assert
    assert (turn.text, turn.stand_in) == ("Hi.", None)
    assert spare.systems == []


async def test_a_backup_answers_when_the_chosen_model_cannot(
    settings: Settings, backed: Backed
) -> None:
    # Arrange
    main, spare = Model(settings, "main", [limit()]), Model(settings, "spare", [text_turn("Hi.")])

    # Act
    turn = await ask(open_session(backed(main, spare)))

    # Assert
    assert (turn.text, spare.user_texts) == ("Hi.", ["hello?"])
    assert turn.stand_in == StandIn("scripted", "spare", LIMIT)


async def test_a_backup_goes_on_with_a_task_where_it_is(settings: Settings, backed: Backed) -> None:
    # Arrange
    step = tool_turn(("clock__ping", {}))
    main = Model(settings, "main", [step, limit()])
    spare = Model(settings, "spare", [text_turn("It said pong.")])
    session = open_session(backed(main, spare))
    await ask(session, "ping it")

    # Act
    session.add_tool_outcomes([ToolOutcome("call-0", "pong")])
    turn = await session.complete()

    # Assert
    assert turn.text == "It said pong."
    assert spare.user_texts == ["ping it"]
    assert [told.tool_calls for told in spare.adopted] == [step.tool_calls]
    assert [(o.call_id, o.content) for o in spare.outcomes] == [("call-0", "pong")]


async def test_a_task_stays_with_the_model_that_is_at_it(
    settings: Settings, backed: Backed, clock: Clock
) -> None:
    # Arrange: the chosen model could answer again by the next step.
    main = Model(settings, "main", [limit()])
    spare = Model(settings, "spare", [tool_turn(("clock__ping", {})), text_turn("Done.")])
    session = open_session(backed(main, spare))
    await ask(session, "ping it")
    clock.now += LONG_REST

    # Act
    session.add_tool_outcomes([ToolOutcome("call-0", "pong")])
    turn = await session.complete()

    # Assert
    assert turn.text == "Done."
    assert turn.stand_in is not None


async def test_the_next_question_goes_straight_to_the_backup_while_the_model_rests(
    settings: Settings, backed: Backed, clock: Clock
) -> None:
    # Arrange
    main = Model(settings, "main", [limit()])
    spare = Model(settings, "spare", [text_turn("One."), text_turn("Two."), text_turn("Three.")])
    provider = backed(main, spare)
    session = open_session(provider)
    await ask(session, "one?")
    clock.now += LONG_REST - 1

    # Act
    followed = await ask(session, "two?")
    elsewhere = await ask(open_session(provider), "three?")

    # Assert
    assert (followed.text, elsewhere.text) == ("Two.", "Three.")
    assert main.user_texts == ["one?"]


async def test_the_chosen_model_comes_back_and_knows_what_was_said_meanwhile(
    settings: Settings, backed: Backed, clock: Clock
) -> None:
    # Arrange
    main = Model(settings, "main", [limit(), text_turn("Tuesday.")])
    spare = Model(settings, "spare", [text_turn("Monday.")])
    session = open_session(backed(main, spare))
    await ask(session, "what day?")
    clock.now += LONG_REST

    # Act
    turn = await ask(session, "and the next?")

    # Assert
    assert (turn.text, turn.stand_in) == ("Tuesday.", None)
    assert main.user_texts == ["what day?", "and the next?"]
    assert [told.text for told in main.adopted] == ["Monday."]
    assert spare.user_texts == ["what day?"]


async def test_those_in_the_middle_are_told_only_what_they_missed(
    settings: Settings, backed: Backed, clock: Clock
) -> None:
    # Arrange: main, spare, main, spare.
    main = Model(settings, "main", [text_turn("1"), limit(), text_turn("3"), limit()])
    spare = Model(settings, "spare", [text_turn("2"), text_turn("4")])
    session = open_session(backed(main, spare))

    # Act
    answers = []
    for question in ("a", "b", "c", "d"):
        answers.append((await ask(session, question)).text)
        clock.now += LONG_REST

    # Assert
    assert answers == ["1", "2", "3", "4"]
    assert spare.user_texts == ["a", "b", "c", "d"]
    assert [told.text for told in spare.adopted] == ["1", "3"]
    assert [told.text for told in main.adopted] == ["2"]


# What counts as not being able to answer


async def test_a_service_that_hiccups_is_asked_once_more_first(
    settings: Settings, backed: Backed, clock: Clock
) -> None:
    # Arrange
    main = Model(settings, "main", [dropped(), text_turn("Hi.")])

    # Act
    turn = await ask(open_session(backed(main, Model(settings, "spare"))))

    # Assert
    assert (turn.text, turn.stand_in) == ("Hi.", None)
    assert clock.slept == [AGAIN_AFTER]
    assert main.user_texts == ["hello?"]


async def test_a_limit_is_not_asked_about_twice(
    settings: Settings, backed: Backed, clock: Clock
) -> None:
    # Arrange
    main = Model(settings, "main", [limit(), text_turn("never asked")])

    # Act
    await ask(open_session(backed(main, Model(settings, "spare", [text_turn("Hi.")]))))

    # Assert
    assert clock.slept == []
    assert len(main.turns) == 1


async def test_a_request_that_is_wrong_is_not_taken_to_another_model(
    settings: Settings, backed: Backed
) -> None:
    # Arrange
    spare = Model(settings, "spare", [text_turn("Hi.")])
    main = Model(settings, "main", [LLMError("This conversation has grown too long.")])

    # Act & Assert
    with pytest.raises(LLMError, match="too long") as raised:
        await ask(open_session(backed(main, spare)))
    assert not isinstance(raised.value, ModelUnavailable)
    assert spare.user_texts == []


async def test_a_model_that_declines_has_answered(settings: Settings, backed: Backed) -> None:
    # Arrange
    spare = Model(settings, "spare", [text_turn("Sure.")])
    main = Model(settings, "main", [ModelTurn("", StopReason.REFUSAL, Usage())])

    # Act
    turn = await ask(open_session(backed(main, spare)))

    # Assert
    assert turn.stop is StopReason.REFUSAL
    assert spare.user_texts == []


async def test_a_backup_that_cannot_take_the_conversation_is_passed_over(
    settings: Settings, backed: Backed
) -> None:
    # Arrange
    small = Model(settings, "small", [LLMError("prompt is too long")])
    large = Model(settings, "large", [text_turn("Hi.")])

    # Act
    turn = await ask(open_session(backed(Model(settings, "main", [limit()]), small, large)))

    # Assert
    assert turn.stand_in == StandIn("scripted", "large", LIMIT)


async def test_when_none_can_answer_the_chosen_model_says_why(
    settings: Settings, backed: Backed
) -> None:
    # Arrange
    spare = Model(settings, "spare", [dropped(), dropped()])

    # Act & Assert
    with pytest.raises(ModelUnavailable) as raised:
        await ask(open_session(backed(Model(settings, "main", [limit()]), spare)))
    assert str(raised.value) == f"{LIMIT} {NONE_COULD}"


async def test_one_that_rests_is_still_asked_when_nobody_else_can(
    settings: Settings, backed: Backed
) -> None:
    # Arrange: the limit was lifted sooner than it seemed.
    main = Model(settings, "main", [limit(), text_turn("Back.")])
    spare = Model(settings, "spare", [text_turn("Hi."), limit()])
    session = open_session(backed(main, spare))
    await ask(session)

    # Act
    turn = await ask(session, "and now?")

    # Assert
    assert (turn.text, turn.stand_in) == ("Back.", None)


@pytest.mark.parametrize(
    ("failure", "rest"),
    [
        (limit(), LONG_REST),
        (ModelUnavailable("It is down.", passing=True), SHORT_REST),
        (limit(wait=20), 20),
        (limit(wait=90_000), LONGEST_REST),
    ],
)
async def test_how_long_a_model_rests(
    settings: Settings, clock: Clock, failure: ModelUnavailable, rest: float
) -> None:
    # Arrange
    models = [Model(settings, "main", [failure]), Model(settings, "spare", [text_turn("Hi.")])]
    lineup = Lineup[BaseLLMProvider](models, clock=clock, sleep=clock.sleep)
    await ask(open_session(WithBackups(models, lineup)))

    # Act
    clock.now += rest - 1
    just_before = lineup.first()
    clock.now += 1
    after = lineup.first()

    # Assert
    assert (just_before, after) == (1, 0)


async def test_an_answer_that_was_partly_passed_on_is_not_passed_on_again(
    settings: Settings, backed: Backed
) -> None:
    # Arrange
    class Breaks(Model):
        def open_session(self, **given: Any) -> LLMSession:
            session = super().open_session(**given)

            async def complete(on_text: Callable[[str], None] | None = None) -> ModelTurn:
                assert on_text is not None
                on_text("It is ")
                raise limit()

            vars(session)["complete"] = complete
            return session

    spare = Model(settings, "spare", [text_turn("It is Tuesday.")])
    spare.streams = True
    session = open_session(backed(Breaks(settings, "main"), spare))
    session.add_user_text("what day?")
    passed_on: list[str] = []

    # Act
    turn = await session.complete(passed_on.append)

    # Assert
    assert turn.text == "It is Tuesday."
    assert passed_on == ["It is "]


async def test_a_question_that_was_stopped_leaves_nothing_behind(
    settings: Settings, backed: Backed
) -> None:
    # Arrange
    class Hangs(Model):
        def open_session(self, **given: Any) -> LLMSession:
            session = super().open_session(**given)
            quick = session.complete

            async def complete(on_text: Callable[[str], None] | None = None) -> ModelTurn:
                if self.user_texts == ["first?"]:
                    await asyncio.sleep(60)
                return await quick(on_text)

            vars(session)["complete"] = complete
            return session

    main = Hangs(settings, "main", [text_turn("Second.")])
    session = open_session(backed(main, Model(settings, "spare")))
    stopped = asyncio.create_task(ask(session, "first?"))
    await asyncio.sleep(0.01)
    stopped.cancel()
    await asyncio.gather(stopped, return_exceptions=True)

    # Act
    turn = await ask(session, "second?")

    # Assert
    assert turn.text == "Second."
    assert main.user_texts == ["first?", "second?"]


# What a backup is told


async def test_ids_of_calls_are_ones_every_service_takes(
    settings: Settings, backed: Backed
) -> None:
    # Arrange
    strange = "functions.ping:0|" + "x" * 80
    call = ToolCall(strange, "clock__ping", {})
    step = ModelTurn("", StopReason.TOOL_USE, Usage(), (call,))
    main = Model(settings, "main", [step, limit()])
    spare = Model(settings, "spare", [text_turn("Done.")])
    session = open_session(backed(main, spare))
    await ask(session)

    # Act
    session.add_tool_outcomes([ToolOutcome(strange, "pong")])
    await session.complete()

    # Assert
    [told], [result] = spare.adopted[0].tool_calls, spare.outcomes
    assert told.id == result.call_id
    assert len(told.id) <= 64 and told.id.replace("_", "").replace("-", "").isalnum()
    assert main.outcomes[0].call_id == strange


async def test_only_the_latest_pictures_are_kept_for_a_backup(
    settings: Settings, backed: Backed
) -> None:
    # Arrange: with the one of the question, one too many.
    steps = SCREENSHOT_LIMIT
    main = Model(settings, "main", [*[tool_turn(("click", {}))] * steps, limit()])
    spare = Model(settings, "spare", [text_turn("Done.")])
    session = open_session(backed(main, spare))
    session.add_user_text("do it", PICTURE)
    for _ in range(steps):
        await session.complete()
        session.add_tool_outcomes([ToolOutcome("call-0", "Clicked.", image=PICTURE)])

    # Act
    await session.complete()

    # Assert
    kept = [outcome.image is not None for outcome in spare.outcomes]
    assert kept == [False] * (steps - SCREENSHOTS_KEPT) + [True] * SCREENSHOTS_KEPT
    assert spare.outcomes[0].content == f"{SCREENSHOT_REMOVED} Clicked."
    assert spare.user_texts == [f"{SCREENSHOT_REMOVED} do it"]


# On another device


async def test_a_conversation_goes_on_with_any_model_on_another_device(
    settings: Settings, backed: Backed
) -> None:
    # Arrange: on the phone the chosen model can't be reached at all.
    here = Model(settings, "main", [tool_turn(("clock__ping", {})), text_turn("It said pong.")])
    session = open_session(backed(here, Model(settings, "spare")))
    session.add_user_text("ping it", PICTURE)
    await session.complete()
    session.add_tool_outcomes([ToolOutcome("call-0", "pong", is_error=True)])
    await session.complete()
    spare = Model(settings, "spare", [text_turn("Pong.")])
    there = backed(Model(settings, "main", [limit()]), spare)

    # Act: over JSON, as between machines.
    resumed = open_session(there)
    resumed.resume(json.loads(json.dumps(session.transcript())))
    turn = await ask(resumed, "what did it say?")

    # Assert
    assert there.transcripts == ANY_MODEL
    assert turn.text == "Pong."
    assert spare.user_texts == [f"{PICTURE_ELSEWHERE} ping it", "what did it say?"]
    assert [t.text for t in spare.adopted] == ["", "It said pong."]
    assert spare.outcomes == [ToolOutcome("call-0", "pong", is_error=True)]


@pytest.mark.parametrize("sent", [[{"role": "user", "content": "hi"}], [{"kind": "results"}]])
async def test_a_transcript_of_another_kind_is_refused(
    settings: Settings, backed: Backed, sent: list[dict[str, Any]]
) -> None:
    # Arrange
    session = open_session(backed(Model(settings, "main")))

    # Act & Assert
    with pytest.raises(LLMError):
        session.resume(sent)


def test_a_model_without_backups_goes_on_only_with_its_own(settings: Settings) -> None:
    # Act
    provider = build_provider(settings)

    # Assert
    assert provider.transcripts == f"{provider.name} {provider.model}"


# One thing asked


async def test_work_without_a_conversation_has_the_backups_too(
    settings: Settings, backed: Backed
) -> None:
    # Arrange
    main = Model(settings, "main", structured=[limit()])
    provider = backed(main, Model(settings, "spare", structured=[{"facts": []}]))

    # Act
    result = await provider.complete_structured(system="s", prompt="p", schema={})

    # Assert
    assert result.data == {"facts": []}
    assert result.stand_in == StandIn("scripted", "spare", LIMIT)


# Which models there are


def answering(settings: Settings, **changed: str) -> BaseLLMProvider:
    return build_answering(settings.model_copy(update={"llm_provider": "chatgpt"} | changed))


def test_no_backup_changes_nothing(settings: Settings) -> None:
    # Act
    provider = answering(settings)

    # Assert
    assert type(provider) is ChatGPTProvider


@pytest.mark.parametrize(
    ("given", "models"),
    [
        ("anthropic", [("anthropic", "claude-opus-5-5")]),
        (
            " anthropic/claude-sonnet-5-6 , chatgpt/gpt-6.2-sol ",
            [("anthropic", "claude-sonnet-5-6"), ("chatgpt", "gpt-6.2-sol")],
        ),
        # A name with a slash, as some servers have them.
        ("openai_compatible/meta/llama", [("openai_compatible", "meta/llama")]),
        # The chosen one, and one named twice.
        ("chatgpt, anthropic, anthropic/claude-opus-5-5", [("anthropic", "claude-opus-5-5")]),
        # Not set up, and unknown here.
        ("openai, somebody, anthropic", [("anthropic", "claude-opus-5-5")]),
    ],
)
def test_the_backups_are_those_named_that_can_be_had(
    settings: Settings, given: str, models: list[tuple[str, str]]
) -> None:
    # Act
    provider = answering(settings, backup_models=given)

    # Assert
    assert provider.main.name == "chatgpt"
    assert [(backup.name, backup.model) for backup in provider.backups] == models


def test_two_models_of_one_provider_share_its_sign_in(settings: Settings) -> None:
    # Act
    provider = answering(settings, backup_models="chatgpt/gpt-6.2-sol")

    # Assert
    [backup] = provider.backups
    assert isinstance(provider.main, ChatGPTProvider) and isinstance(backup, ChatGPTProvider)
    assert backup.tokens is provider.main.tokens


def test_a_tool_writer_has_the_answering_models_behind_it(settings: Settings) -> None:
    # Arrange
    chosen = settings.model_copy(
        update={
            "llm_provider": "chatgpt",
            "backup_models": "anthropic",
            "tool_writer": "claude_code",
        }
    )
    provider = build_answering(chosen)

    # Act
    writer = build_writer(chosen, provider)

    # Assert
    assert isinstance(writer, StructuredWithBackups)
    assert isinstance(writer.main, ClaudeCode)
    others = writer.backups
    assert [(m.name, m.model) for m in others] == [
        ("chatgpt", chosen.chatgpt_model),
        ("anthropic", chosen.anthropic_model),
    ]
    efforts = [m.settings.effort for m in others if isinstance(m, BaseLLMProvider)]
    assert efforts == [chosen.tool_writer_effort] * 2
    assert provider.main.settings.effort == chosen.effort


def test_the_mac_starts_the_local_server_for_a_backup_too(settings: Settings) -> None:
    # Arrange
    chosen = settings.model_copy(update={"llm_provider": "chatgpt"})

    # Act
    without = _ocp_health_url(chosen)
    with_it = _ocp_health_url(chosen.model_copy(update={"backup_models": "openai_compatible"}))

    # Assert
    assert without is None
    assert with_it == "http://127.0.0.1:3456/health"


# In Settings


def test_settings_offers_backups_by_name_and_shows_their_own_settings(tmp_path: Path) -> None:
    # Arrange
    env = tmp_path / ".env"
    env.write_text(f"{ZONE}GROOT_LLM_PROVIDER=chatgpt\nGROOT_CHATGPT_MODEL=gpt-6.1-terra\n")

    # Act
    change(env, "backup_models", "anthropic, chatgpt/gpt-6.2-sol")
    shown = catalog(Settings(_env_file=env), env)

    # Assert
    row = next(entry for entry in shown["settings"] if entry["name"] == "backup_models")
    assert (row["kind"], row["value"]) == ("list", "anthropic, chatgpt/gpt-6.2-sol")
    assert row["labels"]["anthropic"] == "Anthropic API · claude-opus-5-5"
    assert row["labels"]["chatgpt/gpt-6.2-sol"] == "ChatGPT plan · gpt-6.2-sol"
    assert "openai_compatible" in row["suggestions"]
    # One without a model can be added, to choose it then.
    assert row["labels"]["openai"] == "OpenAI API · no model chosen"
    # The one that answers is no backup.
    assert not {"chatgpt", "chatgpt/gpt-6.1-terra"} & set(row["suggestions"])
    assert shown["providers"] == ["anthropic", "chatgpt"]


def test_a_backup_nobody_knows_is_refused(tmp_path: Path) -> None:
    # Arrange
    env = tmp_path / ".env"
    env.write_text(ZONE)

    # Act & Assert
    with pytest.raises(ConfigError, match="somebody"):
        change(env, "backup_models", "anthropic, somebody")
    assert env.read_text() == ZONE


def test_settings_still_opens_with_a_backup_nobody_knows(tmp_path: Path) -> None:
    # Arrange: an older Groot may not know a provider another device has.
    env = tmp_path / ".env"
    env.write_text(f"{ZONE}GROOT_BACKUP_MODELS=somebody\n")
    settings = Settings(_env_file=env)

    # Act
    shown = catalog(settings, env)

    # Assert
    assert shown["providers"] == [settings.llm_provider]
    assert providers_used(settings) == {settings.llm_provider}


# What the user is told, and what is logged


ALARMS = ServerSpec(name="alarms", command="x", permission=PermissionLevel.REVERSIBLE_WRITE)


def alarms() -> MCPServer:
    server = MCPServer("alarms")

    @server.tool()
    def set_alarm(at: str) -> str:
        return f"Set for {at}."

    return server


@dataclass
class Rig:
    handler: EventHandler
    conn: sqlite3.Connection

    async def ask(self, text: str) -> tuple[str, str]:
        result = await self.handler.handle(UserMessage(text=text))
        return result.answer, result.note

    def logged(self) -> dict[str, Any]:
        [row] = self.conn.execute("SELECT * FROM request_log").fetchall()
        return dict(row)


@asynccontextmanager
async def rigged(settings: Settings, provider: WithBackups) -> AsyncIterator[Rig]:
    conn = connect(None)
    async with ToolHub([(ALARMS, alarms())]) as hub:
        loop = AgentLoop(provider, hub, ActionStore(conn), writes=WriteLog(conn), max_rounds=8)
        handler = EventHandler(settings, loop, RequestLog(conn), {})
        try:
            yield Rig(handler, conn)
        finally:
            await handler.close()


async def test_the_user_hears_once_that_another_model_answers(
    settings: Settings, backed: Backed, clock: Clock
) -> None:
    # Arrange
    main = Model(settings, "main", [limit(), text_turn("Main."), limit()])
    spare = Model(settings, "spare", [text_turn("One."), text_turn("Two."), text_turn("Three.")])
    async with rigged(settings, backed(main, spare)) as rig:
        # Act
        first = await rig.ask("one?")
        second = await rig.ask("two?")
        clock.now += LONG_REST
        back = await rig.ask("main?")
        again = await rig.ask("three?")

    # Assert
    note = f"{LIMIT} spare answered instead."
    assert [first, second] == [("One.", note), ("Two.", "")]
    assert [back, again] == [("Main.", ""), ("Three.", note)]


async def test_a_task_is_done_once_though_the_model_changes(
    settings: Settings, backed: Backed
) -> None:
    # Arrange
    main = Model(settings, "main", [tool_turn(("alarms__set_alarm", {"at": "7:00"})), limit()])
    spare = Model(settings, "spare", [text_turn("Your alarm waits for your yes.")])
    async with rigged(settings, backed(main, spare)) as rig:
        # Act
        result = await rig.handler.handle(UserMessage(text="set an alarm for 7"))
        logged = rig.logged()

    # Assert
    assert [proposal.tool for proposal in result.proposals] == ["alarms__set_alarm"]
    assert json.loads(logged["tools_called"]) == ["alarms__set_alarm"]
    assert (logged["provider"], logged["model"]) == ("scripted", "spare")
    # Both models' tokens count.
    assert logged["input_tokens"] == 30
