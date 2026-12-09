"""The tool hub: connects to every registered MCP server and routes tool calls.

The agent loop sees tools only through this hub, named `<server>__<tool>`.
"""

import json
import os
import re
from collections.abc import Sequence
from contextlib import AsyncExitStack
from dataclasses import dataclass
from types import TracebackType
from typing import Any, Self

from mcp import Client, MCPError, StdioServerParameters
from mcp.server.mcpserver import MCPServer
from mcp.types import TextContent

from groot.config import REPO_ROOT
from groot.domain.permissions import PermissionLevel
from groot.errors import ConfigError, ToolError
from groot.llm.base import ToolSpec
from groot.tools.registry import ServerSpec

type ClientTarget = MCPServer | StdioServerParameters | str

# Tool names the model APIs accept.
TOOL_NAME = re.compile(r"^[a-zA-Z0-9_-]{1,64}$")
SEPARATOR = "__"


@dataclass(frozen=True)
class RegisteredTool:
    spec: ToolSpec  # spec.name is the qualified name the model sees
    server: ServerSpec
    tool_name: str  # the name on the server
    permission: PermissionLevel
    internal: bool  # callable by Groot's jobs only, never offered to the model


@dataclass(frozen=True)
class CallResult:
    content: str
    is_error: bool


def client_target(spec: ServerSpec) -> ClientTarget:
    stdio = spec.stdio_command()
    if stdio is None:
        assert spec.url is not None  # ServerSpec guarantees exactly one target
        return spec.url
    command, args = stdio
    # Child servers inherit only a safe default environment, so forward Groot's
    # own settings explicitly, then the entry's env on top.
    env = {k: v for k, v in os.environ.items() if k.startswith("GROOT_")} | spec.env
    return StdioServerParameters(command=command, args=args, env=env, cwd=REPO_ROOT)


_RUNS_UNASKED = frozenset({PermissionLevel.READ, PermissionLevel.PRIVATE_WRITE})


class ToolHub:
    def __init__(self, servers: Sequence[tuple[ServerSpec, ClientTarget]]) -> None:
        self._servers = servers
        self._clients: dict[str, Client] = {}
        self._tools: dict[str, RegisteredTool] = {}
        self._stack = AsyncExitStack()

    @classmethod
    def from_specs(cls, specs: Sequence[ServerSpec]) -> Self:
        return cls([(spec, client_target(spec)) for spec in specs])

    async def __aenter__(self) -> Self:
        try:
            for spec, target in self._servers:
                client = await self._stack.enter_async_context(Client(target))
                self._clients[spec.name] = client
                await self._register_tools(spec, client)
        except BaseException:
            await self._stack.aclose()
            raise
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        await self._stack.aclose()

    async def _register_tools(self, spec: ServerSpec, client: Client) -> None:
        cursor: str | None = None
        while True:
            page = await client.list_tools(cursor=cursor)
            for tool in page.tools:
                qualified = f"{spec.name}{SEPARATOR}{tool.name}"
                if not TOOL_NAME.match(qualified):
                    raise ConfigError(f"tool name {qualified!r} is not accepted by model APIs")
                self._tools[qualified] = RegisteredTool(
                    spec=ToolSpec(
                        name=qualified,
                        description=tool.description or "",
                        input_schema=dict(tool.input_schema),
                    ),
                    server=spec,
                    tool_name=tool.name,
                    permission=spec.permission_for(tool.name),
                    internal=tool.name in spec.internal_tools,
                )
            cursor = page.next_cursor
            if cursor is None:
                return

    def specs(self, *, exclude: frozenset[PermissionLevel] = frozenset()) -> list[ToolSpec]:
        """The tools offered to the model, sorted so the list caches.

        `exclude` drops tools at levels this run cannot use, such as fills for a
        client that cannot type.
        """
        return [
            t.spec
            for name, t in sorted(self._tools.items())
            if not t.internal and t.permission not in exclude
        ]

    def get(self, qualified_name: str) -> RegisteredTool | None:
        """A tool the model may call. Internal tools are invisible here."""
        tool = self._tools.get(qualified_name)
        return None if tool is None or tool.internal else tool

    def lookup(self, qualified_name: str) -> RegisteredTool | None:
        """Any registered tool, internal ones included. For Groot's own code."""
        return self._tools.get(qualified_name)

    async def read_json(self, qualified_name: str, arguments: dict[str, object]) -> dict[str, Any]:
        """Call a read tool from Groot's own jobs and parse its JSON result."""
        tool = self._registered(qualified_name)
        if tool.permission is not PermissionLevel.READ:
            raise ToolError(f"jobs may only call read tools, not {qualified_name!r}")
        return await self._call_json(tool, arguments)

    async def call_internal_json(
        self, qualified_name: str, arguments: dict[str, object]
    ) -> dict[str, Any]:
        """Call an internal tool, write or not, for Groot's own bookkeeping.

        Only tools the registry lists as internal qualify: the model never sees
        them, so nothing it asks for can reach this path.
        """
        tool = self._registered(qualified_name)
        if not tool.internal:
            raise ToolError(f"{qualified_name!r} is not an internal tool")
        return await self._call_json(tool, arguments)

    async def call_user_json(
        self, qualified_name: str, arguments: dict[str, object]
    ) -> dict[str, Any]:
        """A call the user made directly from a client, such as ticking a to-do.

        Only tools the model may also call qualify, and only at levels that run
        without a confirmation anyway: read and private_write.
        """
        tool = self._registered(qualified_name)
        if tool.internal or tool.permission not in _RUNS_UNASKED:
            raise ToolError(f"{qualified_name!r} cannot be called directly")
        return await self._call_json(tool, arguments)

    def _registered(self, qualified_name: str) -> RegisteredTool:
        tool = self._tools.get(qualified_name)
        if tool is None:
            raise ToolError(f"tool {qualified_name!r} is not registered")
        return tool

    async def _call_json(
        self, tool: RegisteredTool, arguments: dict[str, object]
    ) -> dict[str, Any]:
        qualified_name = tool.spec.name
        result = await self.call(tool, arguments)
        if result.is_error:
            raise ToolError(f"{qualified_name} failed: {result.content}")
        try:
            data: dict[str, Any] = json.loads(result.content)
        except json.JSONDecodeError as exc:
            raise ToolError(f"{qualified_name} did not return JSON") from exc
        return data

    async def call(self, tool: RegisteredTool, arguments: dict[str, object]) -> CallResult:
        client = self._clients[tool.server.name]
        try:
            result = await client.call_tool(tool.tool_name, arguments)
        except MCPError as exc:
            raise ToolError(f"{tool.spec.name} failed: {exc}") from exc
        parts = [
            block.text if isinstance(block, TextContent) else f"[{block.type} content omitted]"
            for block in result.content
        ]
        return CallResult(content="\n".join(parts), is_error=result.is_error)
