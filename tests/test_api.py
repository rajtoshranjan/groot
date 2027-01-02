import asyncio
import base64
import json
import subprocess
import sys
import time
from collections.abc import AsyncIterator, Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager
from datetime import datetime, timedelta
from functools import partial
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from mcp.server.mcpserver import MCPServer
from pydantic import SecretStr

from groot.agent.loop import AgentLoop
from groot.api.app import create_app
from groot.api.auth import create_token
from groot.bootstrap import Services, bring_back, build_group
from groot.config import Effort, Settings
from groot.core.actions import ActionExecutor
from groot.core.approvals import Approvals
from groot.core.board import Board
from groot.core.events import JobName
from groot.core.finished import Finished
from groot.core.handler import EventHandler
from groot.core.history import History
from groot.core.jobs.base import Job, JobResult
from groot.core.jobs.scheduled import ScheduledTasksJob
from groot.core.memories import Memories
from groot.core.nearest import Nearest
from groot.core.presence import Presence
from groot.core.privacy import Privacy
from groot.core.reminders import ReminderList
from groot.core.schedules import Schedules
from groot.core.skills import SkillBook
from groot.core.tasks import TaskBoard
from groot.core.telling import Telling
from groot.core.todos import TodoList
from groot.core.toolbox import Toolbox
from groot.core.work import Work
from groot.core.workspaces import Workspaces
from groot.domain.made import plan_from
from groot.domain.permissions import PermissionLevel
from groot.errors import ChatError, LLMError, ToolError
from groot.integrations.discord.bot import DiscordBot
from groot.llm.base import LLMSession, ModelTurn, TextSink
from groot.notify.base import NullNotifier
from groot.servers.desk.server import build_server as build_desk_server
from groot.servers.memory.server import build_server as build_memory_server
from groot.servers.reminders.server import build_server as build_reminders_server
from groot.servers.reminders.store import ReminderStore
from groot.servers.schedules.server import build_server as build_schedules_server
from groot.servers.schedules.store import ScheduleStore
from groot.servers.skills.store import SkillStore
from groot.servers.todos.server import build_server as build_todos_server
from groot.servers.todos.store import TodoStore
from groot.servers.toolbox.store import ToolboxStore
from groot.servers.whiteboard.server import build_server as build_whiteboard_server
from groot.servers.whiteboard.store import BoardStore
from groot.servers.workspace.agents import Runs
from groot.servers.workspace.server import build_server as build_workspace_server
from groot.servers.workspace.store import Notebook
from groot.storage.actions import ActionStore
from groot.storage.approvals import ApprovalStore
from groot.storage.database import connect
from groot.storage.request_log import RequestLog
from groot.storage.trace import NO_TRACE
from groot.storage.writes import WriteLog
from groot.tools.hub import ToolHub
from groot.tools.known import KnownTools
from groot.tools.registry import ServerSpec
from tests.conftest import (
    IST,
    ScriptedProvider,
    ScriptedSession,
    shipped_spec,
    skills_server,
    text_turn,
    tool_turn,
    toolbox_server,
)


class FailingSession(ScriptedSession):
    async def complete(self, on_text: TextSink | None = None) -> ModelTurn:
        raise LLMError("Could not reach the Anthropic API.")


class FailingProvider(ScriptedProvider):
    def open_session(
        self, *, system: str, tools: object, effort: Effort | None = None
    ) -> LLMSession:
        return FailingSession(self)


NOTES: list[str] = []


def clock_server() -> MCPServer:
    server = MCPServer("clock")

    @server.tool()
    def ping() -> str:
        """Ping."""
        return "pong"

    @server.tool()
    def set_alarm(at: str) -> str:
        """Set an alarm."""
        NOTES.append(at)
        return f"alarm set for {at}"

    return server


class EchoJob:
    async def run(self, now: datetime) -> JobResult:
        return JobResult(summary="briefing sent", tools_called=["rules__schedule"])


def build_client(settings: Settings, provider: ScriptedProvider) -> TestClient:
    @asynccontextmanager
    async def services(s: Settings) -> AsyncIterator[Services]:
        env = s.data_dir / ".env"
        env.write_text(f"GROOT_TIMEZONE=Asia/Kolkata\nGROOT_DATA_DIR={s.data_dir}\n")
        conn = connect(s.db_path)
        log = RequestLog(conn)
        store = ActionStore(conn)
        spec = ServerSpec(
            name="clock",
            command="x",
            tool_permissions={"set_alarm": PermissionLevel.REVERSIBLE_WRITE},
        )
        todos = build_todos_server(TodoStore(None), tz=IST, retention=timedelta(days=30))
        notebook = Notebook(s.workspace_path, IST, s.workspace_files)
        servers = [
            (spec, clock_server()),
            (shipped_spec("todos"), todos),
            (
                shipped_spec("reminders"),
                build_reminders_server(ReminderStore(None), tz=IST, retention=timedelta(days=30)),
            ),
            (
                shipped_spec("schedules"),
                build_schedules_server(ScheduleStore(None), tz=IST, retention=timedelta(days=30)),
            ),
            (shipped_spec("desk"), build_desk_server()),
            (shipped_spec("memory"), build_memory_server(s.profile_path)),
            (shipped_spec("workspace"), build_workspace_server(notebook)),
            (shipped_spec("toolbox"), toolbox_server(s, ToolboxStore(s.toolbox_path))),
            (shipped_spec("skills"), skills_server(SkillStore(s.skills_path))),
            (
                shipped_spec("whiteboard"),
                build_whiteboard_server(
                    BoardStore(s.board_path), tz=IST, retention=timedelta(days=30)
                ),
            ),
        ]
        async with ToolHub(servers) as hub:
            writes = WriteLog(conn)
            workspaces = Workspaces(hub, s.workspace_files)
            agent = AgentLoop(provider, hub, store, writes=writes, max_rounds=4)
            finished = Finished()
            group = build_group(s, conn, env)
            board = Board(hub, agent.read_live, IST)
            hub.on_change, agent.follow = board.changed, board.follow
            jobs: dict[JobName, Job] = {"morning_briefing": EchoJob(), "reminders": EchoJob()}
            work = Work(
                group.devices,
                hub,
                store,
                KnownTools(s.known_tools_path),
                fetch=group.sync.fetch,
                restart=lambda: None,
            )
            handler = EventHandler(s, agent, log, jobs, finished=finished)
            later = ScheduledTasksJob(
                hub=hub, handle=handler.handle, notifier=NullNotifier(), quiet_hours=None
            )
            yield Services(
                handler=handler,
                request_log=log,
                actions=ActionExecutor(hub, store, ttl=timedelta(minutes=30)),
                approvals=Approvals(hub, store, ApprovalStore(None)),
                todos=TodoList(hub),
                reminders=ReminderList(hub),
                schedules=Schedules(hub, later),
                tasks=TaskBoard(hub),
                history=History(hub, writes, store),
                memories=Memories(hub),
                toolbox=Toolbox(hub, agent.made_changed),
                skills=SkillBook(hub, agent.skills_changed),
                privacy=Privacy(s, hub, workspaces, None, NO_TRACE, lambda: None),
                workspaces=workspaces,
                finished=finished,
                telling=Telling(
                    group.devices,
                    Presence(group.devices, clock=lambda: datetime.now(IST)),
                    finished,
                    here=NullNotifier(),
                    once=NullNotifier(),
                    where=s.notify_where,
                    chosen=(),
                ),
                nearest=Nearest(group.devices, listens=lambda: True),
                board=board,
                group=group,
                work=work,
                bring_back=partial(bring_back, hub, group),
            )

    create_token(settings.api_token_path)
    return TestClient(create_app(settings, services))


