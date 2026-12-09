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
    rules, memory, reminders = load_servers(REPO_ROOT / "config" / "servers.toml")
    assert rules.name == "rules"
    assert rules.permission is PermissionLevel.READ
    assert rules.untrusted_content
    assert rules.stdio_command() == (sys.executable, ["-m", "groot.servers.rules"])
    # Holds are writes: proposed, never run without confirmation.
    assert rules.permission_for("create_hold") is PermissionLevel.REVERSIBLE_WRITE
    assert rules.permission_for("remove_hold") is PermissionLevel.REVERSIBLE_WRITE
    assert set(rules.internal_tools) == {"mail_scan", "mail_lookup"}
    # Memory is a write, and never allowed after reading mail or calendar.
    assert memory.permission is PermissionLevel.REVERSIBLE_WRITE
    assert memory.clean_run_only
    # Creating and cancelling reminders are proposals; delivery is Groot's own job.
    assert reminders.permission_for("create_reminder") is PermissionLevel.REVERSIBLE_WRITE
    assert reminders.permission_for("cancel_reminder") is PermissionLevel.REVERSIBLE_WRITE
    assert set(reminders.internal_tools) == {"due_reminders", "mark_delivered"}


def test_tool_permission_overrides_server_default(tmp_path: Path) -> None:
    (spec,) = load_servers(
        write(
            tmp_path,
            """
            [servers.notes]
            command = "notes-mcp"
            tool_permissions = { delete_note = "irreversible_write" }
            """,
        )
    )
    assert spec.permission_for("read_note") is PermissionLevel.READ
    assert spec.permission_for("delete_note") is PermissionLevel.IRREVERSIBLE_WRITE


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
    with pytest.raises(ConfigError):
        load_servers(write(tmp_path, body))


def test_missing_file(tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match="not found"):
        load_servers(tmp_path / "nope.toml")
