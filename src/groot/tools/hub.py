"""The tool hub: connects to every registered MCP server and routes tool calls.

The agent loop sees tools only through this hub, named `<server>__<tool>`.
On a phone, built-ins with fixed schemas can connect on first use. A server you added is
kept apart: it gets only its own environment, a time limit to answer, and if
it fails to start or offers a tool name model APIs refuse, that server or tool
is skipped and reported in `problems` instead of stopping Groot. One that fails
later costs only its own calls (`tools/link.py`).

One that doesn't start here but works on another of the user's devices, or that they keep
to one, is listed all the same, in the words that device gave (`tools/known.py`). A call to
it goes there (`elsewhere`); nothing but this hub knows that it does.
"""

import json
import re
from collections.abc import AsyncIterator, Callable, Mapping, Sequence
from contextlib import AbstractAsyncContextManager, AsyncExitStack
from dataclasses import dataclass, field, replace
from functools import partial
from pathlib import Path
from types import TracebackType
from typing import Any, Self, TypeAlias

import httpx2
from mcp import Client, MCPError
from mcp.types import ImageContent, TextContent

from groot.domain.permissions import PermissionLevel
from groot.domain.signins import Renewals
from groot.errors import AuthError, ConfigError, SignInElsewhere, ToolError
from groot.llm.base import ImageInput, ToolSpec
from groot.tools import oauth
from groot.tools.connect import (
    ClientTarget,
    LocalServerFactory,
    client_target,
    open_client,
    reason,
    root_cause,
)
from groot.tools.elsewhere import Elsewhere
from groot.tools.known import KnownTool, KnownTools
from groot.tools.link import Link
from groot.tools.registry import ServerSpec

# Tool names the model APIs accept.
TOOL_NAME = re.compile(r"[a-zA-Z0-9_-]{1,64}")
SEPARATOR = "__"
# A server you added: seconds it may take to answer, and how much of its tool
# descriptions and results reach the model.
ADDED_TIMEOUT = 30.0
ADDED_DESCRIPTION_LIMIT = 1000
ADDED_RESULT_LIMIT = 20_000
# The most a tool may return to code that sorts through it outside the model.
WHOLE_RESULT_LIMIT = 2_000_000


@dataclass(frozen=True)
class RegisteredTool:
    spec: ToolSpec  # spec.name is the qualified name the model sees
    server: ServerSpec
    tool_name: str  # the name on the server
    permission: PermissionLevel
    internal: bool  # callable by Groot's jobs only, never offered to the model
    # What the server claims (readOnlyHint): shown to you when you choose a
    # level, never used as one.
    says_read_only: bool = False
    # What it says it returns, if it does: for code that calls it (agent/code.py).
    output_schema: dict[str, Any] | None = None
    # Its server works only on another of the user's devices.
    away: bool = False


@dataclass(frozen=True)
class CallResult:
    content: str
    is_error: bool
    # The last JPEG or PNG the tool returned, such as the screen after a step.
    image: ImageInput | None = None
    # Where a first-party tool's own time went, in ms per stage (a Mac step's
    # `helper:act`, `helper:settle`...). Numbers only; never shown to the model.
    timings: dict[str, int] = field(default_factory=dict)
    # A Mac step's closing line for the user, when the model said the step ends
    # the task and it visibly worked. Only from Groot's own servers.
    finished: str | None = None
    # What the user answered a Mac step's card with, in their own words, instead
    # of yes or no: the step was not done. Only from Groot's own servers.
    said: str = ""


# Signs requests to a server with your Google sign-in, or raises AuthError.
GoogleSigner: TypeAlias = Callable[[ServerSpec], httpx2.Auth]

_RUNS_UNASKED = frozenset({PermissionLevel.READ, PermissionLevel.PRIVATE_WRITE})


async def descriptions(client: Client) -> AsyncIterator[KnownTool]:
    """The complete MCP listing in server order, also used at APK build time."""
    cursor: str | None = None
    while True:
        page = await client.list_tools(cursor=cursor)
        for tool in page.tools:
            yield KnownTool.model_construct(
                name=tool.name,
                description=tool.description or "",
                input_schema=dict(tool.input_schema),
                output_schema=tool.output_schema,
                says_read_only=bool(tool.annotations and tool.annotations.read_only_hint),
            )
        cursor = page.next_cursor
        if cursor is None:
            return


def _open_local(
    factory: LocalServerFactory, spec: ServerSpec
) -> AbstractAsyncContextManager[Client]:
    return open_client(factory(spec))


@dataclass(frozen=True)
class _Deferred:
    factory: LocalServerFactory
    tools: tuple[KnownTool, ...]


