"""Notifiers: the one outbound path, to one fixed recipient you configure.

The model never gets a notifier as a tool. Jobs call it with finished text,
which is stripped of links first so no client fetches a preview.
"""

from abc import ABC, abstractmethod

from groot.domain.text import strip_links, truncate

BODY_LIMIT = 3500


class Notifier(ABC):
    name: str

    async def send(self, title: str, body: str) -> None:
        await self._deliver(
            truncate(strip_links(title), 120), truncate(strip_links(body), BODY_LIMIT)
        )

    @property
    def enabled(self) -> bool:
        return True

    @abstractmethod
    async def _deliver(self, title: str, body: str) -> None: ...


class NullNotifier(Notifier):
    """No channel configured: jobs still run and are recorded as not sent."""

    name = "none"

    @property
    def enabled(self) -> bool:
        return False

    async def _deliver(self, title: str, body: str) -> None:
        return None
