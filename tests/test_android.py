"""Groot inside the app on a phone: what the Android client calls (groot_android.py)."""

import json
import os
import re
import socket
import subprocess
import sys
from pathlib import Path

import pytest

from groot.machine import or_run

ROOT = Path(__file__).parents[1]
BRIDGE = ROOT / "clients/android/src/main/python"


@pytest.fixture
def phone(tmp_path: Path) -> dict[str, str]:
    """The environment `Groot.kt` sets before Python starts."""
    (tmp_path / "config").symlink_to(ROOT / "config")
    with socket.socket() as free:
        free.bind(("127.0.0.1", 0))
        port = free.getsockname()[1]
    kept = {name: value for name, value in os.environ.items() if not name.startswith("GROOT_")}
    return kept | {
        "PYTHONPATH": f"{BRIDGE}:{ROOT / 'src'}",
        "GROOT_ROOT": str(tmp_path),
        "GROOT_DATA_DIR": str(tmp_path),
        "GROOT_CAN_BE_MASTER": "false",
        "GROOT_TIMEZONE": "Asia/Kolkata",
        "GROOT_TAKES_WORK": "false",
        "GROOT_PORT": str(port),
    }


def in_the_app(phone: dict[str, str], script: str) -> dict[str, object]:
    """What `script` says last, run in a process of its own: the bridge takes over stdout."""
    ran = subprocess.run(
        [sys.executable, "-c", script], env=phone, capture_output=True, text=True, timeout=90
    )
    assert ran.returncode == 0, ran.stderr[-2000:]
    said: dict[str, object] = json.loads(ran.stdout.splitlines()[-1])
    return said


def test_the_service_and_its_commands_run_inside_the_app(phone: dict[str, str]) -> None:
    # Arrange
    script = """
import json, groot_android as groot
groot.start("Asia/Kolkata")
servers = json.loads(groot.run('["mcp", "list", "--json"]', ""))
groot.run('["memory", "add"]', "I have two cats\\n")
groot.restart()
try:
    groot.run('["confirm", "nothing", "--json"]', "")
except Exception as exc:
    refused = str(exc)
print(json.dumps({
    "own": json.dumps([s["name"] for s in servers if not s["added"]]),
    "memory": groot.run('["memory", "--json"]', ""),
    "cards": json.loads(groot.board(None))["cards"],
    "refused": refused,
}))
"""

    # Act
    said = in_the_app(phone, script)

    # Assert
    own = set(json.loads(str(said["own"])))
    assert {"computer", "desk", "reminders", "rules", "whiteboard"} <= own
    assert "I have two cats" in str(said["memory"])
    assert said["cards"] == []
    assert "no action 'nothing'" in str(said["refused"])


def test_the_apps_copies_go_with_a_question(phone: dict[str, str], tmp_path: Path) -> None:
    # Arrange
    notes, empty = tmp_path / "notes.txt", tmp_path / "empty.txt"
    notes.write_text("Buy milk")
    empty.touch()
    script = f"""
import json, groot_android as groot
from groot import client
groot.start("Asia/Kolkata")
client.ask = lambda settings, event: event
sent = json.loads(groot.ask(json.dumps({{"text": "", "files": [{str(notes)!r}]}})))
plain = json.loads(groot.ask('{{"text": "Hello", "files": []}}'))
try:
    groot.ask(json.dumps({{"text": "", "files": [{str(empty)!r}]}}))
except Exception as exc:
    refused = str(exc)
print(json.dumps({{"sent": sent["attachments"], "plain": sorted(plain), "refused": refused}}))
"""

    # Act
    said = in_the_app(phone, script)

    # Assert
    assert said["sent"] == [{"name": "notes.txt", "data": "QnV5IG1pbGs="}]
    assert said["plain"] == ["client", "device", "text"]
    assert said["refused"] == "empty.txt is empty"