@pytest.fixture
def client(settings: Settings) -> Iterator[TestClient]:
    provider = ScriptedProvider(settings, [tool_turn(("clock__ping", {})), text_turn("pong!")])
    with build_client(settings, provider) as test_client:
        yield test_client


def auth(settings: Settings) -> dict[str, str]:
    return {"Authorization": f"Bearer {settings.api_token_path.read_text()}"}


def test_health_needs_no_token(client: TestClient) -> None:
    # Act
    response = client.get("/health")

    # Assert
    assert response.json() == {"status": "ok"}


@pytest.mark.parametrize("header", [None, "Bearer wrong", "Basic abc", "Bearer ünïcode"])
def test_events_require_the_token(client: TestClient, header: str | None) -> None:
    # Arrange
    # Sent as latin-1 bytes, the way a misbehaving client could.
    headers = {b"Authorization": header.encode("latin-1")} if header else {}

    # Act
    response = client.post("/events", json={"text": "hi"}, headers=headers)

    # Assert
    assert response.status_code == 401


def test_event_is_answered_and_logged(client: TestClient, settings: Settings) -> None:
    # Act
    response = client.post(
        "/events", json={"text": "ping?", "client": "helper"}, headers=auth(settings)
    )

    # Assert
    assert response.status_code == 200
    body = response.json()
    assert (body["answer"], body["outcome"], body["speak"]) == ("pong!", "ok", True)
    conn = connect(settings.db_path)
    row = conn.execute("SELECT * FROM request_log").fetchone()
    assert row["client"] == "helper"
    assert row["tools_called"] == '["clock__ping"]'
    assert row["input_tokens"] == 30
    columns = {c["name"] for c in conn.execute("PRAGMA table_info(request_log)")}
    assert "only_here" not in columns  # dropped by migration 5
    # Neither the question nor the answer is stored.
    assert "ping?" not in [str(v) for v in tuple(row)]
    assert "pong!" not in [str(v) for v in tuple(row)]


def test_rejects_invalid_event(client: TestClient, settings: Settings) -> None:
    # Act
    response = client.post("/events", json={"text": ""}, headers=auth(settings))

    # Assert
    assert response.status_code == 422


def test_model_failure_is_logged_and_returned_as_502(settings: Settings) -> None:
    # Arrange
    with build_client(settings, FailingProvider(settings, [])) as failing:
        # Act
        response = failing.post("/events", json={"text": "hi"}, headers=auth(settings))

    # Assert
    assert response.status_code == 502
    assert "Anthropic" in response.json()["detail"]
    row = connect(settings.db_path).execute("SELECT outcome FROM request_log").fetchone()
    assert row["outcome"] == "error"


def test_weekly_stats(client: TestClient, settings: Settings) -> None:
    # Arrange
    client.post("/events", json={"text": "ping?"}, headers=auth(settings))
    now = datetime.now(settings.tz)

    # Act
    (week,) = RequestLog(connect(settings.db_path)).weekly_stats(since=now, until=now)

    # Assert
    assert (week.requests, week.self_started) == (1, 1)


def propose_alarm(settings: Settings) -> tuple[TestClient, dict[str, Any]]:
    provider = ScriptedProvider(
        settings,
        [tool_turn(("clock__set_alarm", {"at": "07:00"})), text_turn("Confirm to set it.")],
    )
    test_client = build_client(settings, provider)
    test_client.__enter__()
    body = test_client.post("/events", json={"text": "alarm 7"}, headers=auth(settings)).json()
    return test_client, body


def test_write_is_proposed_then_runs_only_on_confirm(settings: Settings) -> None:
    # Arrange
    NOTES.clear()
    test_client, body = propose_alarm(settings)
    try:
        (proposal,) = body["proposals"]
        notes_before = list(NOTES)

        # Act
        listed = test_client.get("/actions", headers=auth(settings)).json()

        # Assert
        assert proposal["arguments"] == {"at": "07:00"}
        assert notes_before == []
        assert [p["id"] for p in listed] == [proposal["id"]]

        # Act
        done = test_client.post(f"/actions/{proposal['id']}/confirm", headers=auth(settings))

        # Assert
        assert done.json()["status"] == "executed"
        assert NOTES == ["07:00"]

        # Act
        again = test_client.post(f"/actions/{proposal['id']}/confirm", headers=auth(settings))
        remaining = test_client.get("/actions", headers=auth(settings)).json()

        # Assert
        assert again.status_code == 409
        assert remaining == []
    finally:
        test_client.__exit__(None, None, None)


