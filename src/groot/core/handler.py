"""handle(event): the single entry point every client and trigger goes through."""

import time
import uuid
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from groot.agent.loop import AgentLoop, AgentRun, Outcome
from groot.config import Settings
from groot.core.conversations import Conversations, fresh_start
from groot.core.events import (
    ClientAction,
    Event,
    EventResult,
    JobName,
    Proposal,
    TimerEvent,
    UserMessage,
)
from groot.core.jobs.base import Job, JobResult
from groot.errors import ConfigError, GrootError
from groot.llm.base import Usage
from groot.memory.profile import load_profile
from groot.storage.request_log import TIMER_CLIENT, RequestLog, RequestRecord


@dataclass
class _Trace:
    """What the request log needs to know about one event."""

    client: str
    event_type: str
    now: datetime
    screen: bool = False
    followup: bool = False
    id: str = field(default_factory=lambda: uuid.uuid4().hex)
    started: float = field(default_factory=time.monotonic)


class EventHandler:
    def __init__(
        self,
        settings: Settings,
        agent: AgentLoop,
        request_log: RequestLog,
        jobs: Mapping[JobName, Job],
    ) -> None:
        self._settings = settings
        self._agent = agent
        self._log = request_log
        self._jobs = jobs
        self._conversations = Conversations(timedelta(minutes=settings.conversation_minutes))

    async def handle(self, event: Event) -> EventResult:
        match event:
            case UserMessage():
                return await self._on_user_message(event)
            case TimerEvent():
                return await self._on_timer(event)

    def forget_conversation(self) -> None:
        """Make the next question start fresh."""
        self._conversations.forget()

    async def _on_user_message(self, event: UserMessage) -> EventResult:
        trace = _Trace(
            event.client,
            event.type,
            datetime.now(self._settings.tz),
            screen=event.screen is not None,
        )
        fresh, question = fresh_start(event.text)
        if fresh or event.new_conversation:
            self._conversations.forget()
        if not question.strip():
            return EventResult(request_id=trace.id, answer="Okay, new question.", outcome="ok")
        conversation = self._conversations.take(trace.now)
        trace.followup = conversation is not None
        if conversation is None:
            # Read for every new conversation, so edits to profile.md apply at once.
            conversation = self._agent.start(load_profile(self._settings.profile_path))
        run = AgentRun()
        try:
            run = await self._agent.run(
                question,
                conversation,
                now=trace.now,
                request_id=trace.id,
                screen=event.screen,
                can_fill=event.can_fill,
            )
        except GrootError:
            # The transcript may be half-written: the conversation is dropped.
            self._record(trace, run.usage, run.tools_called, "error")
            raise
        self._record(trace, run.usage, run.tools_called, run.outcome)
        if run.outcome is Outcome.OK:
            self._conversations.keep(conversation, datetime.now(self._settings.tz))
        return EventResult(
            request_id=trace.id,
            answer=run.answer,
            outcome=run.outcome,
            proposals=[Proposal.of(a) for a in run.proposals],
            client_actions=[ClientAction(kind="fill", text=text) for text in run.fills],
        )

    async def _on_timer(self, event: TimerEvent) -> EventResult:
        job = self._jobs.get(event.job)
        if job is None:
            raise ConfigError(f"no job registered for {event.job!r}")
        trace = _Trace(TIMER_CLIENT, f"timer:{event.job}", datetime.now(self._settings.tz))
        result = JobResult(summary="")
        try:
            result = await job.run(trace.now)
        except GrootError:
            self._record(trace, result.usage, result.tools_called, "error")
            raise
        if not result.quiet:
            self._record(trace, result.usage, result.tools_called, "ok")
        return EventResult(request_id=trace.id, answer=result.summary, outcome="ok")

    def _record(self, trace: _Trace, usage: Usage, tools_called: list[str], outcome: str) -> None:
        self._log.add(
            RequestRecord(
                id=trace.id,
                created_at=trace.now,
                client=trace.client,
                event_type=trace.event_type,
                provider=self._agent.provider.name,
                model=self._agent.provider.model,
                outcome=outcome,
                tools_called=tools_called,
                usage=usage,
                latency_ms=round((time.monotonic() - trace.started) * 1000),
                screen=trace.screen,
                followup=trace.followup,
            )
        )
