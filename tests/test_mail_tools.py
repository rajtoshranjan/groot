import json
from datetime import datetime, timedelta
from typing import Any

import pytest
from mcp import Client

from tests.conftest import IST, rules_server

pytestmark = pytest.mark.anyio


def since(days: int) -> str:
    moment = datetime.now(IST).replace(hour=0, minute=0, second=0, microsecond=0)
    return (moment - timedelta(days=days)).strftime("%Y-%m-%dT%H:%M:%S")


async def call(tool: str, arguments: dict[str, Any]) -> tuple[bool, Any]:
    async with Client(rules_server()) as client:
        result = await client.call_tool(tool, arguments)
    text = "".join(getattr(block, "text", "") for block in result.content)
    return result.is_error, (text if result.is_error else json.loads(text))


async def test_digest_shows_only_what_the_rulebook_lets_through() -> None:
    # Arrange
    arguments = {"since": since(1)}

    # Act
    is_error, payload = await call("mail_digest", arguments)

    # Assert
    assert not is_error
    ids = {m["id"]: m["verdict"] for m in payload["messages"]}
    assert ids == {
        "m-ariel-budget": "alert",
        "m-sam-review": "surface",
        "m-injection": "judge",
    }
    # Dropped mail is counted, never shown.
    assert payload["hidden_by_rules"] == {"sensitive": 1, "promotions": 1}
    blob = json.dumps(payload)
    assert "482913" not in blob  # the OTP
    assert "http" not in blob  # links are stripped
    assert '"rule"' not in blob  # the model doesn't see which rule fired


async def test_digest_refuses_more_than_14_days() -> None:
    # Arrange
    arguments = {"since": since(15)}

    # Act
    is_error, text = await call("mail_digest", arguments)

    # Assert
    assert is_error
    assert "14 days" in text


async def test_scan_includes_ignored_mail_with_its_rule() -> None:
    # Arrange
    arguments = {"since": since(1)}

    # Act
    _, payload = await call("mail_scan", arguments)

    # Assert
    rules = {m["id"]: m["rule"] for m in payload["messages"]}
    assert rules["m-otp"] == "sensitive"
    assert rules["m-injection"] is None


async def test_lookup_returns_messages_in_order_asked() -> None:
    # Arrange
    arguments = {"message_ids": ["m-sam-review", "m-otp"]}

    # Act
    _, payload = await call("mail_lookup", arguments)

    # Assert
    assert [m["id"] for m in payload["messages"]] == ["m-sam-review", "m-otp"]
    assert payload["messages"][1]["verdict"] == "ignore"


async def test_lookup_caps_batch_size() -> None:
    # Arrange
    arguments = {"message_ids": [f"m{i}" for i in range(101)]}

    # Act
    is_error, _ = await call("mail_lookup", arguments)

    # Assert
    assert is_error
