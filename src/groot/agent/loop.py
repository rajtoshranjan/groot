"""The agent loop. Provider-neutral and MCP-only: it knows tools solely through the hub."""

from dataclasses import dataclass, field
from datetime import datetime
from enum import StrEnum

from groot.agent.prompt import build_system_prompt, build_user_turn
from groot.domain.permissions import Decision, RunState, decide
from groot.errors import ToolError
from groot.llm.base import BaseLLMProvider, StopReason, ToolCall, ToolOutcome, Usage
from groot.storage.actions import ActionStore, PendingAction
from groot.tools.hub import ToolHub


class Outcome(StrEnum):
    OK = "ok"
    REFUSED = "refused"
    TRUNCATED = "truncated"
    MAX_ROUNDS = "max_rounds"


@dataclass
class AgentRun:
    answer: str = ""
    outcome: Outcome = Outcome.OK
    usage: Usage = field(default_factory=Usage)
    tools_called: list[str] = field(default_factory=list)
    proposals: list[PendingAction] = field(default_factory=list)


_FALLBACK_ANSWERS = {
    Outcome.REFUSED: "I can't help with that one.",
    Outcome.TRUNCATED: "My answer ran too long and was cut off. Try a narrower question.",
    Outcome.MAX_ROUNDS: "I couldn't finish looking that up. Try a narrower question.",
}


class AgentLoop:
    def __init__(
        self,
        provider: BaseLLMProvider,
        hub: ToolHub,
        actions: ActionStore,
        *,
        max_rounds: int,
    ) -> None:
        self._provider = provider
        self._hub = hub
        self._actions = actions
        self._max_rounds = max_rounds

    @property
    def provider(self) -> BaseLLMProvider:
        return self._provider

    async def run(self, question: str, *, now: datetime, profile: str, request_id: str) -> AgentRun:
        session = self._provider.open_session(
            system=build_system_prompt(profile), tools=self._hub.specs()
        )
        session.add_user_text(build_user_turn(question, now))
        run = AgentRun()
        state = RunState()

        for _ in range(self._max_rounds):
            turn = await session.complete()
            run.usage += turn.usage

            if turn.stop is StopReason.TOOL_USE and turn.tool_calls:
                outcomes = [
                    await self._execute(call, state, run, now=now, request_id=request_id)
                    for call in turn.tool_calls
                ]
                session.add_tool_outcomes(outcomes)
                continue

            if turn.stop is StopReason.REFUSAL:
                return self._finish(run, Outcome.REFUSED, turn.text)
            if turn.stop is StopReason.MAX_TOKENS:
                return self._finish(run, Outcome.TRUNCATED, turn.text)
            return self._finish(run, Outcome.OK, turn.text)

        return self._finish(run, Outcome.MAX_ROUNDS, "")

    async def _execute(
        self, call: ToolCall, state: RunState, run: AgentRun, *, now: datetime, request_id: str
    ) -> ToolOutcome:
        run.tools_called.append(call.name)
        tool = self._hub.get(call.name)
        if tool is None:
            return ToolOutcome(call.id, f"Unknown tool {call.name!r}.", is_error=True)

        decision = decide(tool.permission, state, clean_run_only=tool.server.clean_run_only)
        if decision is Decision.DENY:
            return ToolOutcome(
                call.id,
                "Denied: this action cannot run in a conversation that has read "
                "content written by other people.",
                is_error=True,
            )
        if decision is Decision.CONFIRM:
            # Never run: store the exact call for the user to confirm or reject.
            action = self._actions.propose(
                request_id=request_id,
                tool=call.name,
                arguments=call.arguments,
                permission=tool.permission,
                tainted=state.read_untrusted,
                now=now,
            )
            run.proposals.append(action)
            return ToolOutcome(
                call.id,
                f"Proposed as action {action.id}. It has NOT run: the user must confirm "
                "it first. Tell them what you proposed.",
            )

        try:
            result = await self._hub.call(tool, call.arguments)
        except ToolError as exc:
            return ToolOutcome(call.id, str(exc), is_error=True)
        if tool.server.untrusted_content:
            state.read_untrusted = True
        return ToolOutcome(call.id, result.content, is_error=result.is_error)

    @staticmethod
    def _finish(run: AgentRun, outcome: Outcome, text: str) -> AgentRun:
        run.outcome = outcome
        run.answer = text or _FALLBACK_ANSWERS.get(outcome, "")
        return run
