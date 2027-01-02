"""Confirming or rejecting a proposed write, or a web address the model put together.

A confirmed action runs exactly as stored: the model is not asked again, so
what you saw is what runs. One the user said yes to beforehand, by a rule or in the words
they asked with, goes the same way (`carry_out`): only the click is missing.

It can be answered on any of the user's devices. The one that proposed it decides: it
takes the first answer and runs it, so nothing that reaches other people can run twice.
While that one is away nobody can tell whether it did, so the old one can't be confirmed:
the same is offered anew, and the user is told to check.
"""

import asyncio
import contextlib
import logging
import time
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import TypeAlias

from groot.agent.approvals import CarriedOut
from groot.agent.code_run import HANDS_ON
from groot.agent.made import SAVE_TOOL, SAVE_TOOL_WITH_ACCESS
from groot.core.devices import Devices
from groot.domain.devices import Device, Message
from groot.domain.permissions import PermissionLevel
from groot.errors import DeviceError, GrootError, ToolError
from groot.storage.actions import ActionStatus, ActionStore, PendingAction
from groot.storage.approvals import ApprovalStore
from groot.storage.trace import NO_TRACE, Trace
from groot.tools.hub import RegisteredTool, ToolHub

log = logging.getLogger(__name__)

DECIDE = "decide"
# How long another device may take to run what the user said yes to. Once a page is open,
# the question it was for is answered too: that may take as long as any question.
DECIDE_SECONDS = 150.0
OPEN_SECONDS = 1800.0
# The only internal tools the agent loop proposes.
SAVES = (SAVE_TOOL, SAVE_TOOL_WITH_ACCESS)
# How long a change waits that was proposed while nobody was there to see it.
TTL_BY_ITSELF = timedelta(hours=24)


class ActionError(GrootError):
    """The action cannot be confirmed: unknown, already decided, or expired."""


@dataclass(frozen=True)
class ActionResult:
    action: PendingAction
    status: ActionStatus
    output: str


def may_be_proposed(tool: RegisteredTool) -> bool:
    """False for what the agent loop does at once or not at all."""
    if tool.internal:
        return tool.spec.name in SAVES
    if tool.permission is PermissionLevel.READ:
        return bool(tool.server.addresses)
    return tool.permission not in HANDS_ON


def waiting_line(count: int) -> str:
    """Said where the user can't be shown the cards themselves."""
    what = "1 thing waits" if count == 1 else f"{count} things wait"
    return f"{what} for your yes: see Actions."


# What follows a confirmed action that worked: given the action, what its tool said
# and the time, it says what the user is shown instead.
Follow: TypeAlias = Callable[[PendingAction, str, datetime], Awaitable[str]]


