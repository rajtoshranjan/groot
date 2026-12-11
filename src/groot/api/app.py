"""The local HTTP service. Bound to loopback; every route but /health needs the token."""

import asyncio
import contextlib
from collections.abc import AsyncIterator, Callable
from contextlib import AbstractAsyncContextManager, asynccontextmanager
from datetime import datetime, timedelta
from typing import Annotated, Any

from fastapi import Depends, FastAPI, HTTPException, Query, Request, Response, status
from pydantic import BaseModel

from groot.api.auth import read_token, require_token
from groot.bootstrap import Services, open_services
from groot.config import Settings
from groot.core.actions import ActionError, ActionResult
from groot.core.events import EventResult, JobName, Proposal, TimerEvent, UserMessage
from groot.core.history import HistoryEntry
from groot.core.scheduler import Scheduler, schedules_from
from groot.errors import GrootError, ToolError

type ServicesFactory = Callable[[Settings], AbstractAsyncContextManager[Services]]


class ActionOutcome(BaseModel):
    id: str
    status: str
    output: str

    @classmethod
    def of(cls, result: ActionResult) -> "ActionOutcome":
        return cls(id=result.action.id, status=result.status.value, output=result.output)


class HistoryItem(BaseModel):
    at: datetime
    what: str
    detail: str
    confirmed: bool

    @classmethod
    def of(cls, entry: HistoryEntry) -> "HistoryItem":
        return cls(at=entry.at, what=entry.what, detail=entry.detail, confirmed=entry.confirmed)


def create_app(settings: Settings, services_factory: ServicesFactory = open_services) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        app.state.api_token = read_token(settings.api_token_path)
        async with services_factory(settings) as services:
            app.state.services = services
            timer: asyncio.Task[None] | None = None
            if settings.scheduler_enabled:
                scheduler = Scheduler(
                    services.handler.handle, schedules_from(settings), settings.tz
                )
                timer = asyncio.create_task(scheduler.run())
            try:
                yield
            finally:
                if timer is not None:
                    timer.cancel()
                    with contextlib.suppress(asyncio.CancelledError):
                        await timer

    app = FastAPI(title="groot", lifespan=lifespan, docs_url=None, redoc_url=None)
    protected = [Depends(require_token)]

    def services(request: Request) -> Services:
        found: Services = request.app.state.services
        return found

    Svc = Annotated[Services, Depends(services)]

    def now() -> datetime:
        return datetime.now(settings.tz)

    @app.get("/health")
    async def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.post("/events", dependencies=protected)
    async def post_event(event: UserMessage, svc: Svc) -> EventResult:
        try:
            return await svc.handler.handle(event)
        except GrootError as exc:
            raise HTTPException(status.HTTP_502_BAD_GATEWAY, str(exc)) from exc

    @app.post("/conversation/reset", dependencies=protected, status_code=status.HTTP_204_NO_CONTENT)
    async def reset_conversation(svc: Svc) -> Response:
        """Make the next question start fresh instead of following up."""
        svc.handler.forget_conversation()
        return Response(status_code=status.HTTP_204_NO_CONTENT)

    @app.get("/actions", dependencies=protected)
    async def list_actions(svc: Svc) -> list[Proposal]:
        return [Proposal.of(a) for a in svc.actions.pending(now())]

    @app.post("/actions/{action_id}/confirm", dependencies=protected)
    async def confirm_action(action_id: str, svc: Svc) -> ActionOutcome:
        try:
            return ActionOutcome.of(await svc.actions.confirm(action_id, now()))
        except ActionError as exc:
            raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc

    @app.post("/actions/{action_id}/reject", dependencies=protected)
    async def reject_action(action_id: str, svc: Svc) -> ActionOutcome:
        try:
            return ActionOutcome.of(svc.actions.reject(action_id, now()))
        except ActionError as exc:
            raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc

    @app.get("/history", dependencies=protected)
    async def history(
        svc: Svc, days: Annotated[int, Query(ge=1, le=settings.retention_days)] = 7
    ) -> list[HistoryItem]:
        """Writes Groot ran in the last `days` days, oldest first."""
        entries = await svc.history.since(now() - timedelta(days=days))
        return [HistoryItem.of(e) for e in entries]

    @app.get("/todos", dependencies=protected)
    async def list_todos(svc: Svc) -> list[dict[str, Any]]:
        return await svc.todos.open()

    @app.post(
        "/todos/{todo_id}/done", dependencies=protected, status_code=status.HTTP_204_NO_CONTENT
    )
    async def todo_done(todo_id: str, svc: Svc) -> Response:
        try:
            await svc.todos.done(todo_id)
        except ToolError as exc:
            raise HTTPException(status.HTTP_404_NOT_FOUND, str(exc)) from exc
        return Response(status_code=status.HTTP_204_NO_CONTENT)

    @app.post("/jobs/{job}/run", dependencies=protected)
    async def run_job(job: JobName, svc: Svc) -> EventResult:
        """Run a timer job now, for example to preview the morning briefing."""
        try:
            return await svc.handler.handle(TimerEvent(job=job))
        except GrootError as exc:
            raise HTTPException(status.HTTP_502_BAD_GATEWAY, str(exc)) from exc

    return app
