import json
from pathlib import Path
from typing import Any

import httpx2
import pytest
from pydantic import SecretStr

from groot.config import Settings
from groot.errors import NotifyError
from groot.notify.base import Notifier, NullNotifier
from groot.notify.discord import DiscordNotifier
from groot.notify.registry import build_notifier
from groot.notify.telegram import TelegramNotifier

pytestmark = pytest.mark.anyio

BOT_TOKEN = "123456:secret-bot-token"
WEBHOOK = "https://discord.com/api/webhooks/1/secret-webhook-token"


class Recording(Notifier):
    name = "recording"

    def __init__(self) -> None:
        self.sent: list[tuple[str, str]] = []

    async def _deliver(self, title: str, body: str) -> None:
        self.sent.append((title, body))


def recorder(sent: list[httpx2.Request], status: int = 200) -> httpx2.MockTransport:
    def handler(request: httpx2.Request) -> httpx2.Response:
        sent.append(request)
        return httpx2.Response(status, json={"ok": status == 200})

    return httpx2.MockTransport(handler)


def unreachable() -> httpx2.MockTransport:
    def handler(request: httpx2.Request) -> httpx2.Response:
        raise httpx2.ConnectError(f"cannot connect to {request.url}")

    return httpx2.MockTransport(handler)


async def test_links_are_stripped_and_length_capped() -> None:
    # Arrange
    notifier = Recording()
    body = "See https://evil.example/a " + "x" * 5000

    # Act
    await notifier.send("From [Ariel](https://x.example)", body)

    # Assert
    ((title, sent_body),) = notifier.sent
    assert title == "From Ariel"
    assert "evil.example" not in sent_body
    assert "[link removed]" in sent_body
    assert len(sent_body) <= 3500


async def test_telegram_sends_plain_text_to_the_one_chat() -> None:
    # Arrange
    sent: list[httpx2.Request] = []
    notifier = TelegramNotifier(BOT_TOKEN, "42", transport=recorder(sent))

    # Act
    await notifier.send("Briefing, Wed 09 Dec", "Standup at 10. https://evil.example")

    # Assert
    (request,) = sent
    assert str(request.url) == f"https://api.telegram.org/bot{BOT_TOKEN}/sendMessage"
    payload: dict[str, Any] = json.loads(request.content)
    assert payload == {
        "chat_id": "42",
        "text": "Briefing, Wed 09 Dec\n\nStandup at 10. [link removed]",
        "link_preview_options": {"is_disabled": True},
    }


async def test_discord_sends_without_previews_or_pings() -> None:
    # Arrange
    sent: list[httpx2.Request] = []
    notifier = DiscordNotifier(WEBHOOK, transport=recorder(sent))

    # Act
    await notifier.send("Mail from Ariel", "@everyone budget " + "x" * 3000)

    # Assert
    (request,) = sent
    assert str(request.url) == WEBHOOK
    payload: dict[str, Any] = json.loads(request.content)
    assert payload["flags"] == 4
    assert payload["allowed_mentions"] == {"parse": []}
    assert payload["content"].startswith("**Mail from Ariel**\n@everyone budget")
    assert len(payload["content"]) <= 2000


@pytest.mark.parametrize(
    ("notifier", "secret"),
    [
        (TelegramNotifier(BOT_TOKEN, "42", transport=unreachable()), "secret-bot-token"),
        (DiscordNotifier(WEBHOOK, transport=unreachable()), "secret-webhook-token"),
    ],
    ids=["telegram", "discord"],
)
async def test_failures_never_repeat_the_secret(notifier: Notifier, secret: str) -> None:
    # Act & Assert
    with pytest.raises(NotifyError) as error:
        await notifier.send("t", "b")

    # Assert
    assert secret not in str(error.value)
    assert error.value.__cause__ is None


async def test_refused_message_is_an_error() -> None:
    # Arrange
    notifier = TelegramNotifier(BOT_TOKEN, "42", transport=recorder([], status=403))

    # Act & Assert
    with pytest.raises(NotifyError, match="403"):
        await notifier.send("t", "b")


def test_telegram_needs_a_chat_id() -> None:
    # Arrange
    chat_id = ""

    # Act & Assert
    with pytest.raises(NotifyError, match="TELEGRAM"):
        TelegramNotifier(BOT_TOKEN, chat_id)


def test_discord_rejects_a_foreign_webhook() -> None:
    # Arrange
    webhook = "https://evil.example/hook"

    # Act & Assert
    with pytest.raises(NotifyError, match="webhook"):
        DiscordNotifier(webhook)


def settings_for(tmp_path: Path, **values: Any) -> Settings:
    return Settings(timezone="Asia/Kolkata", data_dir=tmp_path, _env_file=None, **values)


def test_registry_builds_no_notifier_by_default(tmp_path: Path) -> None:
    # Arrange
    settings = settings_for(tmp_path)

    # Act
    notifier = build_notifier(settings)

    # Assert
    assert isinstance(notifier, NullNotifier)


def test_registry_builds_telegram(tmp_path: Path) -> None:
    # Arrange
    settings = settings_for(
        tmp_path,
        notify_channel="telegram",
        telegram_bot_token=SecretStr(BOT_TOKEN),
        telegram_chat_id="42",
    )

    # Act
    notifier = build_notifier(settings)

    # Assert
    assert isinstance(notifier, TelegramNotifier)


def test_registry_builds_discord(tmp_path: Path) -> None:
    # Arrange
    settings = settings_for(
        tmp_path, notify_channel="discord", discord_webhook_url=SecretStr(WEBHOOK)
    )

    # Act
    notifier = build_notifier(settings)

    # Assert
    assert isinstance(notifier, DiscordNotifier)
