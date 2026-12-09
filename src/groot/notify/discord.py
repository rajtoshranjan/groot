"""Discord: messages to one channel through a webhook.

Make a private server with one channel and a webhook on it. The webhook URL is
a secret: anyone holding it can post to that channel. Discord's servers see the
text.
"""

import httpx2

from groot.errors import NotifyError
from groot.notify.base import Notifier

WEBHOOK_PREFIXES = ("https://discord.com/api/webhooks/", "https://discordapp.com/api/webhooks/")
SUPPRESS_EMBEDS = 1 << 2  # no link previews


class DiscordNotifier(Notifier):
    name = "discord"
    body_limit = 1800  # Discord allows 2000 characters per message

    def __init__(
        self, webhook_url: str, *, transport: httpx2.AsyncBaseTransport | None = None
    ) -> None:
        if not webhook_url.startswith(WEBHOOK_PREFIXES):
            raise NotifyError("set GROOT_DISCORD_WEBHOOK_URL to a Discord webhook URL")
        self._url = webhook_url
        self._transport = transport

    async def _deliver(self, title: str, body: str) -> None:
        payload = {
            "content": f"**{title}**\n{body}",
            "flags": SUPPRESS_EMBEDS,
            "allowed_mentions": {"parse": []},  # never ping anyone
        }
        try:
            async with httpx2.AsyncClient(timeout=20.0, transport=self._transport) as http:
                response = await http.post(self._url, json=payload)
        except httpx2.HTTPError:
            # The URL is the secret, so the exception text is not repeated.
            raise NotifyError("could not reach Discord") from None
        if response.is_error:
            raise NotifyError(f"Discord refused the message ({response.status_code})")
