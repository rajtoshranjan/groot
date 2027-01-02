"""The mail data the rules layer works with.

Narrow on purpose. Listing mail and sorting it takes only a `MailMessage`: no body, no
attachment, no link, and a snippet that is cut short. A `WholeMail` is fetched for the one
message the user wants to read, and goes on only as far as the rulebook lets it. Links and
codes to sign in with are taken out of everything before the model sees it.
"""

from datetime import datetime
from enum import StrEnum
from typing import Any, Protocol

from pydantic import BaseModel

from groot.domain.mail_text import hide_codes
from groot.domain.text import strip_links, truncate, visible

SNIPPET_LIMIT = 280
NAME_LIMIT = 120
# An invitation to a whole company names everybody.
PEOPLE_LIMIT = 20


class Verdict(StrEnum):
    IGNORE = "ignore"  # dropped by a rule; never reaches the model
    JUDGE = "judge"  # no rule matched; the model decides
    SURFACE = "surface"  # a rule says it always matters
    ALERT = "alert"  # surface, and notify right away


class MailMessage(BaseModel):
    id: str
    thread_id: str = ""
    sender: str
    sender_name: str | None = None
    subject: str = ""
    snippet: str = ""
    received_at: datetime
    labels: list[str] = []

    def sender_label(self) -> str:
        return f"{self.sender_name} <{self.sender}>" if self.sender_name else self.sender

    def heading(self) -> dict[str, Any]:
        received = self.received_at
        # "Tue 09 Dec" of which year, once it isn't this one.
        this_year = received.year == datetime.now(received.tzinfo).year
        return {
            "id": self.id,
            "from": plain(self.sender_label()),
            "subject": plain(self.subject),
            "received": f"{received:%a %d %b %H:%M}" if this_year else f"{received:%d %b %Y %H:%M}",
        }


class Attachment(BaseModel):
    """A file that came with a message: where in it, and what it is called."""

    part: str
    name: str


class WholeMail(MailMessage):
    """A message as whoever opens it sees it."""

    to: list[str] = []
    cc: list[str] = []
    body: str = ""
    attachments: list[Attachment] = []

    def heading(self) -> dict[str, Any]:
        heading = super().heading() | {"to": _people(self.to), "cc": _people(self.cc)}
        return {key: value for key, value in heading.items() if value != []}

    def files(self) -> dict[str, Attachment]:
        """Its attachments by a name that tells each from the others."""
        named: dict[str, Attachment] = {}
        for attachment in self.attachments:
            name = truncate(" ".join(plain(attachment.name).split()), NAME_LIMIT) or "unnamed"
            again = sum(one == name or one.startswith(f"{name} (") for one in named)
            named[f"{name} ({again + 1})" if name in named else name] = attachment
        return named


def plain(line: str) -> str:
    """A line someone else wrote, such as a subject, fit to show."""
    return hide_codes(strip_links(visible(line)))


def _people(addresses: list[str]) -> list[str]:
    shown = [plain(address) for address in addresses[:PEOPLE_LIMIT]]
    left = len(addresses) - len(shown)
    return [*shown, f"and {left} more"] if left else shown


class TriagedMail(BaseModel):
    """A message with the rulebook's verdict attached."""

    message: MailMessage
    verdict: Verdict
    rule: str | None = None

    def for_model(self) -> dict[str, Any]:
        return self.message.heading() | {
            "snippet": truncate(plain(self.message.snippet), SNIPPET_LIMIT),
            "verdict": self.verdict.value,
        }


class MailSource(Protocol):
    async def search(self, since: datetime, limit: int, query: str = "") -> list[MailMessage]:
        """The newest message of each conversation that `query` finds, newest first."""
        ...

    async def get(self, message_ids: list[str]) -> list[MailMessage]: ...

    async def read(self, message_id: str) -> WholeMail: ...

    async def conversation(self, message: WholeMail) -> list[WholeMail]:
        """Every message of the one it belongs to, oldest first."""
        ...

    async def attachment(self, message: WholeMail, attachment: Attachment, limit: int) -> bytes:
        """Raises ToolError when it is over `limit` bytes."""
        ...


class MailSender(Protocol):
    """Sends plain-text mail from the assistant account, after you confirm it."""

    async def send(self, to: list[str], cc: list[str], subject: str, body: str) -> None: ...

    async def reply(self, message_id: str, to: list[str], cc: list[str], body: str) -> None:
        """The same as an answer, in the conversation of that message."""
        ...
