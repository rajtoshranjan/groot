"""ntfy (https://ntfy.sh): push notifications to your phone over plain HTTP.

Self-host it on the always-on box behind Tailscale, or use a reserved topic
with an access token on ntfy.sh. Never use an open public topic: anyone who
guesses its name can read your briefings.
"""

import httpx2

from groot.errors import NotifyError
from groot.notify.base import Notifier


class NtfyNotifier(Notifier):
    name = "ntfy"

    def __init__(self, base_url: str, topic: str, token: str) -> None:
        if not topic:
            raise NotifyError("set GROOT_NTFY_TOPIC to use ntfy")
        self._url = f"{base_url.rstrip('/')}/{topic}"
        self._token = token

    async def _deliver(self, title: str, body: str) -> None:
        headers = {"Title": title, "Markdown": "no"}
        if self._token:
            headers["Authorization"] = f"Bearer {self._token}"
        try:
            async with httpx2.AsyncClient(timeout=20.0) as http:
                response = await http.post(self._url, content=body.encode(), headers=headers)
        except httpx2.HTTPError as exc:
            raise NotifyError(f"could not reach ntfy: {exc}") from exc
        if response.is_error:
            raise NotifyError(f"ntfy refused the message ({response.status_code})")