def test_rejected_write_never_runs(settings: Settings) -> None:
    # Arrange
    NOTES.clear()
    test_client, body = propose_alarm(settings)
    try:
        action_id = body["proposals"][0]["id"]

        # Act
        rejected = test_client.post(f"/actions/{action_id}/reject", headers=auth(settings))
        confirm = test_client.post(f"/actions/{action_id}/confirm", headers=auth(settings))

        # Assert
        assert rejected.json()["status"] == "rejected"
        assert confirm.status_code == 409
        assert NOTES == []
    finally:
        test_client.__exit__(None, None, None)


def test_a_yes_to_all_like_it_makes_a_rule_that_can_be_removed(settings: Settings) -> None:
    # Arrange
    NOTES.clear()
    test_client, body = propose_alarm(settings)
    headers = auth(settings)
    try:
        (proposal,) = body["proposals"]

        # Act
        offer = test_client.get(f"/approvals/offer/{proposal['id']}", headers=headers)
        done = test_client.post(
            f"/actions/{proposal['id']}/confirm",
            headers=headers,
            json={"always": {"same": ["at"]}},
        )
        listing = test_client.get("/approvals", headers=headers).json()
        (rule,) = listing["rules"]
        removed = test_client.delete(f"/approvals/{rule['id']}", headers=headers)
        again = test_client.delete(f"/approvals/{rule['id']}", headers=headers)

        # Assert
        assert proposal["always"]
        assert [limit["name"] for limit in offer.json()["limits"]] == ["at"]
        assert done.json()["status"] == "executed"
        assert NOTES == ["07:00"]
        assert (rule["tool"], rule["same"]) == ("clock__set_alarm", {"at": "07:00"})
        assert "clock__set_alarm" in [tool["tool"] for tool in listing["tools"]]
        assert removed.status_code == 204
        assert again.status_code == 409
    finally:
        test_client.__exit__(None, None, None)


def test_a_rule_that_cant_be_made_runs_nothing(settings: Settings) -> None:
    # Arrange
    NOTES.clear()
    test_client, body = propose_alarm(settings)
    headers = auth(settings)
    try:
        (proposal,) = body["proposals"]

        # Act
        refused = test_client.post(
            f"/actions/{proposal['id']}/confirm",
            headers=headers,
            json={"always": {"same": ["colour"]}},
        )
        unknown = test_client.post("/approvals", headers=headers, json={"tool": "clock__ping"})
        anyone = test_client.get("/approvals")

        # Assert
        assert refused.status_code == 409
        assert NOTES == []
        assert unknown.status_code == 409
        assert anyone.status_code == 401
    finally:
        test_client.__exit__(None, None, None)


def test_actions_need_the_token(client: TestClient) -> None:
    # Act
    listed = client.get("/actions")
    confirmed = client.post("/actions/x/confirm")

    # Assert
    assert listed.status_code == 401
    assert confirmed.status_code == 401


def test_job_runs_on_demand_and_is_logged(client: TestClient, settings: Settings) -> None:
    # Act
    response = client.post("/jobs/morning_briefing/run", headers=auth(settings))

    # Assert
    assert response.json()["answer"] == "briefing sent"
    row = connect(settings.db_path).execute("SELECT * FROM request_log").fetchone()
    assert (row["client"], row["event_type"]) == ("timer", "timer:morning_briefing")


def test_unknown_job_is_rejected(client: TestClient, settings: Settings) -> None:
    # Act
    unknown = client.post("/jobs/nope/run", headers=auth(settings))

    # Assert
    assert unknown.status_code == 422


def test_todos_can_be_listed_and_ticked_off(settings: Settings) -> None:
    # Arrange
    provider = ScriptedProvider(
        settings,
        [tool_turn(("todos__add_todo", {"text": "send Ariel the deck"})), text_turn("Added.")],
    )
    with build_client(settings, provider) as client:
        client.post("/events", json={"text": "I'll send Ariel the deck"}, headers=auth(settings))

        # Act
        (todo,) = client.get("/todos", headers=auth(settings)).json()

        # Assert
        assert (todo["text"], todo["due"], todo["overdue"]) == ("send Ariel the deck", None, False)

        # Act
        done = client.post(f"/todos/{todo['id']}/done", headers=auth(settings))
        remaining = client.get("/todos", headers=auth(settings)).json()
        again = client.post(f"/todos/{todo['id']}/done", headers=auth(settings))
        unauthenticated = client.get("/todos")

        # Assert
        assert done.status_code == 204
        assert remaining == []
        assert again.status_code == 404
        assert unauthenticated.status_code == 401


@pytest.mark.parametrize("scheduler", [True, False])
def test_a_phones_alarm_rings_when_it_is_the_only_device(
    settings: Settings, scheduler: bool
) -> None:
    # Arrange
    timed = settings.model_copy(update={"scheduler_enabled": scheduler, "briefing_time": ""})

    # Act
    with build_client(timed, ScriptedProvider(timed, [])) as client:
        response = client.post("/reminders/ring", headers=auth(timed))

    # Assert
    assert response.json()["answer"] == "briefing sent"


def test_reminders_can_be_listed_and_cancelled(settings: Settings) -> None:
    # Arrange
    at = (datetime.now(IST) + timedelta(days=1)).replace(tzinfo=None).isoformat(timespec="minutes")
    asked: dict[str, object] = {"text": "Stretch", "at": at, "repeat": "daily"}
    provider = ScriptedProvider(
        settings, [tool_turn(("reminders__create_reminder", asked)), text_turn("Set.")]
    )
    with build_client(settings, provider) as client:
        client.post("/events", json={"text": "Remind me to stretch"}, headers=auth(settings))

        # Act
        (reminder,) = client.get("/reminders", headers=auth(settings)).json()
        cancelled = client.delete(f"/reminders/{reminder['id']}", headers=auth(settings))
        remaining = client.get("/reminders", headers=auth(settings)).json()
        again = client.delete(f"/reminders/{reminder['id']}", headers=auth(settings))
        anyone = client.get("/reminders")

    # Assert
    assert (reminder["text"], reminder["repeats"][:9]) == ("Stretch", "every day")
    assert cancelled.status_code == 204
    assert remaining == []
    assert again.status_code == 404
    assert anyone.status_code == 401


