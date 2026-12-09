from collections.abc import Sequence
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import pytest
from mcp.server.mcpserver import MCPServer

from groot.config import REPO_ROOT, Settings
from groot.domain.calendar import HoldCalendar
from groot.llm.base import (
    BaseLLMProvider,
    ImageInput,
    LLMSession,
    ModelTurn,
    StopReason,
    StructuredResult,
    ToolCall,
    ToolOutcome,
    ToolSpec,
    Usage,
)
from groot.servers.rules.server import build_server
from groot.servers.rules.sources import FixtureCalendarSource, FixtureMailSource
from groot.tools.registry import ServerSpec, load_servers

IST = ZoneInfo("Asia/Kolkata")
FIXTURE = REPO_ROOT / "config" / "fixtures" / "calendar.json"
MAIL_FIXTURE = REPO_ROOT / "config" / "fixtures" / "mail.json"
RULEBOOK_EXAMPLE = REPO_ROOT / "config" / "rulebook.example.toml"


def shipped_spec(name: str) -> ServerSpec:
    """A server's entry from the real config/servers.toml."""
    specs = {s.name: s for s in load_servers(REPO_ROOT / "config" / "servers.toml")}
    return specs[name]


def rules_server(holds: HoldCalendar | None = None) -> MCPServer:
    """The rules server over the fixtures and the example rulebook, in-process."""
    return build_server(
        tz=IST,
        calendar=FixtureCalendarSource(FIXTURE, IST),
        mail=FixtureMailSource(MAIL_FIXTURE, IST),
        rulebook_path=RULEBOOK_EXAMPLE,
        holds=holds,
    )


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    return Settings(
        timezone="Asia/Kolkata",
        data_dir=tmp_path,
        google_source="fixture",
        _env_file=None,
    )


def text_turn(text: str) -> ModelTurn:
    return ModelTurn(text=text, stop=StopReason.END, usage=Usage(input_tokens=10, output_tokens=5))


def tool_turn(*calls: tuple[str, dict[str, object]]) -> ModelTurn:
    return ModelTurn(
        text="",
        stop=StopReason.TOOL_USE,
        usage=Usage(input_tokens=20, output_tokens=8, cache_read_tokens=4),
        tool_calls=tuple(
            ToolCall(id=f"call-{i}", name=name, arguments=args)
            for i, (name, args) in enumerate(calls)
        ),
    )


class ScriptedSession(LLMSession):
    def __init__(self, provider: "ScriptedProvider") -> None:
        self._provider = provider

    def add_user_text(self, text: str, image: ImageInput | None = None) -> None:
        self._provider.user_texts.append(text)
        self._provider.user_images.append(image)

    def add_tool_outcomes(self, outcomes: Sequence[ToolOutcome]) -> None:
        self._provider.outcomes.extend(outcomes)

    async def complete(self) -> ModelTurn:
        return self._provider.turns.pop(0)


class ScriptedProvider(BaseLLMProvider):
    """Plays back a fixed list of model turns and records what the loop sent."""

    name = "scripted"

    def __init__(
        self,
        settings: Settings,
        turns: list[ModelTurn],
        structured: list[dict[str, Any]] | None = None,
    ) -> None:
        super().__init__(settings)
        self.turns = turns
        self.structured = structured or []
        self.prompts: list[str] = []
        self.systems: list[str] = []
        self.tools: list[ToolSpec] = []
        self.user_texts: list[str] = []
        self.user_images: list[ImageInput | None] = []
        self.outcomes: list[ToolOutcome] = []

    def open_session(self, *, system: str, tools: Sequence[ToolSpec]) -> LLMSession:
        self.systems.append(system)
        self.tools = list(tools)
        return ScriptedSession(self)

    @property
    def model(self) -> str:
        return "scripted-1"

    async def complete_structured(
        self, *, system: str, prompt: str, schema: dict[str, Any]
    ) -> StructuredResult:
        self.systems.append(system)
        self.prompts.append(prompt)
        return StructuredResult(data=self.structured.pop(0), usage=Usage(50, 10))