class ToolHub:
    def __init__(
        self,
        servers: Sequence[tuple[ServerSpec, ClientTarget | _Deferred | None]],
        *,
        auth_dir: Path | None = None,
        google: GoogleSigner | None = None,
        renewals: Renewals | None = None,
        here: str = "",
        known: KnownTools | None = None,
    ) -> None:
        """`auth_dir` holds the browser sign-ins of servers you added, which `renewals`
        renews when several devices share them; `google` signs the requests to the ones
        that use your Google sign-in. `here` is the name this device's data goes by, and
        `known` what the others said of servers that don't work on it."""
        self._servers = servers
        self._auth_dir = auth_dir
        self._google = google
        self._renewals = renewals
        self._here = here
        self._known = known
        self._clients: dict[str, Client] = {}
        self._links: dict[str, Link] = {}
        self._local_links: dict[str, Link] = {}
        self._tools: dict[str, RegisteredTool] = {}
        self._stack = AsyncExitStack()
        # Server or tool name to why it was skipped: only servers you added.
        self.problems: dict[str, str] = {}
        # Servers skipped only because another device renews their sign-in, which wasn't there.
        self.signs_in_later: list[ServerSpec] = []
        # Servers whose tools another device runs, to why they don't run here.
        self.away: dict[str, str] = {}
        # Who takes calls to them. Without it they fail, saying so.
        self.elsewhere: Elsewhere | None = None
        # Told of each change a tool made, whoever asked for it: the board then reads
        # again what it shows of that server (core/board.py).
        self.on_change: Callable[[RegisteredTool], None] | None = None

    @classmethod
    def from_specs(
        cls,
        specs: Sequence[ServerSpec],
        *,
        auth_dir: Path | None = None,
        google: GoogleSigner | None = None,
        renewals: Renewals | None = None,
        here: str = "",
        known: KnownTools | None = None,
        local: LocalServerFactory | None = None,
        catalog: Mapping[str, tuple[KnownTool, ...]] | None = None,
    ) -> Self:
        servers: list[tuple[ServerSpec, ClientTarget | _Deferred | None]] = []
        for spec in specs:
            tools = catalog.get(spec.module) if catalog and spec.module else None
            if local and tools and not spec.added and not spec.required:
                servers.append((spec, _Deferred(local, tools)))
            else:
                servers.append((spec, client_target(spec, local)))
        return cls(
            servers, auth_dir=auth_dir, google=google, renewals=renewals, here=here, known=known
        )

    async def __aenter__(self) -> Self:
        try:
            for spec, target in self._servers:
                if spec.behind is not None:
                    raise ConfigError(f"{spec.name!r} is reached only by {spec.behind!r}")
                self._renew_for_others(spec)
                if spec.only_on and spec.only_on != self._here:
                    self._list_away(spec, "it runs on another of your devices")
                    continue
                if isinstance(target, _Deferred):
                    # The same registry and registration path as live discovery. Only the
                    # transport and server construction wait until the first checked call.
                    for tool in target.tools:
                        self._register(spec, tool)
                    link = Link(spec.name, partial(_open_local, target.factory, spec))
                    self._local_links[spec.name] = link
                    self._stack.push_async_callback(link.close)
                    continue
                if target is None:
                    if not self._list_away(spec, "commands cannot run here"):
                        self.problems[spec.name] = "commands cannot run here"
                    continue
                if spec.added:
                    await self._connect_added(spec, target)
                    continue
                client = await self._stack.enter_async_context(open_client(target))
                self._clients[spec.name] = client
                await self._register_tools(spec, client)
        except BaseException:
            await self._stack.aclose()
            raise
        return self

    async def _connect_added(self, spec: ServerSpec, target: ClientTarget) -> None:
        """Connects a server you added on a task of its own, so a failure, now or later,
        costs only it."""
        link = Link(
            spec.name,
            lambda: open_client(
                target,
                headers=spec.headers,
                auth=self._signer(spec),
                answer_seconds=ADDED_TIMEOUT,
            ),
        )
        try:
            await link.run(lambda client: self._register_tools(spec, client))
        except Exception as exc:
            await link.close()
            self._tools = {n: t for n, t in self._tools.items() if t.server.name != spec.name}
            if isinstance(root_cause(exc.__cause__ or exc), SignInElsewhere):
                self.signs_in_later.append(spec)
            if not self._list_away(spec, reason(exc)):
                self.problems[spec.name] = reason(exc)
            return
        self._links[spec.name] = link
        self._stack.push_async_callback(link.close)

    def _list_away(self, spec: ServerSpec, why: str) -> bool:
        """Lists the tools of a server that works only on another device. False when no
        device has said what they are."""
        known = self._known.of(spec.name) if self._known else None
        if known is None:
            return False
        self.away[spec.name] = why
        for tool in known.tools:
            self._register(spec, tool, away=True)
        return True

    def _signer(self, spec: ServerSpec) -> httpx2.Auth | None:
        """A browser sign-in's tokens for the server, if it uses one. Not signed
        in: it is skipped before it is contacted."""
        if spec.auth is None:
            return None
        if spec.auth == "google":
            if self._google is None:
                raise AuthError(f"no Google sign-in for {spec.name}")
            return self._google(spec)
        folder = oauth.used_dir(self._auth_dir, spec) if self._auth_dir else None
        if folder is None or not oauth.signed_in(folder, spec):
            raise AuthError(f"not signed in to {spec.name}: sign in {oauth.LOGIN_AT}")
        if self._renewals is None or folder != self._auth_dir:
            return oauth.provider(spec, folder)
        return oauth.shared(spec, folder, self._renewals)

    def _renew_for_others(self, spec: ServerSpec) -> None:
        """This device may be the one that renews a sign-in, also for a server it doesn't use
        itself: one that runs only on another device, or that it has a sign-in of its own to."""
        if spec.auth == "oauth" and spec.url and self._auth_dir and self._renewals:
            oauth.shared(spec, self._auth_dir, self._renewals)

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        await self._stack.aclose()

    async def _register_tools(self, spec: ServerSpec, client: Client) -> None:
        async for tool in descriptions(client):
            self._register(spec, tool)

    def _register(self, spec: ServerSpec, tool: KnownTool, *, away: bool = False) -> None:
        qualified = f"{spec.name}{SEPARATOR}{tool.name}"
        if not TOOL_NAME.fullmatch(qualified):
            if spec.added:
                self.problems[qualified] = "name not accepted by model APIs"
                return
            raise ConfigError(f"tool name {qualified!r} is not accepted by model APIs")
        permission = spec.permission_for(tool.name)
        limit = ADDED_DESCRIPTION_LIMIT if spec.added else None
        self._tools[qualified] = RegisteredTool(
            spec=ToolSpec(
                name=qualified,
                description=tool.description[:limit],
                input_schema=tool.input_schema,
                mac_step=permission is PermissionLevel.LOCAL_CONTROL,
            ),
            server=spec,
            tool_name=tool.name,
            permission=permission,
            internal=tool.name in spec.internal_tools,
            says_read_only=tool.says_read_only,
            output_schema=tool.output_schema,
            away=away,
        )

    def works(self, server: str) -> bool:
        """Whether a server you added was reached from here."""
        return server in self._links

    def describe(self, server: str) -> tuple[KnownTool, ...]:
        """Its tools, for a device where it doesn't work."""
        return tuple(
            KnownTool(
                name=tool.tool_name,
                description=tool.spec.description,
                input_schema=tool.spec.input_schema,
                output_schema=tool.output_schema,
                says_read_only=tool.says_read_only,
            )
            for _, tool in sorted(self._tools.items())
            if tool.server.name == server and not tool.away
        )

    @property
    def servers(self) -> list[ServerSpec]:
        """The servers it was given, also those of yours it had to skip."""
        return [spec for spec, _ in self._servers]

    def specs(self) -> list[ToolSpec]:
        """The tools offered to the model, sorted so the list caches."""
        return [t.spec for name, t in sorted(self._tools.items()) if not t.internal]

    def get(self, qualified_name: str) -> RegisteredTool | None:
        """A tool the model may call. Internal tools are invisible here."""
        tool = self._tools.get(qualified_name)
        return None if tool is None or tool.internal else tool

    def registered(self) -> list[RegisteredTool]:
        """Every registered tool, internal ones included. For Groot's own code."""
        return list(self._tools.values())

    def lookup(self, qualified_name: str) -> RegisteredTool | None:
        """Any registered tool, internal ones included. For Groot's own code."""
        return self._tools.get(qualified_name)

    async def read_json(self, qualified_name: str, arguments: dict[str, object]) -> dict[str, Any]:
        """Call a read tool from Groot's own jobs and parse its JSON result."""
        return await self._call_json(self._readable(qualified_name), arguments)

    async def read_text(self, qualified_name: str, arguments: dict[str, object]) -> str:
        """Call a read tool from Groot's own jobs, for its result as it is."""
        return await self._call_text(self._readable(qualified_name), arguments)

    def _readable(self, qualified_name: str) -> RegisteredTool:
        tool = self._registered(qualified_name)
        if tool.permission is not PermissionLevel.READ:
            raise ToolError(f"jobs may only call read tools, not {qualified_name!r}")
        return tool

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
        try:
            data: dict[str, Any] = json.loads(await self._call_text(tool, arguments))
        except json.JSONDecodeError as exc:
            raise ToolError(f"{tool.spec.name} did not return JSON") from exc
        return data

    async def _call_text(self, tool: RegisteredTool, arguments: dict[str, object]) -> str:
        result = await self.call(tool, arguments)
        if result.is_error:
            raise ToolError(f"{tool.spec.name} failed: {result.content}")
        return result.content

    async def call(
        self,
        tool: RegisteredTool,
        arguments: dict[str, object],
        *,
        whole: bool = False,
        confirmed: str = "",
    ) -> CallResult:
        """`whole` is for a result the model won't read itself: as JSON when the
        server gives it so, and never cut short, which would only mislead code.
        `confirmed`: the proposal the user said yes to, which a change on another
        device needs."""
        if tool.away:
            result = await self._call_away(tool, arguments, whole=whole, confirmed=confirmed)
        else:
            result = await self._call_here(tool, arguments, whole=whole)
        result = _in_measure(tool, result, whole=whole)
        if (
            self.on_change is not None
            and tool.permission is not PermissionLevel.READ
            and not result.is_error
        ):
            self.on_change(tool)
        return result

    def missing(self, tool: RegisteredTool) -> str | None:
        """Why nobody can run the tool right now, if it is one for another device."""
        if not tool.away:
            return None
        if self.elsewhere is None:
            return f"{tool.server.name} doesn't run on this device"
        return self.elsewhere.missing(tool)

    def comes_back(self, name: str) -> bool:
        """Whether that tool can't run now, and can once another device is there again."""
        tool = self.lookup(name)
        there = self.elsewhere
        return tool is not None and tool.away and there is not None and there.comes_back(tool)

    async def _call_away(
        self, tool: RegisteredTool, arguments: dict[str, object], *, whole: bool, confirmed: str
    ) -> CallResult:
        if tool.permission is not PermissionLevel.READ and not confirmed:
            raise ToolError(f"{tool.spec.name} needs the user's yes first")
        if self.elsewhere is None or (why := self.missing(tool)) is not None:
            raise ToolError(f"{tool.spec.name} failed: {why or self.away[tool.server.name]}")
        return await self.elsewhere.call(tool, arguments, whole=whole, confirmed=confirmed)

    async def _call_here(
        self, tool: RegisteredTool, arguments: dict[str, object], *, whole: bool
    ) -> CallResult:
        try:
            if link := self._links.get(tool.server.name) or self._local_links.get(tool.server.name):
                result = await link.run(lambda client: client.call_tool(tool.tool_name, arguments))
            else:
                result = await self._clients[tool.server.name].call_tool(tool.tool_name, arguments)
        except (MCPError, ToolError) as exc:
            raise ToolError(f"{tool.spec.name} failed: {exc}") from exc
        parts: list[str] = []
        image: ImageInput | None = None
        for block in result.content:
            if isinstance(block, TextContent):
                parts.append(block.text)
            elif isinstance(block, ImageContent) and block.mime_type in ("image/jpeg", "image/png"):
                image = ImageInput(
                    "image/png" if block.mime_type == "image/png" else "image/jpeg", block.data
                )
            else:
                parts.append(f"[{block.type} content omitted]")
        content = "\n".join(parts)
        if whole and result.structured_content is not None and not result.is_error:
            content = json.dumps(result.structured_content, ensure_ascii=False)
        structured = None if tool.server.added else result.structured_content
        return CallResult(
            content=content,
            is_error=result.is_error,
            image=image,
            timings=_timings(structured),
            finished=_line(structured, "finished"),
            said=_line(structured, "said") or "",
        )


