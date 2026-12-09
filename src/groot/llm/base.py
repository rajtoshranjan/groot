"""The provider-neutral model interface.

The agent loop depends only on this module. Vendor SDKs are imported by
adapters alone, and each adapter keeps its vendor-format transcript inside its
LLMSession so the loop never sees vendor message shapes.
"""

from abc import ABC, abstractmethod
from collections.abc import Sequence
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any, ClassVar, Literal

from groot.config import Settings


@dataclass(frozen=True)
class ToolSpec:
    name: str
    description: str
    input_schema: dict[str, Any]


@dataclass(frozen=True)
class ToolCall:
    id: str
    name: str
    arguments: dict[str, Any]


@dataclass(frozen=True)
class ToolOutcome:
    call_id: str
    content: str
    is_error: bool = False


@dataclass(frozen=True)
class ImageInput:
    """An image sent with the user's turn, such as a screenshot of their window."""

    media_type: Literal["image/jpeg", "image/png"]
    data_base64: str

    @property
    def data_url(self) -> str:
        return f"data:{self.media_type};base64,{self.data_base64}"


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
class ModelTurn:
    text: str
    stop: StopReason
    usage: Usage
    tool_calls: Sequence[ToolCall] = field(default_factory=tuple)


class LLMSession(ABC):
    """One conversation with the model. Holds the transcript in vendor format."""

    @abstractmethod
    def add_user_text(self, text: str, image: ImageInput | None = None) -> None: ...

    @abstractmethod
    def add_tool_outcomes(self, outcomes: Sequence[ToolOutcome]) -> None: ...

    @abstractmethod
    async def complete(self) -> ModelTurn:
        """Send the transcript, append the model's reply to it, and return the reply."""


@dataclass(frozen=True)
class StructuredResult:
    data: dict[str, Any]
    usage: Usage


class BaseLLMProvider(ABC):
    name: ClassVar[str]

    def __init__(self, settings: Settings) -> None:
        self.settings = settings

    @property
    @abstractmethod
    def model(self) -> str: ...

    @abstractmethod
    def open_session(self, *, system: str, tools: Sequence[ToolSpec]) -> LLMSession: ...

    @abstractmethod
    async def complete_structured(
        self, *, system: str, prompt: str, schema: dict[str, Any]
    ) -> StructuredResult:
        """One request, no tools, whose reply is JSON matching `schema`."""