class ActionExecutor:
    def __init__(
        self,
        hub: ToolHub,
        store: ActionStore,
        *,
        ttl: timedelta,
        trace: Trace = NO_TRACE,
        then: Mapping[str, Follow] | None = None,
        devices: Devices | None = None,
        approvals: ApprovalStore | None = None,
    ) -> None:
        """`then`: by tool, what to do once it ran, such as a new tool's first run.
        `approvals` notes what ran without a click."""
        self._hub = hub
        self._store = store
        self._ttl = ttl
        self._trace = trace
        self._then = then or {}
        self._devices = devices
        self._approvals = approvals
        # Changes that run without a click, each until it ended.
        self._carrying: set[asyncio.Task[CarriedOut | None]] = set()
        if devices is not None:
            devices.answers[DECIDE] = self._answer

    def pending(self, now: datetime) -> list[PendingAction]:
        live = []
        for action in self._store.pending():
            if self._is_over(action, now):
                self._store.decide(action.id, ActionStatus.EXPIRED, now)
            else:
                live.append(action)
        return live

    async def confirm(self, action_id: str, now: datetime) -> ActionResult:
        action = self._pending_action(action_id, now)
        if not self._is_mine(action):
            return await self._confirm_there(action, now)
        if not self._store.was_proposed(action):
            # Every device writes in the list of proposals.
            raise ActionError(f"action {action.id} wasn't proposed on this device as it stands")
        # Only the agent loop proposes actions, so an internal tool here is one it
        # proposed itself (saving a made tool), never one the model named.
        tool = self._hub.lookup(action.tool)
        if tool is None:
            return self._close(action, ActionStatus.FAILED, now, "tool is no longer registered")
        if tool.permission is not action.permission:
            return self._close(
                action, ActionStatus.FAILED, now, "the tool's permission level changed"
            )
        if (missing := self._hub.missing(tool)) is not None:
            raise ActionError(f"{missing}. It waits here for your yes")
        if not self._store.decide(action.id, ActionStatus.EXECUTING, now):
            raise ActionError(f"action {action.id} was decided by another request")
        started, kept = time.monotonic(), None
        try:
            result = await self._hub.call(tool, action.arguments, confirmed=action.id)
        except ToolError as exc:
            status, output = ActionStatus.FAILED, str(exc)
        else:
            status = ActionStatus.FAILED if result.is_error else ActionStatus.EXECUTED
            output = result.content
            if tool.permission is PermissionLevel.READ:
                # A page, and the answer that came of it: not for the list of proposals.
                kept = ""
            follow = self._then.get(action.tool)
            if follow is not None and status is ActionStatus.EXECUTED:
                output = await follow(action, output, now)
        return self._close(
            action,
            status,
            now,
            output,
            kept=kept,
            expected=ActionStatus.EXECUTING,
            elapsed=(time.monotonic() - started) * 1000,
        )

    async def carry_out(self, action: PendingAction, why: str, now: datetime) -> CarriedOut | None:
        """Runs what the agent loop just proposed, which the user has already said yes to:
        `why` is `ASKED`, or the id of their rule. None when it can't run now, and waits.

        Once begun it goes on to its end, also when the user stops the question: how it
        went is then in Activity, and not left open."""
        task = asyncio.create_task(self._carry_out(action, why, now))
        self._carrying.add(task)
        task.add_done_callback(self._carrying.discard)
        return await asyncio.shield(task)

    async def _carry_out(self, action: PendingAction, why: str, now: datetime) -> CarriedOut | None:
        try:
            result = await self.confirm(action.id, now)
        except ActionError as exc:
            log.warning("action %s waits for the user (%s)", action.id, exc)
            return None
        if self._approvals is not None:
            self._approvals.note(action.id, why, now)
        return CarriedOut(result.output, failed=result.status is not ActionStatus.EXECUTED)

    async def close(self) -> None:
        """Lets what has begun come to its end, and what begins meanwhile."""
        while self._carrying:
            await asyncio.gather(*self._carrying, return_exceptions=True)

    async def reject(self, action_id: str, now: datetime) -> ActionResult:
        action = self._pending_action(action_id, now)
        if not self._is_mine(action) and self._maker(action) is not None:
            with contextlib.suppress(DeviceError):
                return await self._decide_there(action, yes=False)
        return self._close(action, ActionStatus.REJECTED, now, "rejected by you")

    # Proposed on another of the user's devices

    def _is_mine(self, action: PendingAction) -> bool:
        return action.device == self._store.device

    def _maker(self, action: PendingAction) -> Device | None:
        """The device that proposed it, while it is there."""
        live = self._devices.live() if self._devices else []
        return next((device for device in live if device.here == action.device), None)

    async def _confirm_there(self, action: PendingAction, now: datetime) -> ActionResult:
        if self._maker(action) is not None:
            try:
                return await self._decide_there(action, yes=True)
            except DeviceError:
                raise ActionError(
                    f"{self._name(action)} didn't answer. It may have run: look before you "
                    "ask again"
                ) from None
        tool = self._hub.lookup(action.tool)
        if (
            tool is None
            or tool.permission is not action.permission
            or not may_be_proposed(tool)
            or self._hub.missing(tool) is not None
        ):
            raise ActionError(f"only {self._name(action)} can do this, and it isn't there")
        # Nobody can confirm the old one any more, there either.
        self._close(action, ActionStatus.REJECTED, now, "offered again on another device")
        self._store.propose(
            request_id=action.request_id,
            tool=action.tool,
            arguments=action.arguments,
            permission=action.permission,
            tainted=action.tainted,
            now=now,
        )
        raise ActionError(
            f"{self._name(action)} isn't there to do it. If you said yes before, it may have "
            "run already. If not, confirm it once more: it waits here now"
        )

    async def _decide_there(self, action: PendingAction, *, yes: bool) -> ActionResult:
        maker = self._maker(action)
        if self._devices is None or maker is None:
            raise DeviceError("it isn't there")
        asked = {"ask": DECIDE, "id": action.id, "yes": yes}
        opens = action.permission is PermissionLevel.READ
        reply = await self._devices.ask(
            maker.id, asked, wait=OPEN_SECONDS if opens else DECIDE_SECONDS
        )
        if error := reply.get("error"):
            raise ActionError(str(error))
        try:
            status = ActionStatus(str(reply.get("status")))
        except ValueError:
            raise DeviceError("its answer couldn't be read") from None
        return ActionResult(action, status, str(reply.get("output", "")))

    async def _answer(self, device: str, message: Message) -> Message:
        """The user answered on another device. Decided here, as if they had here."""
        action = self._store.get(str(message.get("id", "")))
        if action is None or not self._is_mine(action):
            return {"error": "that isn't this device's to decide"}
        now = datetime.now(action.created_at.tzinfo)
        try:
            if message.get("yes") is True:
                result = await self.confirm(action.id, now)
            else:
                result = await self.reject(action.id, now)
        except ActionError as exc:
            return {"error": str(exc)}
        return {"status": result.status.value, "output": result.output}

    def _name(self, action: PendingAction) -> str:
        others = self._devices.others() if self._devices else []
        name = next((d.name for d in others if d.here == action.device), "the device it is from")
        return f"“{name}”"

    def _is_over(self, action: PendingAction, now: datetime) -> bool:
        lasts = max(self._ttl, TTL_BY_ITSELF) if action.by_itself else self._ttl
        return now - action.created_at > lasts

    def _pending_action(self, action_id: str, now: datetime) -> PendingAction:
        action = self._store.get(action_id)
        if action is None:
            raise ActionError(f"no action {action_id!r}")
        if action.status is not ActionStatus.PENDING:
            raise ActionError(f"action {action_id} is already {action.status.value}")
        if self._is_over(action, now):
            self._store.decide(action_id, ActionStatus.EXPIRED, now)
            raise ActionError(f"action {action_id} expired; ask again")
        return action

    def _close(
        self,
        action: PendingAction,
        status: ActionStatus,
        now: datetime,
        output: str,
        *,
        kept: str | None = None,
        expected: ActionStatus = ActionStatus.PENDING,
        elapsed: float | None = None,
    ) -> ActionResult:
        """`kept`: what is written down of the output, if not all of it."""
        written = output if kept is None else kept
        if not self._store.decide(action.id, status, now, written, expected=expected):
            raise ActionError(f"action {action.id} was decided by another request")
        # On the timeline of the question that proposed it.
        self._trace.step(
            action.request_id,
            "action",
            action.tool,
            status=status.value,
            duration_ms=elapsed,
            detail={"action": action.id, "arguments": action.arguments, "result": output},
        )
        return ActionResult(action=action, status=status, output=output)