def test_what_is_scheduled_can_be_listed_done_paused_and_cancelled(settings: Settings) -> None:
    # Arrange
    at = (datetime.now(IST) + timedelta(days=1)).replace(tzinfo=None).isoformat(timespec="minutes")
    asked: dict[str, object] = {"title": "Mail", "task": "Look", "at": at, "repeat": "daily"}
    provider = ScriptedProvider(
        settings,
        [
            tool_turn(("schedules__schedule_task", asked)),
            text_turn("Every day from tomorrow."),
            text_turn("Nothing came."),
        ],
    )
    with build_client(settings, provider) as client:
        headers = auth(settings)
        client.post("/events", json={"text": "Look at my mail every day"}, headers=headers)

        def listed() -> Any:
            return client.get("/schedules", headers=headers).json()

        # Act
        (task,) = listed()["scheduled"]
        where = f"/schedules/{task['id']}"
        ran = client.post(f"{where}/run", headers=headers)
        while (after := listed()["scheduled"][0])["running"]:
            pass
        client.post(f"{where}/pause", headers=headers)
        paused = listed()["scheduled"][0]["paused"]
        client.post(f"{where}/resume", headers=headers)
        resumed = listed()["scheduled"][0]["paused"]
        cancelled = client.delete(where, headers=headers)
        again = client.delete(where, headers=headers)
        anyone = client.get("/schedules")

    # Assert
    assert (task["title"], task["repeats"][:9], task["last"]) == ("Mail", "every day", "")
    assert (ran.status_code, after["last"], after["due_at"]) == (204, "ok", task["due_at"])
    assert (paused, resumed) == (True, False)
    assert (cancelled.status_code, again.status_code) == (204, 409)
    assert anyone.status_code == 401


def test_facts_can_be_added_listed_and_forgotten(client: TestClient, settings: Settings) -> None:
    # Act
    added = client.post("/memory", json={"fact": "Ariel is my manager"}, headers=auth(settings))
    (fact,) = client.get("/memory", headers=auth(settings)).json()
    forgotten = client.delete(f"/memory/{fact['id']}", headers=auth(settings))
    remaining = client.get("/memory", headers=auth(settings)).json()
    again = client.delete(f"/memory/{fact['id']}", headers=auth(settings))

    # Assert
    assert added.json() == {"noted": "Ariel is my manager", "id": fact["id"]}
    assert fact["fact"] == "Ariel is my manager"
    assert forgotten.status_code == 204
    assert remaining == []
    assert again.status_code == 404


def test_privacy_lists_what_is_kept_and_deletes_only_what_it_may(
    client: TestClient, settings: Settings
) -> None:
    # Act
    listed = client.get("/privacy", headers=auth(settings))
    deleted = client.delete("/privacy/journal", headers=auth(settings))
    refused = client.delete("/privacy/memory", headers=auth(settings))
    anyone = client.get("/privacy")

    # Assert
    assert [kept["id"] for kept in listed.json()] == [
        "memory",
        "todos",
        "reminders",
        "schedules",
        "made_tools",
        "skills",
        "workspace",
        "board",
        "journal",
        "trace",
        "tasks",
        "mail",
        "approvals",
    ]
    assert deleted.status_code == 204
    assert refused.status_code == 422
    assert anyone.status_code == 401


def test_a_file_is_added_to_a_workspace_listed_and_deleted(
    client: TestClient, settings: Settings
) -> None:
    # Arrange
    headers = auth(settings)
    space = client.post("/workspaces", json={"title": "Jobs"}, headers=headers).json()["id"]
    path = f"/workspaces/{space}/files"

    # Act
    added = client.post(path, params={"name": "cv.txt"}, content=b"Python", headers=headers)
    unnamed = client.post(path, params={"name": "../cv.txt"}, content=b"x", headers=headers)
    (listed,) = client.get("/workspaces", headers=headers).json()
    deleted = client.delete(f"/workspaces/{added.json()['id']}", headers=headers)
    (after,) = client.get("/workspaces", headers=headers).json()
    again = client.delete(f"/workspaces/{added.json()['id']}", headers=headers)
    anyone = client.post(path, params={"name": "cv.txt"}, content=b"x")

    # Assert
    (document,) = listed["documents"]
    assert (document["title"], document["readable"], document["size"]) == ("cv.txt", True, 6)
    assert unnamed.status_code == 422
    assert deleted.status_code == 204
    assert after["documents"] == []
    assert again.status_code == 409
    assert anyone.status_code == 401


def test_forgetting_by_id_never_removes_a_similar_fact(
    client: TestClient, settings: Settings
) -> None:
    # Arrange
    client.post("/memory", json={"fact": "Ariel is my manager"}, headers=auth(settings))

    # Act
    unknown = client.delete("/memory/0000000000", headers=auth(settings))
    kept = client.get("/memory", headers=auth(settings)).json()

    # Assert
    assert unknown.status_code == 404
    assert [f["fact"] for f in kept] == ["Ariel is my manager"]


def test_memory_refuses_an_empty_fact_and_needs_the_token(
    client: TestClient, settings: Settings
) -> None:
    # Act
    empty = client.post("/memory", json={"fact": "   "}, headers=auth(settings))
    unauthenticated = client.get("/memory")

    # Assert
    assert empty.status_code == 422
    assert unauthenticated.status_code == 401


def test_a_fill_comes_back_and_the_log_keeps_only_a_screen_flag(settings: Settings) -> None:
    # Arrange
    provider = ScriptedProvider(
        settings, [tool_turn(("desk__fill_field", {"text": "Thu 10-12"})), text_turn("Filled.")]
    )
    screen = {"app": "Mail", "title": "Re: slots", "text": "When are you free Thursday?"}
    with build_client(settings, provider) as client:
        # Act
        body = client.post(
            "/events",
            json={"text": "fill my Thursday slots", "screen": screen, "can_fill": True},
            headers=auth(settings),
        ).json()

    # Assert
    assert body["client_actions"] == [{"kind": "fill", "text": "Thu 10-12"}]
    row = connect(settings.db_path).execute("SELECT * FROM request_log").fetchone()
    assert row["screen"] == 1
    stored = [str(v) for v in tuple(row)]
    assert not any("Thursday" in v or "Thu 10-12" in v for v in stored)


