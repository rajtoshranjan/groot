"""Work for another of the user's devices, and from them.

Each device says what it can do that others may not: start Claude Code or Codex, and which
of the user's MCP servers work on it. What this one can't do goes to the first live device in
the user's order that can and takes work (`_able`). What is handed over is one tool call, one
run of a made tool or one agent run, never a conversation: whoever asked has put it through
the agent loop's checks, and shows the user the card.

The device that does it checks again. It takes only calls to servers the user added, at the
level its own registry gives them, so never the Mac's hands, the user's fields or Groot's
internal tools. A change runs only as the proposal the user confirmed holds it, and once:
whoever gets no answer to one never asks another device to do it as well.
"""

import asyncio
import json
import logging
import time
import uuid
from collections.abc import Awaitable, Callable, Coroutine, Mapping
from datetime import UTC, datetime
from typing import Any, TypeAlias

from pydantic import TypeAdapter, ValidationError

from groot.agent.code_run import Ran
from groot.agent.loop import AgentRun
from groot.agent.values import to_json
from groot.core.actions import Follow
from groot.core.devices import SERVER, Devices
from groot.core.events import AGENT_RUN
from groot.domain.devices import Device, Follower, Hello, Message, WaitingRun
from groot.domain.made import TOOLBOX
from groot.domain.permissions import PermissionLevel
from groot.errors import DeviceError, ToolError
from groot.llm.agent_cli import NAMES, Agent, find
from groot.llm.base import ImageInput
from groot.storage.actions import ActionStatus, ActionStore, PendingAction
from groot.tools.elsewhere import RanThere
from groot.tools.hub import (
    ADDED_TIMEOUT,
    SEPARATOR,
    WHOLE_RESULT_LIMIT,
    CallResult,
    RegisteredTool,
    ToolHub,
    in_its_words,
)
from groot.tools.known import KnownTool, KnownTools
from groot.tools.registry import ADDED_LEVELS

log = logging.getLogger(__name__)

TOOLS, CALL, RUN, MADE = "tools", "call", "run", "made"
WORKSPACE = "workspace"
MADE_TOOL = f"{TOOLBOX}{SEPARATOR}made_tool"
# A server has its own time to answer over there; then the way back.
CALL_SECONDS = ADDED_TIMEOUT + 10
TOOLS_SECONDS = 20.0
# For a run to begin there: what it is given may be 256 KB, after the notebook's changes.
RUN_SECONDS = 60.0
# A made tool may call several others and read a few pages.
MADE_SECONDS = 150.0
# Seconds before looking again whether an agent was installed.
LOOK_AGAIN = 60.0

# Runs a made tool by its id and says what came of it (`AgentLoop.run_made`).
RunMade: TypeAlias = Callable[..., Awaitable[tuple[Ran, AgentRun]]]

_TOOLS: TypeAdapter[tuple[KnownTool, ...]] = TypeAdapter(tuple[KnownTool, ...])


