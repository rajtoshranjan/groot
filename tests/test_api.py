from collections.abc import AsyncIterator, Iterator
from contextlib import asynccontextmanager
from datetime import datetime, timedelta
from typing import Any

import pytest
from fastapi.testclient import TestClient
from mcp.server.mcpserver import MCPServer

from groot.agent.loop import AgentLoop
from groot.api.app import create_app
from groot.api.auth import create_token
from groot.bootstrap import Services
from groot.config import Settings
from groot.core.actions import ActionExecutor
from groot.core.handler import EventHandler
from groot.core.jobs.base import JobResult
from groot.core.todos import TodoList
from groot.domain.permissions import PermissionLevel
from groot.errors import LLMError
from groot.llm.base import LLMSession, ModelTurn
from groot.servers.desk.server import build_server as build_desk_server
from groot.servers.todos.server import build_server as build_todos_server
from groot.servers.todos.store import TodoStore
from groot.storage.actions import ActionStore
from groot.storage.database import connect
from groot.storage.request_log import RequestLog
from groot.tools.hub import ToolHub
from groot.tools.registry import ServerSpec
from tests.conftest import (
    IST,
    ScriptedProvider,
    ScriptedSession,
    shipped_spec,
    text_turn,
    tool_turn,
)


class FailingSession(ScriptedSession):
    async def complete(self) -> ModelTurn:
        raise LLMError("Could not reach the Anthropic API.")


