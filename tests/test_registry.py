import sys
from pathlib import Path

import pytest

from groot.config import REPO_ROOT
from groot.domain.permissions import PermissionLevel
from groot.errors import ConfigError
from groot.tools.registry import load_servers


def write(tmp_path: Path, body: str) -> Path:
    path = tmp_path / "servers.toml"
    path.write_text(body)
    return path


def test_shipped_registry_loads() -> None:
    # Arrange
    path = REPO_ROOT / "config" / "servers.toml"

    # Act
    specs = {s.name: s for s in load_servers(path)}

    # Assert
    assert set(specs) == {"rules", "memory", "reminders", "todos", "desk"}
    rules, memory, reminders = specs["rules"], specs["memory"], specs["reminders"]
    assert rules.permission is PermissionLevel.READ
    assert rules.untrusted_content
    assert rules.stdio_command() == (sys.executable, ["-m", "groot.servers.rules"])
    # Holds are writes: proposed, never run without confirmation.
    assert rules.permission_for("create_hold") is PermissionLevel.REVERSIBLE_WRITE
    assert rules.permission_for("remove_hold") is PermissionLevel.REVERSIBLE_WRITE
    assert set(rules.internal_tools) == {"mail_scan", "mail_lookup"}
    # Memory saves itself, but never after reading text other people wrote.
    assert memory.permission_for("remember") is PermissionLevel.PRIVATE_WRITE
    assert memory.permission_for("forget") is PermissionLevel.PRIVATE_WRITE
    assert memory.clean_run_only
    # Reminders are Groot's own list: no confirmation; delivery is Groot's own job.
    assert reminders.permission_for("create_reminder") is PermissionLevel.PRIVATE_WRITE
    assert reminders.permission_for("cancel_reminder") is PermissionLevel.PRIVATE_WRITE
    assert set(reminders.internal_tools) == {"due_reminders", "mark_delivered"}
    assert not reminders.clean_run_only
    # To-dos come only from the user's own words.
    todos = specs["todos"]
    assert todos.clean_run_only
    assert todos.permission_for("add_todo") is PermissionLevel.PRIVATE_WRITE
    assert set(todos.internal_tools) == {"due_todos", "mark_nudged"}
    # Filling a field is done by the client and never submits.
    assert specs["desk"].permission is PermissionLevel.LOCAL_INPUT


def test_tool_permission_overrides_server_default(tmp_path: Path) -> None:
    # Arrange
    path = write(
        tmp_path,
        """
        [servers.notes]
        command = "notes-mcp"
        tool_permissions = { delete_note = "irreversible_write" }
        """,
    )

    # Act
    (spec,) = load_servers(path)
    read_level = spec.permission_for("read_note")
    delete_level = spec.permission_for("delete_note")

    # Assert
    assert read_level is PermissionLevel.READ
    assert delete_level is PermissionLevel.IRREVERSIBLE_WRITE


@pytest.mark.parametrize(
    "body",
    [
        '[servers.x]\nmodule = "a"\nurl = "https://b"\n',  # two targets
        '[servers.x]\npermission = "read"\n',  # no target
        '[servers.X]\nmodule = "a"\n',  # bad name
        '[servers.x]\nmodule = "a"\npermission = "admin"\n',  # unknown level
        '[servers.x]\nmodule = "a"\nsurprise = true\n',  # unknown key
    ],
)
def test_invalid_entries_are_rejected(tmp_path: Path, body: str) -> None:
    # Arrange
    path = write(tmp_path, body)

    # Act & Assert
    with pytest.raises(ConfigError):
        load_servers(path)


def test_missing_file(tmp_path: Path) -> None:
    # Arrange
    path = tmp_path / "nope.toml"

    # Act & Assert
    with pytest.raises(ConfigError, match="not found"):
        load_servers(path)