def test_a_file_travels_with_the_question_and_the_log_keeps_nothing_of_it(
    settings: Settings,
) -> None:
    # Arrange
    provider = ScriptedProvider(settings, [text_turn("Up 4%.")])
    file = {"name": "results.txt", "data": base64.b64encode(b"Up 4%").decode()}
    with build_client(settings, provider) as client:
        # Act
        reply = client.post(
            "/events", json={"text": "", "attachments": [file]}, headers=auth(settings)
        )

    # Assert
    assert reply.json()["answer"] == "Up 4%."
    assert "Up 4%" in provider.user_texts[0]
    row = connect(settings.db_path).execute("SELECT * FROM request_log").fetchone()
    assert not any("results" in str(v) or "4%" in str(v) for v in tuple(row))


def test_a_file_that_is_no_file_is_refused(settings: Settings) -> None:
    # Arrange
    file = {"name": "results.txt", "data": "not base64"}
    with build_client(settings, ScriptedProvider(settings, [])) as client:
        # Act
        reply = client.post(
            "/events", json={"text": "q", "attachments": [file]}, headers=auth(settings)
        )

    # Assert
    assert reply.status_code == 422


def test_a_streamed_event_sends_each_sentence_then_the_result(settings: Settings) -> None:
    # Arrange
    provider = ScriptedProvider(settings, [text_turn("Pong. All well!")])
    provider.streams = True

    # Act
    with build_client(settings, provider) as test_client:
        response = test_client.post(
            "/events/stream", json={"text": "ping?"}, headers=auth(settings)
        )

    # Assert
    lines = [json.loads(line) for line in response.text.splitlines()]
    assert response.headers["content-type"].startswith("application/x-ndjson")
    assert lines[:2] == [{"say": "Pong."}, {"say": "All well!"}]
    assert lines[2]["result"]["answer"] == "Pong. All well!"
    assert lines[2]["result"]["streamed"] is True


def test_a_streamed_event_needs_the_token(client: TestClient) -> None:
    # Act
    response = client.post("/events/stream", json={"text": "hi"})

    # Assert
    assert response.status_code == 401


DEVICE = "a" * 32


def test_work_that_finished_is_handed_over_until_it_was_told(settings: Settings) -> None:
    # Arrange
    turns = [tool_turn(("clock__ping", {})), text_turn("pong!")]
    asking = {"text": "Ping it in the background", "client": "voice", "device": DEVICE}

    # Act
    with build_client(settings, ScriptedProvider(settings, turns)) as test_client:
        headers = auth(settings)
        nothing = test_client.get(f"/finished?device={DEVICE}", headers=headers)
        asked = test_client.post("/events", json=asking, headers=headers)
        told = test_client.get(f"/finished?device={DEVICE}&wait=5", headers=headers).json()
        after = test_client.get(f"/finished?device={DEVICE}&after={told['id']}", headers=headers)

    # Assert
    assert nothing.json() is None
    assert asked.json()["outcome"] == "background"
    assert (told["question"], told["client"]) == ("Ping it in the background", "voice")
    assert told["result"]["answer"] == "pong!"
    assert after.json() is None


@pytest.mark.parametrize(
    ("path", "with_token", "code"),
    [
        (f"/finished?device={DEVICE}", False, 401),
        ("/finished?device=../etc", True, 422),
    ],
)
def test_finished_work_needs_the_token_and_a_device(
    client: TestClient, settings: Settings, path: str, with_token: bool, code: int
) -> None:
    # Act
    response = client.get(path, headers=auth(settings) if with_token else {})

    # Assert
    assert response.status_code == code


def test_only_work_that_goes_on_can_be_stopped(client: TestClient, settings: Settings) -> None:
    # Act
    unknown = client.post("/tasks/t000000/stop", headers=auth(settings))
    unauthenticated = client.post("/tasks/t000000/stop")

    # Assert
    assert unknown.status_code == 404
    assert unauthenticated.status_code == 401


def _made(settings: Settings, name: str) -> None:
    """A made tool kept from before, as the service finds it when it starts."""
    plan = plan_from(
        {
            "name": name,
            "purpose": "Reads a page.",
            "script": "async def main():\n    return 1",
            "sites": ["api.example.com"],
        }
    )
    ToolboxStore(settings.toolbox_path).add(plan, datetime.now(IST))


def test_made_tools_are_listed_and_changed(settings: Settings) -> None:
    # Arrange
    _made(settings, "reader")

    # Act
    with build_client(settings, ScriptedProvider(settings, [])) as client:
        headers = auth(settings)
        (tool,) = client.get("/tools", headers=headers).json()["tools"]
        path = f"/tools/{tool['id']}"
        off = client.post(f"{path}/off", headers=headers)
        on = client.post(f"{path}/on", headers=headers)
        access = {"access": "api.example.com"}
        removed = client.request("DELETE", f"{path}/access", json=access, headers=headers)
        (after,) = client.get("/tools", headers=headers).json()["tools"]
        deleted = client.delete(path, headers=headers)
        gone = client.get("/tools", headers=headers).json()
        restored = client.post(f"{path}/restore", headers=headers)

    # Assert
    assert [r.status_code for r in (off, on, removed, deleted, restored)] == [204] * 5
    assert (tool["name"], tool["on"], tool["sites"]) == ("reader", True, ["api.example.com"])
    assert (after["on"], after["sites"]) == (False, [])
    assert (gone["tools"], gone["deleted"][0]["name"]) == ([], "reader")


def test_made_tools_say_what_is_wrong_and_need_the_token(
    client: TestClient, settings: Settings
) -> None:
    # Act
    unknown = client.post("/tools/nope/on", headers=auth(settings))
    missing = client.delete("/tools/nope", headers=auth(settings))
    timer = client.delete("/timers/nope", headers=auth(settings))
    odd = client.post("/tools/nope/explode", headers=auth(settings))
    unauthenticated = client.get("/tools")

    # Assert
    answers = (unknown, missing, timer, odd, unauthenticated)
    assert [r.status_code for r in answers] == [409, 404, 404, 422, 401]


