"""Models that stand in for the one the user chose, for as long as it can't answer.

The chosen model is always asked first. When it can't be had (a usage limit, a sign-in
that ran out, no connection, a service that is down), the next one in the user's order goes
on from where the conversation is: it is told all that was said and every tool's result so
far, so nothing that was done is done again. A model that declines to answer, or a request
that is wrong, isn't taken to another one.

A conversation is kept here in words every model takes (`_Said`), beside what each
adapter keeps in its vendor's own. So it can also come back to the chosen model, and go on
with any of these on another of the user's devices.
"""

import asyncio
import logging
import re
import time
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass, field, replace
from typing import Annotated, Any, Generic, Literal, Self, TypeAlias, TypeVar

from pydantic import BaseModel, Field, TypeAdapter, ValidationError

from groot.config import Effort, Settings
from groot.domain.signins import Renewals
from groot.errors import LLMError, ModelUnavailable
from groot.llm.base import (
    PICTURE_ELSEWHERE,
    SCREENSHOT_LIMIT,
    SCREENSHOT_REMOVED,
    SCREENSHOTS_KEPT,
    BaseLLMProvider,
    ImageInput,
    LLMSession,
    ModelTurn,
    PreparedReport,
    StandIn,
    StopReason,
    StructuredModel,
    StructuredResult,
    TextSink,
    ToolCall,
    ToolOutcome,
    ToolSpec,
    Usage,
)

log = logging.getLogger(__name__)

M = TypeVar("M", bound=StructuredModel)
T = TypeVar("T")

# How long a model that couldn't answer isn't asked first again: when it may have been over in
# a moment, and when not (a limit, a sign-in), unless the service said for how long.
SHORT_REST = 60.0
LONG_REST = 300.0
LONGEST_REST = 3600.0
# Before a service that failed is asked the same once more.
AGAIN_AFTER = 0.7
# What a transcript from here is marked with: any model goes on with it, and nothing older.
ANY_MODEL = "any model 1"
NONE_COULD = "No backup model could answer either."


@dataclass(frozen=True)
class _Resting:
    until: float
    because: str


class Lineup(Generic[M]):
    """The chosen model and those that stand in for it, in order, and which of them can't
    answer for now. Shared by all conversations: each needn't find out for itself."""

    def __init__(
        self,
        models: Sequence[M],
        *,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ) -> None:
        self.models = tuple(models)
        self._clock = clock
        self._sleep = sleep
        self._resting: dict[int, _Resting] = {}

    def rests(self, index: int) -> bool:
        resting = self._resting.get(index)
        return resting is not None and self._clock() < resting.until

    def first(self) -> int:
        """The one to ask: the chosen one, unless it can't answer for now."""
        return next((i for i in range(len(self.models)) if not self.rests(i)), 0)

    def stand_in(self, index: int) -> StandIn | None:
        """Who answered and why, when it wasn't the chosen one."""
        if not index:
            return None
        why = self._resting.get(0)
        model = self.models[index]
        return StandIn(model.name, model.model, why.because if why else "")

    async def ask(self, attempt: Callable[[int], Awaitable[T]], *, first: int) -> tuple[int, T]:
        """What `attempt` gets from the first model that can answer, and which one it was."""
        failed: LLMError | None = None
        for index in self._order(first):
            try:
                got = await self._twice(index, attempt)
            except ModelUnavailable as exc:
                self._rest(index, exc)
                failed = exc if failed is None or index == 0 else failed
            except LLMError:
                if failed is None:
                    # Nothing is wrong with the model: another one is no answer to this.
                    raise
                log.warning("%s could not stand in", self.models[index].name)
            else:
                self._resting.pop(index, None)
                return index, got
        assert failed is not None  # there is always one to ask
        if len(self.models) == 1:
            raise failed
        raise ModelUnavailable(f"{failed} {NONE_COULD}") from failed

    def _order(self, first: int) -> list[int]:
        """`first`, then the others as the user put them, those that rest at the very end."""
        if self.rests(first):
            first = self.first()
        others = [index for index in range(len(self.models)) if index != first]
        return [first, *sorted(others, key=self.rests)]

    async def _twice(self, index: int, attempt: Callable[[int], Awaitable[T]]) -> T:
        try:
            return await attempt(index)
        except ModelUnavailable as exc:
            if not exc.again:
                raise
        await self._sleep(AGAIN_AFTER)
        return await attempt(index)

    def _rest(self, index: int, exc: ModelUnavailable) -> None:
        usual = SHORT_REST if exc.passing else LONG_REST
        rest = min(max(exc.wait or usual, AGAIN_AFTER), LONGEST_REST)
        self._resting[index] = _Resting(self._clock() + rest, str(exc))
        # Why in a word only: a service's own message can quote what was said.
        why = type(exc.__cause__ or exc).__name__
        log.warning("%s can't answer for now (%s)", self.models[index].name, why)

    async def structured(
        self, *, system: str, prompt: str, schema: dict[str, Any]
    ) -> StructuredResult:
        def attempt(index: int) -> Awaitable[StructuredResult]:
            return self.models[index].complete_structured(
                system=system, prompt=prompt, schema=schema
            )

        index, result = await self.ask(attempt, first=self.first())
        return replace(result, stand_in=self.stand_in(index))


