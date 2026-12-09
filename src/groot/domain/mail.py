"""The mail data the rules layer works with.

Narrow on purpose: no bodies, attachments or links. The snippet is the only
free text, and it is truncated and stripped of links before the model sees it.
"""

from datetime import datetime
from enum import StrEnum
from typing import Any, Protocol

from pydantic import BaseModel

from groot.domain.text import strip_links, truncate

SNIPPET_LIMIT = 280


class Verdict(StrEnum):
    IGNORE = "ignore"  # dropped by a rule; never reaches the model
    JUDGE = "judge"  # no rule matched; the model decides
    SURFACE = "surface"  # a rule says it always matters
    ALERT = "alert"  # surface, and notify right away (Phase 4)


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


class TriagedMail(BaseModel):
    """A message with the rulebook's verdict attached."""

    message: MailMessage
    verdict: Verdict
    rule: str | None = None

    def for_model(self) -> dict[str, Any]:
        msg = self.message
        return {
            "id": msg.id,
            "from": msg.sender_label(),
            "subject": strip_links(msg.subject),
            "received": f"{msg.received_at:%a %d %b %H:%M}",
            "snippet": truncate(strip_links(msg.snippet), SNIPPET_LIMIT),
            "verdict": self.verdict.value,
        }


class MailSource(Protocol):
    async def search(self, since: datetime, limit: int) -> list[MailMessage]: ...

    async def get(self, message_ids: list[str]) -> list[MailMessage]: ...