class Work(Follower):
    def __init__(
        self,
        devices: Devices,
        hub: ToolHub,
        actions: ActionStore,
        known: KnownTools,
        *,
        fetch: Callable[[str], Awaitable[None]],
        restart: Callable[[], None],
        has: Callable[[Agent], bool] = lambda agent: find(agent) is not None,
        run_made: RunMade | None = None,
    ) -> None:
        """`fetch` gets what another device has changed; `restart` has Groot start again,
        to list the tools it has just heard of; `has` says whether an agent is installed."""
        self._devices = devices
        self._hub = hub
        self._actions = actions
        self._known = known
        self._fetch = fetch
        self._restart = restart
        self._has = has
        self._run_made = run_made
        self._agents: tuple[Agent, ...] = ()
        self._looked_at: float | None = None
        # Whether a run of this device's may still wait for another.
        self._waits = hub.lookup(_own("waiting_runs")) is not None
        self._giving = asyncio.Lock()
        # Which device was asked about which server.
        self._learned: set[tuple[str, str]] = set()
        # What the user confirmed on another device, by its proposal.
        self._doing: dict[str, asyncio.Task[Message]] = {}
        self._beside: set[asyncio.Task[None]] = set()
        self._closed = False
        hub.elsewhere = self
        devices.can = self.can
        devices.followers.append(self)
        devices.answers |= {
            TOOLS: self._answer_tools,
            CALL: self._answer_call,
            RUN: self._answer_run,
            MADE: self._answer_made,
        }

    async def close(self) -> None:
        self._closed = True
        tasks = [*self._beside, *self._doing.values()]
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)

    def can(self) -> tuple[str, ...]:
        """What this device tells the others that it can do."""
        servers = (s.name for s in self._hub.servers if self._hub.works(s.name))
        return *self._agents_here(), *(f"{SERVER}{name}" for name in servers)

    # What others do for this one (tools/elsewhere.py)

    def missing(self, tool: RegisteredTool) -> str | None:
        need = f"{SERVER}{tool.server.name}"
        if self._able(need):
            return None
        return self._why_none(need, f"do anything with {tool.server.name}")

    def comes_back(self, tool: RegisteredTool) -> bool:
        need = f"{SERVER}{tool.server.name}"
        return not self._able(need) and bool(self._could(need))

    def is_there(self, device: str) -> bool:
        return any(other.here == device for other in self._devices.live())

    async def call(
        self, tool: RegisteredTool, arguments: dict[str, object], *, whole: bool, confirmed: str
    ) -> CallResult:
        asked = {
            "ask": CALL,
            "server": tool.server.name,
            "tool": tool.tool_name,
            "level": tool.permission.value,
            "arguments": arguments,
            "whole": whole,
            "action": confirmed,
        }
        why = self.missing(tool)
        for device in self._able(f"{SERVER}{tool.server.name}"):
            try:
                reply = await self._devices.ask(device.id, asked, wait=CALL_SECONDS)
            except DeviceError:
                if tool.permission is not PermissionLevel.READ:
                    raise ToolError(
                        f"“{device.name}” didn't answer. It may have done it: look before "
                        "you ask again"
                    ) from None
                why = f"“{device.name}” didn't answer"
                continue
            if isinstance(refused := reply.get("refused"), str):
                why = f"“{device.name}” {refused}"
                continue
            return _read_result(tool, reply)
        raise ToolError(f"{tool.spec.name} failed: {why}")

    async def run_made(
        self, device: str, tool_id: str, arguments: Mapping[str, object], *, tainted: bool
    ) -> RanThere:
        there = next((d for d in self._devices.others() if d.here == device), None)
        if there is None:
            raise ToolError("the folder it reads is on a device that is no longer the user's")
        if not self.is_there(device):
            raise ToolError(f"the folder it reads is on “{there.name}”, which isn't there now")
        asked = {
            "ask": MADE,
            "tool": tool_id,
            "arguments": dict(arguments),
            "tainted": tainted,
        }
        try:
            reply = await self._devices.ask(there.id, asked, wait=MADE_SECONDS)
        except DeviceError:
            raise ToolError(f"“{there.name}” didn't answer") from None
        if isinstance(refused := reply.get("refused"), str):
            raise ToolError(f"“{there.name}” {refused}")
        content = reply.get("content")
        if not isinstance(content, str):
            raise ToolError(f"what “{there.name}” answered couldn't be read")
        return RanThere(content, reply.get("is_error") is True, reply.get("value"))

    def _able(self, need: str) -> list[Device]:
        """The live devices that can do it and take work, the user's first choice first."""
        order = self._devices.in_order()
        found = [d for d in self._devices.live() if d.takes_work and need in d.can]
        return sorted(found, key=lambda device: order.index(device.here))

    def _why_none(self, need: str, what: str) -> str:
        could = self._could(need)
        if not could:
            return f"none of your other devices can {what}"
        names = " or ".join(f"“{name}”" for name in could)
        return f"only {names} can do that, and it isn't there"

    def _could(self, need: str) -> list[str]:
        """The devices that can do it when they are there, by name."""
        return [d.name for d in self._devices.others() if d.takes_work and need in d.can]

    # Agent runs that this device can't do

    def after_confirming(self) -> dict[str, Follow]:
        """What follows the user's yes to an agent run."""
        return {AGENT_RUN: self._begun}

    async def _begun(self, action: PendingAction, said: str, now: datetime) -> str:
        run = json.loads(said)
        if run["state"] != "waiting":
            return said
        self._waits = True
        if (name := (await self._give_out()).get(run["id"])) is not None:
            return f"It runs on “{name}”. You hear when it is ready."
        agent: Agent = action.arguments["agent"]
        could = self._could(agent)
        if not could:
            return (
                f"It waits: none of your devices has {NAMES[agent]}. It starts by itself if "
                "one does within a week."
            )
        names = " or ".join(f"“{name}”" for name in could)
        # Only this device hands it out: what the agent is told stays here until then.
        return (
            f"It waits for {names}, and starts by itself once Groot is open there and here at "
            "the same time. You hear when it is ready."
        )

    async def waiting(self) -> list[WaitingRun]:
        """The runs that wait for a device, whichever it was that they were proposed on."""
        return [
            WaitingRun(id=r["id"], title=r["title"], needs=NAMES[r["agent"]], asked=r["started"])
            for r in await self._waiting_runs()
        ]

    async def drop(self, run_id: str) -> None:
        """The user's own click: the run is cancelled, wherever it is."""
        await self._hub.call_internal_json(_own("drop_run"), {"run_id": run_id})

    async def at_work(self) -> bool:
        """Whether an agent runs on this device. What was cancelled elsewhere stops first."""
        if self._hub.lookup(_own("heed_cancelled")) is None:
            return False
        try:
            found = await self._hub.call_internal_json(_own("heed_cancelled"), {})
        except ToolError as exc:
            log.warning("agent runs could not be looked at (%s)", type(exc).__name__)
            return False
        return bool(found["active"])

    def notebook_changed(self) -> None:
        """Another device changed it: a run may have been cancelled there."""
        self._do(self._heed())

    async def _heed(self) -> None:
        await self.at_work()

    async def _waiting_runs(self) -> list[dict[str, Any]]:
        if self._hub.lookup(_own("waiting_runs")) is None:
            return []
        found = await self._hub.call_internal_json(_own("waiting_runs"), {})
        runs: list[dict[str, Any]] = found["runs"]
        return runs

    async def _give_out(self) -> dict[str, str]:
        """Gives each run that waits here to a device that can do it. Which took what, by
        name."""
        taken: dict[str, str] = {}
        async with self._giving:
            mine = [run for run in await self._waiting_runs() if run["given_to"] is not None]
            for run in mine:
                if (name := await self._find_a_place(run)) is not None:
                    taken[run["id"]] = name
            self._waits = len(taken) < len(mine)
        return taken

    async def _find_a_place(self, run: dict[str, Any]) -> str | None:
        if self._has(run["agent"]) and not run["given_to"]:
            return await self._start_here(run["id"])
        able = self._able(run["agent"])
        if run["given_to"]:
            # It may have begun there though no answer came: only that one is asked again.
            if all(device.id != run["given_to"] for device in self._devices.others()):
                await self._settle(run["id"], "lost")
                return None
            able = [d for d in self._devices.live() if d.id == run["given_to"]]
        for device in able:
            given = {"run_id": run["id"], "to": device.id}
            prompt = (await self._hub.call_internal_json(_own("give_run"), given))["prompt"]
            asked = {"ask": RUN, "id": run["id"], "prompt": prompt}
            try:
                reply = await self._devices.ask(device.id, asked, wait=RUN_SECONDS)
            except DeviceError:
                return None
            if reply.get("taken") is True:
                await self._settle(run["id"], "taken")
                return device.name
            log.info("device %s doesn't take a run: %s", device.id[:8], reply.get("refused"))
            await self._settle(run["id"], "refused")
        return None

    async def _start_here(self, run_id: str) -> str | None:
        waiting: dict[str, object] = {"run_id": run_id, "to": self._devices.here}
        prompt = (await self._hub.call_internal_json(_own("give_run"), waiting))["prompt"]
        took: dict[str, object] = {
            "run_id": run_id,
            "given_by": self._devices.here,
            "prompt": prompt,
        }
        try:
            await self._hub.call_internal_json(_own("take_run"), took)
        except ToolError:
            await self._settle(run_id, "refused")
            return None
        await self._settle(run_id, "taken")
        return self._devices.name

    async def _settle(self, run_id: str, how: str) -> None:
        await self._hub.call_internal_json(_own("settle_run"), {"run_id": run_id, "how": how})

    # What this one does for others

    async def _answer_tools(self, device: str, message: Message) -> Message:
        name = str(message.get("server", ""))
        if not self._hub.works(name):
            raise DeviceError("that server doesn't work here")
        return {"tools": _TOOLS.dump_python(self._hub.describe(name), mode="json")}

    async def _answer_call(self, device: str, message: Message) -> Message:
        name = f"{message.get('server')}{SEPARATOR}{message.get('tool')}"
        tool, arguments = self._hub.lookup(name), message.get("arguments")
        if not self._devices.takes_work:
            return {"refused": "takes no work from the others"}
        if tool is None or not tool.server.added or tool.internal or tool.away:
            return {"refused": "can't do that"}
        if tool.permission.value != message.get("level") or tool.permission not in ADDED_LEVELS:
            return {"refused": "has another permission level for that"}
        if not isinstance(arguments, dict):
            return {"refused": "couldn't read what was asked"}
        whole = message.get("whole") is True
        if tool.permission is PermissionLevel.READ:
            return await self._run(tool, arguments, whole=whole)
        action = str(message.get("action", ""))
        if action not in self._doing:
            if not await self._confirmed(device, action, tool, arguments):
                return {"refused": "doesn't see that you said yes to that"}
            if action not in self._doing:
                if not self._actions.claim(action, datetime.now(UTC)):
                    # It ran before this device started again: nobody knows how it went.
                    raise DeviceError("that was begun before")
                self._doing[action] = asyncio.create_task(self._run(tool, arguments, whole=whole))
        return await asyncio.shield(self._doing[action])

    async def _answer_run(self, device: str, message: Message) -> Message:
        """Begins an agent run that waits on the device that asks, as the notebook has it."""
        asking = next((d.here for d in self._devices.others() if d.id == device), "")
        if not self._devices.takes_work:
            return {"refused": "takes no work from the others"}
        await self._fetch(device)
        given: dict[str, object] = {
            "run_id": str(message.get("id", "")),
            "given_by": asking,
            "prompt": str(message.get("prompt", "")),
            "confirmed": self._actions.runs_confirmed(AGENT_RUN, asking),
        }
        try:
            await self._hub.call_internal_json(_own("take_run"), given)
        except ToolError as exc:
            return {"refused": in_its_words(str(exc))}
        return {"taken": True}

    async def _answer_made(self, device: str, message: Message) -> Message:
        """Runs a made tool that reads a folder of this device's, as on a timer: nobody is
        here to say yes, so it only reads."""
        tool_id, arguments = str(message.get("tool", "")), message.get("arguments")
        if not self._devices.takes_work:
            return {"refused": "takes no work from the others"}
        if self._run_made is None or not isinstance(arguments, dict):
            return {"refused": "can't run made tools"}
        try:
            kept = await self._hub.call_internal_json(MADE_TOOL, {"tool_id": tool_id})
            if kept["runs_on"] or not kept["plan"]["folders"]:
                return {"refused": "doesn't have the folder it reads"}
            ran, _ = await self._run_made(
                tool_id,
                arguments,
                now=datetime.now().astimezone(),
                request_id=uuid.uuid4().hex,
                tainted=message.get("tainted") is True,
                unattended=True,
            )
            value = to_json(ran.value, WHOLE_RESULT_LIMIT)
        except ToolError as exc:
            return {"refused": f"couldn't run it: {in_its_words(str(exc))}"}
        if len(value) > WHOLE_RESULT_LIMIT:
            return {"refused": "got too much back from it"}
        outcome = ran.outcome
        return {
            "content": outcome.content,
            "is_error": outcome.is_error,
            "value": json.loads(value),
        }

    async def _confirmed(
        self, device: str, action: str, tool: RegisteredTool, arguments: dict[str, Any]
    ) -> bool:
        """Whether the user said yes to exactly this on the device that asks."""
        asking = next((d.here for d in self._devices.others() if d.id == device), None)

        def said_yes() -> bool:
            found = self._actions.get(action)
            return (
                found is not None
                and found.status is ActionStatus.EXECUTING
                and (found.device, found.tool) == (asking, tool.spec.name)
                and found.permission is tool.permission
                and found.arguments == arguments
            )

        if not said_yes():
            # The yes was a moment ago: it may not be here yet.
            await self._fetch(device)
        return said_yes()

    async def _run(
        self, tool: RegisteredTool, arguments: dict[str, Any], *, whole: bool
    ) -> Message:
        # Its name and level only, as for a call of this device's own.
        log.info("tool %s (%s) for another device", tool.spec.name, tool.permission)
        try:
            result = await self._hub.call(tool, arguments, whole=whole)
        except ToolError as exc:
            return {"failed": str(exc)}
        image = result.image
        return {
            "content": result.content,
            "is_error": result.is_error,
            "image": [image.media_type, image.data_base64] if image else None,
        }

    # What each can do

    def heard(self, device: str, hello: Hello) -> None:
        if self._waits and not self._giving.locked():
            self._do(self._give_quietly())
        for server in self._hub.servers:
            asked = (server.name, device)
            if (
                f"{SERVER}{server.name}" in hello.me.can
                and not self._hub.works(server.name)
                and asked not in self._learned
                and self._believes(server.name, hello.me.here)
            ):
                self._learned.add(asked)
                self._do(self._learn(server.name, device, hello.me.here))

    def _believes(self, server: str, here: str) -> bool:
        """One device says what a server's tools are: two with other versions of it would
        have Groot start again each time."""
        known = self._known.of(server)
        others = {device.here for device in self._devices.others()}
        return known is None or known.device == here or known.device not in others

    async def _learn(self, server: str, device: str, here: str) -> None:
        try:
            asked = {"ask": TOOLS, "server": server}
            reply = await self._devices.ask(device, asked, wait=TOOLS_SECONDS)
            tools = _TOOLS.validate_python(reply.get("tools"))
        except (DeviceError, ValidationError) as exc:
            log.warning("the tools of %s are not known yet (%s)", server, type(exc).__name__)
            self._learned.discard((server, device))
            return
        # Another may have answered meanwhile.
        if self._believes(server, here) and self._known.learn(server, here, tools):
            log.info("%s runs on another device: %d tools", server, len(tools))
            self._restart()

    async def _give_quietly(self) -> None:
        try:
            await self._give_out()
        except ToolError as exc:
            log.warning("runs that wait could not be given out (%s)", type(exc).__name__)

    def _agents_here(self) -> tuple[Agent, ...]:
        now = time.monotonic()
        if self._looked_at is None or now - self._looked_at > LOOK_AGAIN:
            self._looked_at = now
            self._agents = tuple(agent for agent in NAMES if self._has(agent))
        return self._agents

    def _do(self, work: Coroutine[Any, Any, None]) -> None:
        if self._closed:
            work.close()
            return
        task = asyncio.create_task(work)
        self._beside.add(task)
        task.add_done_callback(self._beside.discard)


def _own(tool: str) -> str:
    return f"{WORKSPACE}{SEPARATOR}{tool}"


def _read_result(tool: RegisteredTool, reply: Message) -> CallResult:
    if isinstance(failed := reply.get("failed"), str):
        raise ToolError(failed)
    content, image = reply.get("content"), reply.get("image")
    if not isinstance(content, str):
        raise ToolError(f"{tool.spec.name} failed: the other device's answer couldn't be read")
    return CallResult(content, reply.get("is_error") is True, image=_read_image(image))


def _read_image(image: object) -> ImageInput | None:
    match image:
        case [("image/jpeg" | "image/png") as kind, str() as data]:
            return ImageInput(kind, data)
        case _:
            return None