class StructuredWithBackups(StructuredModel):
    """One thing asked of the first of several models that can answer."""

    name = "with_backups"

    def __init__(self, models: Sequence[StructuredModel]) -> None:
        self._lineup = Lineup(models)

    @property
    def main(self) -> StructuredModel:
        return self._lineup.models[0]

    @property
    def backups(self) -> Sequence[StructuredModel]:
        return self._lineup.models[1:]

    @property
    def model(self) -> str:
        return self.main.model

    def share_sign_in(self, renewals: Renewals) -> None:
        for model in self._lineup.models:
            model.share_sign_in(renewals)

    async def complete_structured(
        self, *, system: str, prompt: str, schema: dict[str, Any]
    ) -> StructuredResult:
        return await self._lineup.structured(system=system, prompt=prompt, schema=schema)


class WithBackups(BaseLLMProvider):
    """The model that answers, with others that stand in for it."""

    name = "with_backups"

    def __init__(
        self, models: Sequence[BaseLLMProvider], lineup: Lineup[BaseLLMProvider] | None = None
    ) -> None:
        super().__init__(models[0].settings)
        self.lineup = lineup or Lineup(models)

    @property
    def main(self) -> BaseLLMProvider:
        return self.lineup.models[0]

    @property
    def backups(self) -> Sequence[BaseLLMProvider]:
        return self.lineup.models[1:]

    @property
    def model(self) -> str:
        return self.main.model

    @property
    def transcripts(self) -> str:
        return ANY_MODEL

    def when_prepared(self, report: PreparedReport) -> None:
        for model in self.lineup.models:
            model.when_prepared(report)

    def share_sign_in(self, renewals: Renewals) -> None:
        for model in self.lineup.models:
            model.share_sign_in(renewals)

    def with_settings(self, settings: Settings) -> Self:
        return type(self)([self.main.with_settings(settings), *self.backups])

    def open_session(
        self, *, system: str, tools: Sequence[ToolSpec], effort: Effort | None = None
    ) -> LLMSession:
        return BackedUpSession(
            self.lineup, lambda model: model.open_session(system=system, tools=tools, effort=effort)
        )

    async def complete_structured(
        self, *, system: str, prompt: str, schema: dict[str, Any]
    ) -> StructuredResult:
        return await self.lineup.structured(system=system, prompt=prompt, schema=schema)


# A conversation in words every model takes


class _Call(BaseModel):
    id: str
    name: str
    arguments: dict[str, Any]


class _Result(BaseModel):
    id: str
    content: str
    error: bool = False


class _User(BaseModel):
    kind: Literal["user"] = "user"
    text: str


class _Reply(BaseModel):
    kind: Literal["reply"] = "reply"
    text: str
    calls: list[_Call] = []


class _Results(BaseModel):
    kind: Literal["results"] = "results"
    results: list[_Result]


_Part = Annotated[_User | _Reply | _Results, Field(discriminator="kind")]
_TRANSCRIPT: TypeAdapter[list[_Part]] = TypeAdapter(list[_Part])


@dataclass(frozen=True)
class _Asked:
    text: str
    image: ImageInput | None = None
    # Pictures the user sent.
    files: tuple[ImageInput, ...] = ()


@dataclass(frozen=True)
class _Done:
    outcomes: tuple[ToolOutcome, ...]


_Said: TypeAlias = _Asked | _Done | ModelTurn


@dataclass
class _Opened:
    session: LLMSession
    # How much of what was said it has.
    heard: int = 0
    # The calls in replies it took over from another model, by the id they had there.
    adopted: set[str] = field(default_factory=set)