def test_skills_are_written_listed_and_changed(settings: Settings) -> None:
    # Arrange
    weekly = {"title": "Weekly report", "when": "On Fridays", "how": "1. Ask\n2. Send"}
    with build_client(settings, ScriptedProvider(settings, [])) as client:
        headers = auth(settings)

        # Act
        saved = client.post("/skills", json=weekly, headers=headers).json()
        client.post("/skills", json=weekly | {"how": "1. Send", "id": saved["id"]}, headers=headers)
        (changed,) = client.get("/skills", headers=headers).json()["skills"]
        path = f"/skills/{saved['id']}"
        statuses = [
            client.post(f"{path}/back", headers=headers).status_code,
            client.post(f"{path}/off", headers=headers).status_code,
            client.post(f"{path}/on", headers=headers).status_code,
            client.delete(path, headers=headers).status_code,
        ]
        gone = client.get("/skills", headers=headers).json()
        back = client.post(f"{path}/restore", headers=headers).status_code
        (again,) = client.get("/skills", headers=headers).json()["skills"]

    # Assert
    assert (changed["how"], changed["can_go_back"]) == ("1. Send", True)
    assert [*statuses, back] == [204] * 5
    assert (gone["skills"], gone["deleted"][0]["title"]) == ([], "Weekly report")
    assert (again["how"], again["on"]) == ("1. Ask\n2. Send", True)


def test_a_skill_file_is_taken_in_and_a_bad_one_is_refused(settings: Settings) -> None:
    # Arrange
    file = "---\nname: weekly-report\ndescription: On Fridays\n---\n\n1. Send it"
    with build_client(settings, ScriptedProvider(settings, [])) as client:
        headers = auth(settings)

        # Act
        taken = client.post("/skills", json={"file": file}, headers=headers)
        nameless = client.post("/skills", json={"file": "just words"}, headers=headers)
        empty = client.post("/skills", json={"title": "x"}, headers=headers)
        unknown = client.post("/skills/nope/keep", headers=headers)
        missing = client.delete("/skills/nope", headers=headers)
        anyone = client.get("/skills")
        (skill,) = client.get("/skills", headers=headers).json()["skills"]

    # Assert
    answers = (taken, nameless, empty, unknown, missing, anyone)
    assert [r.status_code for r in answers] == [200, 409, 409, 409, 404, 401]
    assert "start it with a heading" in nameless.json()["detail"]
    assert (skill["title"], skill["when"]) == ("Weekly report", "On Fridays")


@pytest.mark.parametrize(
    ("decision", "told"),
    [("confirm", "said yes to action {id}: it ran"), ("reject", "said no to action {id}")],
)
def test_the_conversation_hears_what_was_decided(
    settings: Settings, decision: str, told: str
) -> None:
    # Arrange
    NOTES.clear()
    provider = ScriptedProvider(
        settings,
        [
            tool_turn(("clock__set_alarm", {"at": "07:00"})),
            text_turn("Confirm to set it."),
            text_turn("Yes."),
        ],
    )
    with build_client(settings, provider) as client:
        body = client.post("/events", json={"text": "alarm 7"}, headers=auth(settings)).json()
        action_id = body["proposals"][0]["id"]

        # Act
        client.post(f"/actions/{action_id}/{decision}", headers=auth(settings))
        client.post("/events", json={"text": "is it set?"}, headers=auth(settings))

    # Assert
    assert told.format(id=action_id) in provider.user_texts[-1]


TODOS_CARD: tuple[str, dict[str, object]] = (
    "whiteboard__show",
    {"title": "To-dos", "live": "todos__list_todos"},
)


def test_a_drawing_is_shown_kept_taken_off_and_put_back(settings: Settings) -> None:
    # Arrange
    provider = ScriptedProvider(settings, [tool_turn(TODOS_CARD), text_turn("There.")])

    with build_client(settings, provider) as client:
        headers = auth(settings)
        client.post("/events", json={"text": "show my to-dos"}, headers=headers)

        # Act
        board = client.get("/board", headers=headers).json()
        (card,) = board["cards"]
        path = f"/board/cards/{card['id']}"
        statuses = [
            client.post(f"{path}/keep", headers=headers).status_code,
            client.delete("/board", headers=headers).status_code,
            client.post("/board/refresh", headers=headers).status_code,
            client.delete(path, headers=headers).status_code,
        ]
        empty = client.get("/board", headers=headers).json()
        back = client.post(f"{path}/restore", headers=headers)
        (again,) = client.get("/board", headers=headers).json()["cards"]
        nothing_new = client.get(
            "/board", params={"after": "x", "wait": 0}, headers=headers
        ).json()["revision"]
        unchanged = client.get("/board", params={"after": nothing_new}, headers=headers)
        unknown = client.post("/board/cards/zz/keep", headers=headers)
        anyone = client.get("/board")

    # Assert
    assert (card["title"], card["source"], card["kept"]) == ("To-dos", "todos: list todos", False)
    assert card["blocks"] == [{"kind": "text", "text": "Nothing here right now.", "quote": False}]
    assert statuses == [204] * 4
    assert empty["cards"] == []
    assert (back.status_code, again["id"], again["kept"]) == (204, card["id"], True)
    assert unchanged.json() is None
    assert unknown.status_code == 404
    assert anyone.status_code == 401


def test_a_live_card_follows_a_click_elsewhere(settings: Settings) -> None:
    # Arrange
    turns = [
        tool_turn(("todos__add_todo", {"text": "Call Ariel"}), TODOS_CARD),
        text_turn("There."),
    ]

    with build_client(settings, ScriptedProvider(settings, turns)) as client:
        headers = auth(settings)
        client.post("/events", json={"text": "show my to-dos"}, headers=headers)
        board = client.get("/board", headers=headers).json()
        (todo,) = client.get("/todos", headers=headers).json()

        # Act
        client.post(f"/todos/{todo['id']}/done", headers=headers)
        after = client.get(
            "/board", params={"after": board["revision"], "wait": 5}, headers=headers
        ).json()

    # Assert
    assert board["cards"][0]["blocks"][0]["rows"][0][0] == "Call Ariel"
    assert after["cards"][0]["blocks"][0]["text"] == "Nothing here right now."


