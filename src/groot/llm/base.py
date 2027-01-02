"""The provider-neutral model interface.

The agent loop depends only on this module. Vendor SDKs are imported by
adapters alone, and each adapter keeps its vendor-format transcript inside its
LLMSession so the loop never sees vendor message shapes.
"""

import copy
from abc import ABC, abstractmethod
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any, ClassVar, Self

from groot.config import Effort, Settings
from groot.domain.attachments import PictureType
from groot.domain.signins import Renewals
from groot.errors import LLMError, ModelUnavailable


@dataclass(frozen=True)
class ToolSpec:
    name: str
    description: str
    input_schema: dict[str, Any]
    # A step on the user's Mac, answered with a screenshot: an old result is
    # stale once later steps have run, so adapters may clear it.
    mac_step: bool = False


@dataclass(frozen=True)
class ToolCall:
    id: str
    name: str
    arguments: dict[str, Any]


@dataclass(frozen=True)
class ImageInput:
    """An image for the model: the user's window, the screen after a step, or a picture the
    user sent."""

    media_type: PictureType
    data_base64: str

    @property
    def data_url(self) -> str:
        return f"data:{self.media_type};base64,{self.data_base64}"


@dataclass(frozen=True)
class ToolOutcome:
    call_id: str
    content: str
    is_error: bool = False
    # The screen after a step on the user's Mac.
    image: ImageInput | None = None


# A task on the Mac returns a screenshot every step (about 2,000 tokens each).
# Each request reads the one before it from the prompt cache, but only while the
# transcript has only grown: removing one old screenshot re-writes the whole
# conversation into the cache. So screenshots stay untouched until
# SCREENSHOT_LIMIT of them are in the transcript, then all but the latest
# SCREENSHOTS_KEPT go at once, and the cache is rebuilt once per batch rather
# than every step. The limit also keeps a request under OCP's 20 images.
SCREENSHOT_LIMIT = 12
SCREENSHOTS_KEPT = 3
SCREENSHOT_REMOVED = "[An earlier screenshot, removed to save space.]"
# Beside those, a request holds this many of the pictures the user sent: the latest.
PICTURES_KEPT = 8
PICTURE_REMOVED = (
    "[A picture the user sent earlier, removed to save space. They can send it again.]"
)
# In place of a reply without words, which not every service takes.
NO_WORDS = "[No words.]"
# Pictures aren't sent between the user's devices.
PICTURE_ELSEWHERE = "[A picture seen on the user's other device. It isn't here.]"
_PICTURES = frozenset({"image", "input_image", "image_url"})


def without_pictures(said: Any, *, text_type: str = "text") -> Any:
    """A copy of a transcript, or a part of one, with a note where a picture was."""
    if isinstance(said, list):
        return [without_pictures(part, text_type=text_type) for part in said]
    if not isinstance(said, dict):
        return said
    if said.get("type") in _PICTURES:
        return {"type": text_type, "text": PICTURE_ELSEWHERE}
    # What the model asked of a tool is its own words: they stay as they are.
    return {
        key: value if key == "input" else without_pictures(value, text_type=text_type)
        for key, value in said.items()
    }


@dataclass(frozen=True)
class Usage:
    input_tokens: int = 0
    output_tokens: int = 0
    cache_read_tokens: int = 0
    cache_write_tokens: int = 0

    def __add__(self, other: "Usage") -> "Usage":
        return Usage(
            input_tokens=self.input_tokens + other.input_tokens,
            output_tokens=self.output_tokens + other.output_tokens,
            cache_read_tokens=self.cache_read_tokens + other.cache_read_tokens,
            cache_write_tokens=self.cache_write_tokens + other.cache_write_tokens,
        )


class StopReason(StrEnum):
    END = "end"
    TOOL_USE = "tool_use"
    MAX_TOKENS = "max_tokens"
    REFUSAL = "refusal"
    OTHER = "other"


@dataclass(frozen=True)
class StandIn:
    """A model that answered in place of the one the user chose, and why it had to."""

    provider: str
    model: str
    because: str


@dataclass(frozen=True)
class ModelTurn:
    text: str
    stop: StopReason
    usage: Usage
    tool_calls: Sequence[ToolCall] = field(default_factory=tuple)
    # Set when a backup wrote it (llm/backup.py).
    stand_in: StandIn | None = None


# Receives the reply's text piece by piece as the model writes it.
TextSink = Callable[[str], None]


