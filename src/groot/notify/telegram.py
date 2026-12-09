"""Telegram: messages from your own bot to your own chat.

The bot sends to one chat id, set in your settings, and never reads updates,
so nobody else can make it say anything. Bot chats are not end-to-end
encrypted: Telegram's servers see the text.
"""

import httpx2

from groot.errors import NotifyError
from groot.notify.base import Notifier

API_URL = "https://api.telegram.org"


class TelegramNotifier(Notifier):
    name = "telegram"
    body_limit = 3500  # Telegram allows 4096 characters per message

    def __init__(
        self,
        bot_token: str,
        chat_id: str,
        *,
        transport: httpx2.AsyncBaseTransport | None = None,
    ) -> None:
        if not bot_token or not chat_id:
            raise NotifyError("set GROOT_TELEGRAM_BOT_TOKEN and GROOT_TELEGRAM_CHAT_ID")
        self._url = f"{API_URL}/bot{bot_token}/sendMessage"
        self._chat_id = chat_id
        self._transport = transport

    async def _deliver(self, title: str, body: str) -> None:
        payload = {
            "chat_id": self._chat_id,
            "text": f"{title}\n\n{body}",  # plain text: no parse_mode, so nothing renders
            "link_preview_options": {"is_disabled": True},
        }
        try:
            async with httpx2.AsyncClient(timeout=20.0, transport=self._transport) as http:
                response = await http.post(self._url, json=payload)
        except httpx2.HTTPError:
            # The URL holds the bot token, so the exception text is not repeated.
            raise NotifyError("could not reach Telegram") from None
        if response.is_error:
            raise NotifyError(f"Telegram refused the message ({response.status_code})")