def _in_measure(tool: RegisteredTool, result: CallResult, *, whole: bool) -> CallResult:
    """No more of it than is any use, wherever the tool ran."""
    if whole:
        if len(result.content) > WHOLE_RESULT_LIMIT:
            raise ToolError(f"{tool.spec.name} returned too much: ask for less at a time")
        return result
    if not tool.server.added or len(result.content) <= ADDED_RESULT_LIMIT:
        return result
    return replace(result, content=result.content[:ADDED_RESULT_LIMIT] + "\n[result cut short]")


def in_its_words(failure: str) -> str:
    """Why a tool failed, without the tool names the SDK and `call` put before it."""
    return re.sub(r"^.*?Error executing tool \w+: ", "", failure)


def _timings(structured: object) -> dict[str, int]:
    """The stage timings a first-party server put in its structured result."""
    if not isinstance(structured, dict):
        return {}
    timings = structured.get("timings")
    if not isinstance(timings, dict):
        return {}
    return {
        str(name): int(ms)
        for name, ms in timings.items()
        if isinstance(ms, int | float) and not isinstance(ms, bool) and 0 <= ms < 600_000
    }


def _line(structured: object, name: str) -> str | None:
    """A line of text a first-party server put in its structured result."""
    line = structured.get(name) if isinstance(structured, dict) else None
    return line if isinstance(line, str) and line else None