def test_a_service_that_cannot_start_says_why_and_leaves_the_settings(
    phone: dict[str, str],
) -> None:
    # Arrange
    Path(phone["GROOT_ROOT"], ".env").write_text("GROOT_LLM_PROVIDER=nobody\n")
    script = """
import json, groot_android as groot
try:
    groot.start("Asia/Kolkata")
except Exception as exc:
    problem = str(exc)
groot.run('["settings", "set", "llm_provider"]', "chatgpt\\n")
groot.start("Asia/Kolkata")
print(json.dumps({"problem": problem, "board": groot.board(None) is not None}))
"""

    # Act
    said = in_the_app(phone, script)

    # Assert
    assert str(said["problem"]).startswith("Groot could not start: ")
    assert said["board"] is True


def test_a_sign_in_the_user_calls_off_ends(phone: dict[str, str]) -> None:
    # Arrange
    script = """
import json, sys, threading, groot_android as groot
from types import SimpleNamespace
from groot import callback
from groot.errors import GrootError
app = SimpleNamespace(browse=lambda url: True)
sys.modules["java"] = SimpleNamespace(jclass=lambda name: app)
groot.start("Asia/Kolkata")
callback.LOOK_SECONDS = 0.05
sign_in = '["chatgpt-login", "--here"]'
threading.Timer(0.5, groot.call_off, [sign_in]).start()
try:
    groot.run(sign_in, "")
except GrootError as exc:
    print(json.dumps({"said": str(exc)}))
"""

    # Act
    said = in_the_app(phone, script)

    # Assert
    assert said["said"] == "the sign-in was cancelled"


def test_board_can_be_read_before_the_service_imports(phone: dict[str, str]) -> None:
    # Arrange
    script = """
import json, sys, groot_android as groot
from datetime import datetime, UTC
from groot.config import Settings
from groot.servers.whiteboard.store import BoardStore, Face
store = BoardStore(Settings().board_path)
store.add(Face("Note", body="Remember this"), datetime.now(UTC), kept=True)
store.add(Face("Today", live="todos__list_todos", arguments={"secret": "hidden"}),
          datetime.now(UTC), kept=False)
store.close()
print(json.dumps({"preview": json.loads(groot.preview("Asia/Kolkata")), "heavy":
                  sorted({"fastapi", "mcp", "uvicorn", "groot.bootstrap", "groot.callback",
                          "certifi", "webbrowser"} & sys.modules.keys())}))
"""

    # Act
    said = in_the_app(phone, script)

    # Assert
    assert said["heavy"] == []
    preview = said["preview"]
    assert isinstance(preview, dict)
    note, live = preview["cards"]
    assert note["blocks"][0]["text"] == "Remember this"
    assert live["blocks"] == []
    assert "arguments" not in live
    assert "hidden" not in str(said)


def test_preview_respects_a_disabled_board(phone: dict[str, str]) -> None:
    # Arrange
    script = """
import json, groot_android as groot
from groot.config import Settings
Settings().added_servers_path.write_text('disabled = ["whiteboard"]')
print(json.dumps({"preview": groot.preview("Asia/Kolkata")}))
"""

    # Act
    said = in_the_app(phone, script)

    # Assert
    assert said["preview"] is None


def test_first_launch_preview_creates_no_database(phone: dict[str, str]) -> None:
    # Arrange
    script = """
import json, groot_android as groot
from groot.config import Settings
preview = json.loads(groot.preview("Asia/Kolkata"))
print(json.dumps({"preview": preview, "exists": Settings().board_path.exists()}))
"""

    # Act
    said = in_the_app(phone, script)

    # Assert
    assert said == {"preview": {"cards": []}, "exists": False}


def test_a_phone_is_never_told_to_use_a_terminal(monkeypatch: pytest.MonkeyPatch) -> None:
    # Arrange
    monkeypatch.setattr("groot.machine.on_android", lambda: True)

    # Act
    hint = "sign in under Settings → Model" + or_run("chatgpt-login")

    # Assert
    assert hint == "sign in under Settings → Model"


def test_a_release_has_a_build_for_every_phone() -> None:
    # Arrange
    gradle = (ROOT / "clients/android/build.gradle").read_text()
    release = (ROOT / ".github/workflows/android-release.yml").read_text()

    # Act
    built = re.findall(r"^        (\w+) \{\n            dimension 'runtime'", gradle, re.MULTILINE)
    released = re.findall(r"^          - variant: (\w+)$", release, re.MULTILINE)

    # Assert
    assert len(built) == 2
    assert released == built