def test_a_document_is_read_with_its_sections_and_items(
    client: TestClient, settings: Settings
) -> None:
    # Arrange
    headers = auth(settings)
    book = Notebook(settings.workspace_path, IST, settings.workspace_files)
    space = book.edit({"kind": "space", "title": "Home"})["id"]
    document = book.edit(
        {"kind": "document", "title": "Kitchen", "container": space, "body": "# Plan\n\nWhite."}
    )["id"]
    for kind, title, body in (
        ("section", "Costs", "| A | B |\n|--|--|\n| x | 1 |"),
        ("item", "Call", ""),
    ):
        book.edit({"kind": kind, "title": title, "container": document, "body": body})

    # Act
    shown = client.get(f"/workspaces/{document}", headers=headers).json()
    found = client.get("/workspaces", params={"search": "white"}, headers=headers).json()
    unknown = client.get("/workspaces/nothing", headers=headers)

    # Assert
    assert [block["kind"] for block in shown["blocks"]] == ["heading", "text"]
    (section,) = shown["sections"]
    assert (section["title"], section["blocks"][0]["kind"]) == ("Costs", "table")
    assert [item["title"] for item in shown["items"]] == ["Call"]
    assert not shown["more"]
    assert [entry["title"] for entry in found] == ["Kitchen"]
    assert unknown.status_code == 404


@pytest.mark.parametrize(("token", "starts"), [("token", True), ("", False)])
def test_the_chat_starts_with_the_service_once_a_bot_is_set_up(
    settings: Settings, monkeypatch: pytest.MonkeyPatch, token: str, starts: bool
) -> None:
    # Arrange
    begun: list[Services] = []

    async def chat(s: Settings, services: Services) -> None:
        begun.append(services)

    monkeypatch.setattr("groot.api.app.talk_on_discord", chat)
    settings = settings.model_copy(update={"discord_bot_token": SecretStr(token)})

    # Act
    with build_client(settings, ScriptedProvider(settings, [])) as test_client:
        test_client.get("/health")

    # Assert
    assert bool(begun) is starts


def test_a_chat_that_cannot_be_loaded_says_so_in_the_log(
    settings: Settings, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    # Arrange
    monkeypatch.setitem(sys.modules, "groot.integrations.discord.bot", None)
    settings = settings.model_copy(update={"discord_bot_token": SecretStr("token")})

    # Act
    with build_client(settings, ScriptedProvider(settings, [text_turn("pong!")])) as test_client:
        response = test_client.post("/events", json={"text": "ping?"}, headers=auth(settings))

    # Assert
    assert response.json()["answer"] == "pong!"
    assert "Discord is off until Groot restarts" in caplog.text


@pytest.mark.parametrize(
    ("problem", "logged"),
    [
        (ChatError("the token is wrong"), "the token is wrong"),
        (RuntimeError("bug"), "RuntimeError"),
    ],
)
def test_a_chat_that_fails_leaves_the_rest_of_groot_working(
    settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    problem: Exception,
    logged: str,
) -> None:
    # Arrange
    async def fails(self: DiscordBot, listener: object) -> None:
        raise problem

    monkeypatch.setattr(DiscordBot, "run", fails)
    settings = settings.model_copy(update={"discord_bot_token": SecretStr("token")})

    # Act
    with build_client(settings, ScriptedProvider(settings, [text_turn("pong!")])) as test_client:
        response = test_client.post("/events", json={"text": "ping?"}, headers=auth(settings))

    # Assert
    assert response.json()["answer"] == "pong!"
    assert "Discord is off" in caplog.text
    assert logged in caplog.text


# Devices: two services on this machine, over the real connection between them


@pytest.fixture
def desk(settings: Settings, tmp_path: Path) -> Iterator[tuple[TestClient, dict[str, str]]]:
    """Another machine with a Groot of its own."""
    own = settings.model_copy(update={"data_dir": tmp_path / "desk", "device_name": "Desk"})
    with build_client(own, ScriptedProvider(own, [])) as test_client:
        yield test_client, auth(own)


def let_in(host: TestClient, headers: dict[str, str], answer: str) -> None:
    """The user answers on `host` once somebody waits."""
    for _ in range(200):
        if waiting := host.get("/devices", headers=headers).json()["waiting"]:
            path = f"/devices/{waiting[0]['id']}/{answer}"
            assert host.post(path, headers=headers).status_code == 204
            return
        time.sleep(0.05)
    raise AssertionError("nobody asked to join")


def test_a_device_joins_with_a_code_and_a_yes_and_is_removed(
    client: TestClient, settings: Settings, desk: tuple[TestClient, dict[str, str]]
) -> None:
    # Arrange
    here = auth(settings)
    newcomer, there = desk
    code = client.post("/devices/invitation", headers=here).json()["code"]

    # Act
    with ThreadPoolExecutor() as pool:
        yes = pool.submit(let_in, client, here, "accept")
        joined = newcomer.post("/devices/join", json={"code": code}, headers=there)
        yes.result()
    known = client.get("/devices", headers=here).json()["devices"]
    seen_there = newcomer.get("/devices", headers=there).json()["devices"]
    ordered = client.put(
        "/devices/order", json={"order": [known[1]["here"], known[0]["here"]]}, headers=here
    )
    in_order = client.get("/devices", headers=here).json()["devices"]
    removed = client.delete(f"/devices/{known[1]['id']}", headers=here)

    # Assert
    assert joined.status_code == 204
    assert [device["master"] for device in known] == [True, False]
    assert ordered.status_code == 204
    assert [device["name"] for device in in_order] == ["Desk", known[0]["name"]]
    assert [device["this"] for device in known] == [True, False]
    assert known[1]["name"] == "Desk"
    assert [device["live"] for device in seen_there] == [True, True]
    assert removed.json() == {"sign_in_again": [], "change": []}
    assert len(client.get("/devices", headers=here).json()["devices"]) == 1


def test_a_device_the_user_refuses_stays_outside(
    client: TestClient, settings: Settings, desk: tuple[TestClient, dict[str, str]]
) -> None:
    # Arrange
    here = auth(settings)
    newcomer, there = desk
    code = client.post("/devices/invitation", headers=here).json()["code"]

    # Act
    with ThreadPoolExecutor() as pool:
        no = pool.submit(let_in, client, here, "refuse")
        joined = newcomer.post("/devices/join", json={"code": code}, headers=there)
        no.result()

    # Assert
    assert joined.status_code == 409
    assert joined.json()["detail"] == "the user said no on the other device"
    assert len(client.get("/devices", headers=here).json()["devices"]) == 1


def test_a_join_the_user_calls_off_ends_at_once(
    client: TestClient, settings: Settings, desk: tuple[TestClient, dict[str, str]]
) -> None:
    # Arrange
    here = auth(settings)
    newcomer, there = desk
    code = client.post("/devices/invitation", headers=here).json()["code"]

    # Act
    with ThreadPoolExecutor() as pool:
        joined = pool.submit(newcomer.post, "/devices/join", json={"code": code}, headers=there)
        while not client.get("/devices", headers=here).json()["waiting"]:
            time.sleep(0.05)
        stopped = newcomer.delete("/devices/join", headers=there)

    # Assert
    assert stopped.status_code == 204
    assert joined.result().json()["detail"] == "you called it off"
    assert len(client.get("/devices", headers=here).json()["devices"]) == 1


@pytest.mark.parametrize(
    ("method", "path", "status"),
    [
        ("POST", "/devices/leave", 409),
        ("POST", f"/devices/{'ab' * 32}/accept", 404),
        ("DELETE", f"/devices/{'ab' * 32}", 404),
        ("DELETE", f"/devices/{'ab' * 32}?lost=true", 404),
        ("POST", "/replaced/abc/back", 404),
    ],
)
def test_devices_say_what_cannot_be_done(
    client: TestClient, settings: Settings, method: str, path: str, status: int
) -> None:
    # Act
    response = client.request(method, path, headers=auth(settings))

    # Assert
    assert response.status_code == status


def test_a_wrong_code_is_said_to_be_one_without_repeating_it(
    client: TestClient, settings: Settings
) -> None:
    # Act
    response = client.post("/devices/join", json={"code": "hunter2"}, headers=auth(settings))

    # Assert
    assert response.status_code == 409
    assert "isn't a code" in response.json()["detail"]
    assert "hunter2" not in response.text


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("GET", "/devices"),
        ("POST", "/devices/invitation"),
        ("POST", "/devices/join"),
        ("POST", "/devices/leave"),
        ("POST", f"/devices/{'ab' * 32}/accept"),
        ("DELETE", f"/devices/{'ab' * 32}"),
        ("DELETE", "/devices/work/abcdefabcdef"),
        ("PUT", "/devices/order"),
        ("GET", "/replaced"),
        ("POST", "/replaced/abc/back"),
    ],
)
def test_devices_need_the_token(client: TestClient, method: str, path: str) -> None:
    # Act
    response = client.request(method, path)

    # Assert
    assert response.status_code == 401


