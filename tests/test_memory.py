import json
from datetime import date
from pathlib import Path

import pytest
from mcp.server.mcpserver.exceptions import ToolError

from groot.servers.memory.server import (
    MAX_FACTS,
    append_fact,
    build_server,
    learned_facts,
    remove_fact,
)
from groot.tools.hub import ToolHub
from tests.conftest import shipped_spec

pytestmark = pytest.mark.anyio

HAND_WRITTEN = "# Profile\n\n- Ariel is my manager, and I report weekly\n"


async def call(profile: Path, tool: str, **arguments: object) -> tuple[str, bool]:
    async with ToolHub([(shipped_spec("memory"), build_server(profile))]) as hub:
        found = hub.get(f"memory__{tool}")
        assert found is not None
        result = await hub.call(found, dict(arguments))
    return result.content, result.is_error


async def test_remember_does_not_save_a_fact_twice(tmp_path: Path) -> None:
    # Arrange
    profile = tmp_path / "profile.md"

    # Act
    first = await call(profile, "remember", fact="I prefer meetings after 11")
    again = await call(profile, "remember", fact="i prefer  meetings after 11")

    # Assert
    fact_id = json.loads(first[0])["id"]
    assert json.loads(first[0]) == {"noted": "I prefer meetings after 11", "id": fact_id}
    assert json.loads(again[0]) == {
        "already_remembered": "i prefer meetings after 11",
        "id": fact_id,  # the same fact, whatever its case
    }
    assert learned_facts(profile) == ["I prefer meetings after 11"]


async def test_remember_stops_at_the_limit(tmp_path: Path) -> None:
    # Arrange
    profile = tmp_path / "profile.md"
    for n in range(MAX_FACTS):
        append_fact(profile, f"fact {n}", date(2026, 12, 9))

    # Act
    content, is_error = await call(profile, "remember", fact="one more")

    # Assert
    assert is_error and "forget" in content


def test_forget_removes_only_the_closest_learned_fact(tmp_path: Path) -> None:
    # Arrange
    profile = tmp_path / "profile.md"
    profile.write_text(HAND_WRITTEN)
    append_fact(profile, "Ariel is my manager", date(2026, 12, 9))
    append_fact(profile, "I take the train on Fridays", date(2026, 12, 9))

    # Act
    removed = remove_fact(profile, "ariel is my manager")

    # Assert
    assert removed == "Ariel is my manager"
    assert learned_facts(profile) == ["I take the train on Fridays"]
    assert profile.read_text().startswith(HAND_WRITTEN)


def test_forget_with_no_close_fact_is_an_error(tmp_path: Path) -> None:
    # Arrange
    profile = tmp_path / "profile.md"
    profile.write_text(HAND_WRITTEN)
    append_fact(profile, "I take the train on Fridays", date(2026, 12, 9))

    # Act & Assert
    with pytest.raises(ToolError, match="no remembered fact"):
        remove_fact(profile, "Ariel is my manager")


def test_old_heading_is_still_read(tmp_path: Path) -> None:
    # Arrange
    profile = tmp_path / "profile.md"
    profile.write_text(
        "# Profile\n\n## Learned (approved by you)\n- Ariel is my manager (added 2026-12-01)\n"
    )

    # Act
    append_fact(profile, "I like tea", date(2026, 12, 9))

    # Assert
    assert learned_facts(profile) == ["Ariel is my manager", "I like tea"]
    assert profile.read_text().count("## Learned") == 1


async def test_list_memories(tmp_path: Path) -> None:
    # Arrange
    profile = tmp_path / "profile.md"
    append_fact(profile, "I like tea", date(2026, 12, 9))

    # Act
    content, is_error = await call(profile, "list_memories")

    # Assert
    assert not is_error
    (fact,) = json.loads(content)["facts"]
    assert fact["fact"] == "I like tea"
    assert len(fact["id"]) == 10
