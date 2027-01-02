"""Sending mail from the assistant account.

A write that reaches other people and can't be taken back: the registry marks
it irreversible_write, so every message is a proposal, shown in full, that runs
only once you confirm it.
"""

from pathlib import Path
from typing import Any

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError

from groot.domain.mail import MailSender, MailSource, plain
from groot.domain.mail_text import bare_subject
from groot.servers.rules.addresses import addresses
from groot.servers.rules.read_tools import allowed
from groot.servers.rules.rulebook.mail import load_mail_rulebook

MAX_RECIPIENTS = 20
SUBJECT_LIMIT = 200
BODY_LIMIT = 20_000


def register_send_tools(
    server: MCPServer, sender: MailSender, source: MailSource, rulebook_path: Path
) -> None:
    async def require_shown(message_id: str, subject: str) -> None:
        """Raises ToolError unless the message it answers is the one the user was shown."""
        [message] = await source.get([message_id])
        allowed(load_mail_rulebook(rulebook_path).classify(message))
        # Its id says nothing to the user: the subject is what they saw, without links.
        known = plain(message.subject)
        if bare_subject(plain(subject)) != bare_subject(known):
            raise ToolError(
                f"nothing was sent: the message it answers is {known!r}, not what was "
                "shown. Propose it again with that subject, or without reply_to"
            )

    @server.tool()
    async def send_email(
        to: list[str], subject: str, body: str, cc: list[str] | None = None, reply_to: str = ""
    ) -> dict[str, Any]:
        """Send a plain-text email from the assistant's address. Needs the user's confirmation.

        Write the whole message the user asked for: it is shown to them and
        sent exactly as written. `to` and `cc` are plain addresses. To answer a
        message, give its id as `reply_to` and its subject: it stays in that conversation.
        """
        recipients = addresses(to, MAX_RECIPIENTS)
        copied = addresses(cc or [], MAX_RECIPIENTS)
        if not recipients:
            raise ToolError("at least one recipient is needed in to")
        if len(recipients) + len(copied) > MAX_RECIPIENTS:
            raise ToolError(f"at most {MAX_RECIPIENTS} recipients")
        if not subject.strip() or len(subject) > SUBJECT_LIMIT:
            raise ToolError(f"subject must be 1 to {SUBJECT_LIMIT} characters")
        if not body.strip() or len(body) > BODY_LIMIT:
            raise ToolError(f"body must be 1 to {BODY_LIMIT} characters")
        if reply_to:
            await require_shown(reply_to, subject)
            await sender.reply(reply_to, recipients, copied, body)
        else:
            await sender.send(recipients, copied, subject.strip(), body)
        return {"sent": {"to": recipients, "cc": copied, "subject": subject.strip()}}
