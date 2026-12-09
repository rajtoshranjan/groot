"""Notifiers: the one outbound path, to one fixed recipient you configure.

The model never gets a notifier as a tool. Jobs call it with finished text,
which is stripped of links first, and channels turn previews off as well.
"""

from abc import ABC, abstractmethod
from typing import ClassVar

from groot.domain.text import strip_links, truncate

TITLE_LIMIT = 120


class Notifier(ABC):
    name: str
    # Leaves room for the title within the channel's own message limit.
    body_limit: ClassVar[int] = 3500

    async def send(self, title: str, body: str) -> None:
        await self._deliver(
            truncate(strip_links(title), TITLE_LIMIT),
            truncate(strip_links(body), self.body_limit),
        )

    async def announce(self, text: str) -> None:
        """Say a short message aloud, where the channel can (a reminder on a Mac).

        Channels that cannot speak do nothing: the message was already sent.
        """
        await self._speak(truncate(strip_links(text), self.body_limit))

    @property
    def enabled(self) -> bool:
        return True

    @abstractmethod
    async def _deliver(self, title: str, body: str) -> None: ...

    async def _speak(self, text: str) -> None:
        return None


class NullNotifier(Notifier):
    """No channel configured: jobs still run and are recorded as not sent."""

    name = "none"

    @property
    def enabled(self) -> bool:
        return False

    async def _deliver(self, title: str, body: str) -> None:
        return None
