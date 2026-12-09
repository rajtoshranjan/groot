"""Notifier registry: a new channel is a new Notifier plus one branch here."""

from groot.config import Settings
from groot.notify.base import Notifier, NullNotifier
from groot.notify.ntfy import NtfyNotifier


def build_notifier(settings: Settings) -> Notifier:
    if settings.notify_channel == "ntfy":
        return NtfyNotifier(
            settings.ntfy_url, settings.ntfy_topic, settings.ntfy_token.get_secret_value()
        )
    return NullNotifier()