def test_a_device_on_its_own_loads_no_connection(settings: Settings) -> None:
    # Arrange
    program = (
        "import sys\n"
        "from tests.test_api import ScriptedProvider, Settings, build_client\n"
        f"s = Settings(timezone='UTC', data_dir={str(settings.data_dir)!r}, _env_file=None)\n"
        "with build_client(s, ScriptedProvider(s, [])) as c: c.get('/health')\n"
        "print('iroh' in sys.modules)"
    )

    # Act
    ran = subprocess.run(
        [sys.executable, "-c", program], capture_output=True, text=True, check=True
    )

    # Assert
    assert ran.stdout.strip() == "False"


@pytest.mark.parametrize("how", ["called", "speaking", "spoken", "recognized"])
def test_a_device_alone_answers_whatever_it_hears(
    settings: Settings, client: TestClient, how: str
) -> None:
    # Act
    told = {"how": how, "level": 0.1, "within": 3}
    response = client.post("/voice/heard", headers=auth(settings), json=told)

    # Assert
    assert response.json() == {"answer": True, "others": False}


def test_a_run_that_waits_for_a_device_is_listed_and_cancelled(
    client: TestClient, settings: Settings
) -> None:
    # Arrange
    headers = auth(settings)
    book = Notebook(settings.workspace_path, IST, settings.workspace_files)
    space = str(book.edit({"kind": "space", "title": "Lab"})["id"])

    def missing(agent: str, web: bool) -> list[str]:
        raise ToolError("Install it first")

    async def propose() -> str:
        runs = Runs(book, None, waits=lambda: True, how=missing)
        return (await runs.start("codex", "Prices", space, "prices", False, ".", []))["id"]

    run_id = asyncio.run(propose())

    # Act
    listed = client.get("/devices", headers=headers).json()["work"]
    cancelled = client.delete(f"/devices/work/{run_id}", headers=headers)
    again = client.delete(f"/devices/work/{run_id}", headers=headers)

    # Assert
    assert [(run["id"], run["title"], run["needs"]) for run in listed] == [
        (run_id, "Prices", "Codex")
    ]
    assert (cancelled.status_code, again.status_code) == (204, 404)
    assert client.get("/devices", headers=headers).json()["work"] == []


def test_a_phone_sleeps_until_the_next_reminder_or_to_do(settings: Settings) -> None:
    # Arrange
    tomorrow = datetime.now(IST).replace(microsecond=0) + timedelta(days=1)

    def at(hours: int) -> str:
        return (tomorrow + timedelta(hours=hours)).replace(tzinfo=None).isoformat()

    provider = ScriptedProvider(
        settings,
        [
            tool_turn(("reminders__create_reminder", {"text": "Stretch", "at": at(5)})),
            text_turn("Set."),
            tool_turn(("todos__add_todo", {"text": "Send the deck", "due": at(2)})),
            text_turn("Added."),
        ],
    )
    with build_client(settings, provider) as client:

        def upcoming() -> Any:
            return client.get("/reminders/next", headers=auth(settings)).json()["at"]

        # Act
        before = upcoming()
        client.post("/events", json={"text": "Remind me to stretch"}, headers=auth(settings))
        reminder = upcoming()
        client.post("/events", json={"text": "I owe Ariel the deck"}, headers=auth(settings))
        todo = upcoming()

    # Assert
    assert before is None
    assert datetime.fromisoformat(reminder) == tomorrow + timedelta(hours=5)
    assert datetime.fromisoformat(todo) == tomorrow + timedelta(hours=2)