class FailingProvider(ScriptedProvider):
    def open_session(self, *, system: str, tools: object) -> LLMSession:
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
        conn = connect(s.db_path)
        log = RequestLog(conn)
        store = ActionStore(conn)
        spec = ServerSpec(
            name="clock",
            command="x",
            tool_permissions={"set_alarm": PermissionLevel.REVERSIBLE_WRITE},
        )
        todos = build_todos_server(TodoStore(None), tz=IST, retention=timedelta(days=30))
        servers = [
            (spec, clock_server()),
            (shipped_spec("todos"), todos),
            (shipped_spec("desk"), build_desk_server()),
        ]
        async with ToolHub(servers) as hub:
            agent = AgentLoop(provider, hub, store, max_rounds=4)
            yield Services(
                handler=EventHandler(s, agent, log, {"morning_briefing": EchoJob()}),
                request_log=log,
                actions=ActionExecutor(hub, store, ttl=timedelta(minutes=30)),
                todos=TodoList(hub),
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
    assert client.get("/health").json() == {"status": "ok"}


@pytest.mark.parametrize("header", [None, "Bearer wrong", "Basic abc", "Bearer ünïcode"])
def test_events_require_the_token(client: TestClient, header: str | None) -> None:
    # Sent as latin-1 bytes, the way a misbehaving client could.
    headers = {b"Authorization": header.encode("latin-1")} if header else {}
    response = client.post("/events", json={"text": "hi"}, headers=headers)
    assert response.status_code == 401


def test_event_is_answered_logged_and_flaggable(client: TestClient, settings: Settings) -> None:
    response = client.post(
        "/events", json={"text": "ping?", "client": "helper"}, headers=auth(settings)
    )
    assert response.status_code == 200
    body = response.json()
    assert (body["answer"], body["outcome"]) == ("pong!", "ok")

    flagged = client.post(f"/requests/{body['request_id']}/only-here", headers=auth(settings))
    assert flagged.status_code == 204
    missing = client.post("/requests/nope/only-here", headers=auth(settings))
    assert missing.status_code == 404

    row = connect(settings.db_path).execute("SELECT * FROM request_log").fetchone()
    assert row["client"] == "helper"
    assert row["tools_called"] == '["clock__ping"]'
    assert row["input_tokens"] == 30
    assert row["only_here"] == 1
    # Neither the question nor the answer is stored.
    assert "ping?" not in [str(v) for v in tuple(row)]
    assert "pong!" not in [str(v) for v in tuple(row)]


def test_rejects_invalid_event(client: TestClient, settings: Settings) -> None:
    response = client.post("/events", json={"text": ""}, headers=auth(settings))
    assert response.status_code == 422


def test_model_failure_is_logged_and_returned_as_502(settings: Settings) -> None:
    with build_client(settings, FailingProvider(settings, [])) as failing:
        response = failing.post("/events", json={"text": "hi"}, headers=auth(settings))
    assert response.status_code == 502
    assert "Anthropic" in response.json()["detail"]
    row = connect(settings.db_path).execute("SELECT outcome FROM request_log").fetchone()
    assert row["outcome"] == "error"


def test_weekly_stats(client: TestClient, settings: Settings) -> None:
    client.post("/events", json={"text": "ping?"}, headers=auth(settings))
    now = datetime.now(settings.tz)
    (week,) = RequestLog(connect(settings.db_path)).weekly_stats(since=now, until=now)
    assert week.requests == 1
    assert week.only_here == 0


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
    NOTES.clear()
    test_client, body = propose_alarm(settings)
    try:
        (proposal,) = body["proposals"]
        assert proposal["arguments"] == {"at": "07:00"}
        assert NOTES == []
        listed = test_client.get("/actions", headers=auth(settings)).json()
        assert [p["id"] for p in listed] == [proposal["id"]]

        done = test_client.post(f"/actions/{proposal['id']}/confirm", headers=auth(settings))
        assert done.json()["status"] == "executed"
        assert NOTES == ["07:00"]
        again = test_client.post(f"/actions/{proposal['id']}/confirm", headers=auth(settings))
        assert again.status_code == 409
        assert test_client.get("/actions", headers=auth(settings)).json() == []
    finally:
        test_client.__exit__(None, None, None)


def test_rejected_write_never_runs(settings: Settings) -> None:
    NOTES.clear()
    test_client, body = propose_alarm(settings)
    try:
        action_id = body["proposals"][0]["id"]
        rejected = test_client.post(f"/actions/{action_id}/reject", headers=auth(settings))
        assert rejected.json()["status"] == "rejected"
        confirm = test_client.post(f"/actions/{action_id}/confirm", headers=auth(settings))
        assert confirm.status_code == 409
        assert NOTES == []
    finally:
        test_client.__exit__(None, None, None)


def test_actions_need_the_token(client: TestClient) -> None:
    assert client.get("/actions").status_code == 401
    assert client.post("/actions/x/confirm").status_code == 401


def test_job_runs_on_demand_and_is_logged(client: TestClient, settings: Settings) -> None:
    response = client.post("/jobs/morning_briefing/run", headers=auth(settings))
    assert response.json()["answer"] == "briefing sent"
    row = connect(settings.db_path).execute("SELECT * FROM request_log").fetchone()
    assert (row["client"], row["event_type"]) == ("timer", "timer:morning_briefing")
    unknown = client.post("/jobs/nope/run", headers=auth(settings))
    assert unknown.status_code == 422


def test_todos_can_be_listed_and_ticked_off(settings: Settings) -> None:
    provider = ScriptedProvider(
        settings,
        [tool_turn(("todos__add_todo", {"text": "send Ariel the deck"})), text_turn("Added.")],
    )
    with build_client(settings, provider) as client:
        client.post("/events", json={"text": "I'll send Ariel the deck"}, headers=auth(settings))
        (todo,) = client.get("/todos", headers=auth(settings)).json()
        assert (todo["text"], todo["due"], todo["overdue"]) == ("send Ariel the deck", None, False)

        done = client.post(f"/todos/{todo['id']}/done", headers=auth(settings))
        assert done.status_code == 204
        assert client.get("/todos", headers=auth(settings)).json() == []
        again = client.post(f"/todos/{todo['id']}/done", headers=auth(settings))
        assert again.status_code == 404
        assert client.get("/todos").status_code == 401


def test_a_fill_comes_back_and_the_log_keeps_only_a_screen_flag(settings: Settings) -> None:
    provider = ScriptedProvider(
        settings, [tool_turn(("desk__fill_field", {"text": "Thu 10-12"})), text_turn("Filled.")]
    )
    screen = {"app": "Mail", "title": "Re: slots", "text": "When are you free Thursday?"}
    with build_client(settings, provider) as client:
        body = client.post(
            "/events",
            json={"text": "fill my Thursday slots", "screen": screen, "can_fill": True},
            headers=auth(settings),
        ).json()
    assert body["client_actions"] == [{"kind": "fill", "text": "Thu 10-12"}]
    row = connect(settings.db_path).execute("SELECT * FROM request_log").fetchone()
    assert row["screen"] == 1
    stored = [str(v) for v in tuple(row)]
    assert not any("Thursday" in v or "Thu 10-12" in v for v in stored)
