"""Notifier registry: a new channel is a new Notifier plus one branch here."""

from groot.config import Settings
from groot.notify.base import Notifier, NullNotifier
from groot.notify.discord import DiscordNotifier
from groot.notify.macos import MacNotifier
from groot.notify.telegram import TelegramNotifier


def build_notifier(settings: Settings) -> Notifier:
    match settings.notify_channel:
        case "macos":
            return MacNotifier(voice=settings.voice_tts_voice)
        case "telegram":
            return TelegramNotifier(
                settings.telegram_bot_token.get_secret_value(), settings.telegram_chat_id
            )
        case "discord":
            return DiscordNotifier(settings.discord_webhook_url.get_secret_value())
        case "none":
            return NullNotifier()