class LLMSession(ABC):
    """One conversation with the model. Holds the transcript in vendor format."""

    @abstractmethod
    def add_user_text(
        self, text: str, image: ImageInput | None = None, files: Sequence[ImageInput] = ()
    ) -> None:
        """`image` is the screen, which makes way for later ones. `files` are pictures the
        user sent, which stay."""

    @abstractmethod
    def add_tool_outcomes(self, outcomes: Sequence[ToolOutcome]) -> None: ...

    @abstractmethod
    async def complete(self, on_text: TextSink | None = None) -> ModelTurn:
        """Send the transcript, append the model's reply to it, and return the reply.

        `on_text` receives the answer's text as it is written, from adapters that
        stream; the others never call it. Text written ahead of a tool call is
        not part of the answer: an adapter that can't tell leaves it out."""

    @abstractmethod
    def adopt(self, turn: ModelTurn) -> None:
        """Append a reply another model gave to what was said here, as if it were this one's.
        What its tool calls brought follows in `add_tool_outcomes`, as always."""

    def prepare(self) -> bool:
        """Start getting ready for the next turn, without waiting. True if the
        session is ready or getting there, False if it can do nothing ahead.

        A question is on its way: an adapter that can shorten the wait for its
        answer does so here, sending nothing the transcript doesn't already hold.
        """
        return False

    def transcript(self) -> list[dict[str, Any]] | None:
        """All that was said so far, in the vendor's format as JSON, for another of the
        user's devices to go on with. Pictures stay behind. None: it can't go on elsewhere,
        so that device starts from the last few exchanges."""
        return None

    def resume(self, transcript: Sequence[dict[str, Any]]) -> None:
        """Goes on, in a new session, from the `transcript` of one with the same provider
        and model on another device."""
        raise LLMError("this model can't go on with a conversation from another device")


@dataclass(frozen=True)
class StructuredResult:
    data: dict[str, Any]
    usage: Usage
    # Set when a backup wrote it.
    stand_in: StandIn | None = None


# Who got ready for a question ahead of it, and what that took when it is known.
PreparedReport = Callable[["StructuredModel", Usage | None], None]

# What a service answers with when it has nothing for this account or model, or for anybody
# just now. Anything else is about the request itself.
_UNAVAILABLE = frozenset({401, 402, 403, 404, 408, 425, 429})
_PASSING = frozenset({408, 425})
SDK_RETRIES = 2
# A wait the service asks for that is short enough to just try again.
_BRIEFLY = 2.0


def status_error(message: str, status: int, headers: Mapping[str, str]) -> LLMError:
    """The error for an HTTP status: whether another model could answer instead."""
    passing = status in _PASSING or status >= 500
    if not passing and status not in _UNAVAILABLE:
        return LLMError(message)
    wait = _retry_after(headers)
    return ModelUnavailable(
        message, passing=passing, again=passing and (wait or 0.0) <= _BRIEFLY, wait=wait
    )


def retries(settings: Settings) -> int:
    """How often an SDK asks again by itself, which can take a minute. With a backup Groot
    does it, and turns to that one instead of waiting."""
    return 0 if settings.backup_models else SDK_RETRIES


def _retry_after(headers: Mapping[str, str]) -> float | None:
    """In seconds. A date, which services for models don't send, counts as not given."""
    try:
        return max(float(headers.get("retry-after", "")), 0.0)
    except ValueError:
        return None


class StructuredModel(ABC):
    """A model asked for one thing, with no tools and no conversation."""

    name: ClassVar[str]
    #: Models to offer before the provider has been asked, newest first.
    known_models: ClassVar[tuple[str, ...]] = ()
    #: The one for work worth waiting for, when none is chosen. Empty: the one that answers.
    strongest: ClassVar[str] = ""

    @property
    @abstractmethod
    def model(self) -> str: ...

    @property
    def main(self) -> "StructuredModel":
        """The one the user chose: itself, but for one with backups."""
        return self

    def share_sign_in(self, renewals: Renewals) -> None:
        """Leaves renewing the sign-in to the one of the user's devices that does it. Nothing
        to do for a provider whose sign-in several can use side by side."""
        return None

    @abstractmethod
    async def complete_structured(
        self, *, system: str, prompt: str, schema: dict[str, Any]
    ) -> StructuredResult:
        """One request, no tools, whose reply is JSON matching `schema`."""


class BaseLLMProvider(StructuredModel):
    #: The setting naming this provider's model, so Settings can offer a menu for it.
    model_setting: ClassVar[str]

    @staticmethod
    async def warm_up() -> None:
        """Load local libraries only. No client, sign-in or network request."""

    @classmethod
    async def list_models(cls, settings: Settings) -> list[str]:
        """The models the provider offers right now, for Settings' menu.

        Empty when it has no way to list them. Raises LLMError when it can't be reached.
        """
        return []

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.on_prepared: Callable[[Usage | None], None] | None = None

    @property
    def main(self) -> "BaseLLMProvider":
        return self

    @property
    def backups(self) -> Sequence["BaseLLMProvider"]:
        """Those that stand in for it, in the user's order."""
        return ()

    @property
    def transcripts(self) -> str:
        """What can go on with a transcript from here: the same model of the same provider."""
        return f"{self.name} {self.model}"

    def when_prepared(self, report: PreparedReport) -> None:
        """`report` hears of each time it got ready for a question ahead of it."""
        self.on_prepared = lambda usage: report(self, usage)

    def with_settings(self, settings: Settings) -> Self:
        """The same provider, client and sign-in, with another model or effort. Two of
        their own could renew one sign-in at the same moment and end it."""
        other = copy.copy(self)
        other.settings = settings
        return other

    @abstractmethod
    def open_session(
        self, *, system: str, tools: Sequence[ToolSpec], effort: Effort | None = None
    ) -> LLMSession:
        """A conversation; `effort` overrides the setting for it (quicker for a
        spoken conversation)."""