class BackedUpSession(LLMSession):
    """One conversation, whichever of the models is the one to answer next. Each has a
    session of its own, which hears what it missed before it is asked."""

    def __init__(
        self, lineup: Lineup[BaseLLMProvider], open_: Callable[[BaseLLMProvider], LLMSession]
    ) -> None:
        self._lineup = lineup
        self._open = open_
        self._at = lineup.first()
        self._said: list[_Said] = []
        self._opened: dict[int, _Opened] = {}

    def add_user_text(
        self, text: str, image: ImageInput | None = None, files: Sequence[ImageInput] = ()
    ) -> None:
        self._said.append(_Asked(text, image, tuple(files)))
        self._drop_old_images()
        # A task goes on with the model that is at it. A new question is for the chosen one.
        self._at = self._lineup.first()

    def add_tool_outcomes(self, outcomes: Sequence[ToolOutcome]) -> None:
        self._said.append(_Done(tuple(outcomes)))
        self._drop_old_images()

    async def complete(self, on_text: TextSink | None = None) -> ModelTurn:
        sink = on_text

        def write(piece: str) -> None:
            # Once a part was passed on, the next try gives its answer as a whole only.
            nonlocal sink
            sink = None
            if on_text is not None:
                on_text(piece)

        async def attempt(index: int) -> ModelTurn:
            return await self._caught_up(index).complete(write if sink else None)

        self._at, turn = await self._lineup.ask(attempt, first=self._at)
        # Its own session has it, in full. The others are told of it when they are asked.
        self._said.append(turn)
        self._opened[self._at].heard = len(self._said)
        stand_in = self._lineup.stand_in(self._at)
        return replace(turn, stand_in=stand_in) if stand_in else turn

    def adopt(self, turn: ModelTurn) -> None:
        self._said.append(turn)

    def prepare(self) -> bool:
        self._at = self._lineup.first()
        return self._caught_up(self._at).prepare()

    def transcript(self) -> list[dict[str, Any]]:
        said: list[_User | _Reply | _Results] = []
        for part in self._said:
            match part:
                case _Asked(text, image, files):
                    seen = image is not None or files
                    said.append(_User(text=f"{PICTURE_ELSEWHERE} {text}" if seen else text))
                case _Done(outcomes):
                    said.append(_Results(results=[_result(outcome) for outcome in outcomes]))
                case ModelTurn(text=text, tool_calls=calls):
                    kept = [_Call(id=c.id, name=c.name, arguments=c.arguments) for c in calls]
                    said.append(_Reply(text=text, calls=kept))
        return [part.model_dump(mode="json") for part in said]

    def resume(self, transcript: Sequence[dict[str, Any]]) -> None:
        try:
            said = _TRANSCRIPT.validate_python(transcript)
        except ValidationError as exc:
            raise LLMError("the conversation couldn't be read") from exc
        for part in said:
            match part:
                case _User(text=text):
                    self._said.append(_Asked(text))
                case _Results(results=results):
                    outcomes = (ToolOutcome(r.id, r.content, is_error=r.error) for r in results)
                    self._said.append(_Done(tuple(outcomes)))
                case _Reply(text=text, calls=calls):
                    kept = tuple(ToolCall(c.id, c.name, c.arguments) for c in calls)
                    stop = StopReason.TOOL_USE if kept else StopReason.END
                    self._said.append(ModelTurn(text, stop, Usage(), kept))

    def _caught_up(self, index: int) -> LLMSession:
        """The session of that model, with all that was said since it last heard."""
        opened = self._opened.get(index)
        if opened is None:
            opened = self._opened[index] = _Opened(self._open(self._lineup.models[index]))
        missed = self._said[opened.heard :]
        opened.heard = len(self._said)
        for part in missed:
            match part:
                case _Asked(text, image, files):
                    opened.session.add_user_text(text, image, files)
                case _Done(outcomes):
                    known = opened.adopted
                    opened.session.add_tool_outcomes(
                        [
                            replace(o, call_id=_portable(o.call_id)) if o.call_id in known else o
                            for o in outcomes
                        ]
                    )
                case ModelTurn(tool_calls=calls):
                    opened.adopted.update(call.id for call in calls)
                    ours = tuple(replace(call, id=_portable(call.id)) for call in calls)
                    opened.session.adopt(replace(part, tool_calls=ours))
        return opened.session

    def _drop_old_images(self) -> None:
        """A task on the Mac brings a picture with every step: as in an adapter's own
        transcript, only the latest few are kept once there are many."""
        seen = [i for i, part in enumerate(self._said) if _pictures(part)]
        if sum(_pictures(self._said[i]) for i in seen) <= SCREENSHOT_LIMIT:
            return
        for index in seen[:-SCREENSHOTS_KEPT]:
            self._said[index] = _without_pictures(self._said[index])


def _result(outcome: ToolOutcome) -> _Result:
    content = outcome.content
    if outcome.image is not None:
        content = f"{PICTURE_ELSEWHERE} {content}"
    return _Result(id=outcome.call_id, content=content, error=outcome.is_error)


def _pictures(part: _Said) -> int:
    match part:
        case _Asked(image=image):
            return int(image is not None)
        case _Done(outcomes):
            return sum(outcome.image is not None for outcome in outcomes)
        case _:
            return 0


def _without_pictures(part: _Said) -> _Said:
    match part:
        case _Asked(text, image, files) if image is not None:
            return _Asked(f"{SCREENSHOT_REMOVED} {text}", files=files)
        case _Done(outcomes):
            return _Done(
                tuple(
                    o
                    if o.image is None
                    else replace(o, image=None, content=f"{SCREENSHOT_REMOVED} {o.content}")
                    for o in outcomes
                )
            )
        case _:
            return part


def _portable(call_id: str) -> str:
    """The id of a call in characters and a length every service takes."""
    return re.sub(r"[^A-Za-z0-9_-]", "_", call_id)[-64:]
