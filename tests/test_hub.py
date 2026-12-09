import json
import os
from pathlib import Path

import pytest
from mcp.server.mcpserver import MCPServer

from groot.config import REPO_ROOT
from groot.domain.permissions import PermissionLevel
from groot.servers.rules.server import build_server
from groot.servers.rules.sources import FixtureCalendarSource
from groot.tools.hub import ToolHub, client_target
from groot.tools.registry import ServerSpec, load_servers
from tests.conftest import FIXTURE, IST

pytestmark = pytest.mark.anyio


def notes_server() -> MCPServer:
    server = MCPServer("notes")

    @server.tool()
    def read_note(title: str) -> str:
        """Read a note."""
        return f"note {title}"

    @server.tool()
    def delete_note(title: str) -> str:
        """Delete a note."""
        return "deleted"

    return server


async def test_namespaces_tools_and_applies_registry_permissions() -> None:
    spec = ServerSpec(
        name="notes",
        command="unused",
        tool_permissions={"delete_note": PermissionLevel.IRREVERSIBLE_WRITE},
    )
    async with ToolHub([(spec, notes_server())]) as hub:
        assert [s.name for s in hub.specs()] == ["notes__delete_note", "notes__read_note"]
        read = hub.get("notes__read_note")
        delete = hub.get("notes__delete_note")
        assert read is not None and delete is not None
        assert read.permission is PermissionLevel.READ
        assert delete.permission is PermissionLevel.IRREVERSIBLE_WRITE
        result = await hub.call(read, {"title": "x"})
        assert (result.content, result.is_error) == ("note x", False)
        assert hub.get("notes__missing") is None


def test_stdio_target_forwards_only_groot_settings(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GROOT_TIMEZONE", "Asia/Kolkata")
    monkeypatch.setenv("SECRET_THING", "nope")
    target = client_target(ServerSpec(name="rules", module="groot.servers.rules"))
    assert not isinstance(target, (str, MCPServer))
    assert target.env is not None
    assert target.env["GROOT_TIMEZONE"] == "Asia/Kolkata"
    assert "SECRET_THING" not in target.env


async def test_in_process_rules_server_through_hub() -> None:
    spec = ServerSpec(name="rules", module="groot.servers.rules", untrusted_content=True)
    server = build_server(tz=IST, calendar=FixtureCalendarSource(FIXTURE, IST))
    async with ToolHub([(spec, server)]) as hub:
        tool = hub.get("rules__schedule")
        assert tool is not None
        result = await hub.call(tool, {"start": "2026-12-10T00:00:00", "end": "2026-12-11T00:00"})
        assert not result.is_error
        assert "events" in json.loads(result.content)


async def test_real_stdio_subprocess(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """The shipped registry entry starts the rules server as a child process."""
    monkeypatch.setenv("GROOT_TIMEZONE", "Asia/Kolkata")
    monkeypatch.setenv("GROOT_GOOGLE_SOURCE", "fixture")
    monkeypatch.setenv("GROOT_DATA_DIR", os.fspath(tmp_path))
    (spec,) = [s for s in load_servers(REPO_ROOT / "config" / "servers.toml") if s.name == "rules"]
    async with ToolHub.from_specs([spec]) as hub:
        names = [s.name for s in hub.specs()]
        # Internal tools are reachable by Groot's jobs but never offered to the model.
        assert names == ["rules__find_events", "rules__mail_digest", "rules__schedule"]
        assert hub.get("rules__mail_scan") is None
        assert hub.lookup("rules__mail_scan") is not None
