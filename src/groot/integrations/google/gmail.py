"""Gmail through Google's official Gmail MCP server.

The assistant account receives only mail your Gmail filters forward to it, and
sends only messages you confirmed, from its own address. Nothing here changes a
message: reading one doesn't even mark it as read.
"""

import base64
import binascii
from collections.abc import Iterator
from datetime import datetime
from typing import Any
from urllib.parse import quote
from zoneinfo import ZoneInfo

import httpx2

from groot.domain.mail import Attachment, MailMessage, WholeMail
from groot.domain.text import strip_links, truncate
from groot.errors import ToolError
from groot.integrations.google.mcp import GoogleMCP
from groot.integrations.google.oauth import GoogleTokenStore

MAX_PAGE = 50
# The official server names a message's files but doesn't give them out. Gmail's own API
# does, with the same read-only sign-in.
API = "https://gmail.googleapis.com/gmail/v1/users/me/messages"
FILE_SECONDS = 60.0
# What is in a conversation, but not anything somebody wrote to the user.
_NOT_MAIL = frozenset({"DRAFT", "TRASH", "SPAM"})


class GmailSource:
    def __init__(self, mcp: GoogleMCP, files: "GmailFiles", tz: ZoneInfo) -> None:
        self._mcp = mcp
        self._files = files
        self._tz = tz

    async def search(self, since: datetime, limit: int, query: str = "") -> list[MailMessage]:
        within = f"in:inbox after:{int(since.timestamp())}"
        async with self._mcp.session() as session:
            page = await session.call(
                "search_threads",
                {
                    # In brackets, so an OR in it can't lead out of the inbox.
                    "query": f"{within} ({query})" if query else within,
                    "view": "THREAD_VIEW_SUMMARY",  # newest message per thread
                    "pageSize": min(limit, MAX_PAGE),
                },
            )
        messages = [
            parse_message(thread["messages"][-1], self._tz)
            for thread in page.get("threads", [])
            if thread.get("messages")
        ]
        return [m for m in messages if m.received_at >= since]

    async def get(self, message_ids: list[str]) -> list[MailMessage]:
        async with self._mcp.session() as session:
            return [
                parse_message(
                    # Less would come without its subject, which the rules go by.
                    await session.call(
                        "get_message", {"messageId": mid, "messageFormat": "MINIMAL"}
                    ),
                    self._tz,
                )
                for mid in message_ids
            ]

    async def read(self, message_id: str) -> WholeMail:
        async with self._mcp.session() as session:
            raw = await session.call(
                "get_message", {"messageId": message_id, "messageFormat": "PLAIN_TEXT"}
            )
        return parse_whole(raw, self._tz)

    async def conversation(self, message: WholeMail) -> list[WholeMail]:
        if not message.thread_id:
            return [message]
        async with self._mcp.session() as session:
            thread = await session.call(
                "get_thread", {"threadId": message.thread_id, "messageFormat": "PLAIN_TEXT"}
            )
        messages = [parse_whole(raw, self._tz) for raw in thread.get("messages", [])]
        kept = [m for m in messages if not _NOT_MAIL.intersection(m.labels)]
        return sorted(kept, key=lambda m: m.received_at) or [message]

    async def attachment(self, message: WholeMail, attachment: Attachment, limit: int) -> bytes:
        return await self._files.read(message.id, attachment, limit)


class GmailFiles:
    """The files that came with a message, from Gmail's API."""

    def __init__(
        self, tokens: GoogleTokenStore, *, transport: httpx2.AsyncBaseTransport | None = None
    ) -> None:
        self._tokens = tokens
        self._transport = transport

    async def read(self, message_id: str, attachment: Attachment, limit: int) -> bytes:
        message = f"{API}/{quote(message_id, safe='')}"
        try:
            headers = {"Authorization": f"Bearer {await self._tokens.access_token()}"}
            async with httpx2.AsyncClient(
                transport=self._transport, headers=headers, timeout=FILE_SECONDS
            ) as http:
                whole = await self._get(http, f"{message}?format=full")
                body = _part(whole.get("payload", {}), attachment).get("body", {})
                if int(body.get("size", 0)) > limit:
                    raise ToolError(f"it is over {limit // 1_000_000} MB")
                # A small one comes along with the message.
                if "data" not in body:
                    file = quote(str(body.get("attachmentId", "")), safe="")
                    body = await self._get(http, f"{message}/attachments/{file}")
        except httpx2.HTTPError as exc:
            raise ToolError("Gmail can't be reached right now") from exc
        try:
            return base64.urlsafe_b64decode(_padded(str(body.get("data", ""))))
        except binascii.Error as exc:
            raise ToolError("Gmail gave a file that can't be read") from exc

    async def _get(self, http: httpx2.AsyncClient, url: str) -> dict[str, Any]:
        response = await http.get(url)
        try:
            answer = response.json()
        except ValueError:
            answer = None
        if response.is_success and isinstance(answer, dict):
            return answer
        error = answer.get("error") if isinstance(answer, dict) else None
        said = error.get("message", "") if isinstance(error, dict) else ""
        raise ToolError(f"Gmail: {truncate(strip_links(said), 200) or response.status_code}")


def _part(payload: dict[str, Any], attachment: Attachment) -> dict[str, Any]:
    """Where the file is in the message."""
    called = [p for p in _parts(payload) if p.get("filename") == attachment.name]
    for part in called:
        if part.get("partId", "") == attachment.part:
            return part
    if len(called) == 1:
        return called[0]
    raise ToolError("Gmail doesn't have that file any more")


def _parts(part: dict[str, Any]) -> Iterator[dict[str, Any]]:
    yield part
    for inner in part.get("parts", []):
        yield from _parts(inner)


def _padded(data: str) -> str:
    return data + "=" * (-len(data) % 4)


class GmailSender:
    def __init__(self, mcp: GoogleMCP) -> None:
        self._mcp = mcp

    async def send(self, to: list[str], cc: list[str], subject: str, body: str) -> None:
        arguments: dict[str, Any] = {
            "to": to,
            "subject": subject,
            "body": body,
            "includeSignature": False,
        }
        if cc:
            arguments["cc"] = cc
        async with self._mcp.session() as session:
            await session.call("send_message", arguments)

    async def reply(self, message_id: str, to: list[str], cc: list[str], body: str) -> None:
        # Gmail gives it the subject of that conversation. `to` takes the place of whoever it
        # would answer by itself, so it reaches exactly who the user was shown.
        arguments: dict[str, Any] = {
            "messageId": message_id,
            "to": to,
            "body": body,
            "replyAll": False,
            "includeSignature": False,
        }
        if cc:
            arguments["cc"] = cc
        async with self._mcp.session() as session:
            await session.call("reply", arguments)


def parse_message(raw: dict[str, Any], tz: ZoneInfo) -> MailMessage:
    """Map one Gmail message to MailMessage. Bodies and links are never kept."""
    sender = raw.get("sender", "")
    names = _names(raw)
    received = datetime.fromisoformat(raw["date"].replace("Z", "+00:00")).astimezone(tz)
    return MailMessage(
        id=raw["id"],
        thread_id=raw.get("threadId", ""),
        sender=sender,
        sender_name=names.get(sender) or None,
        subject=raw.get("subject", ""),
        snippet=raw.get("snippet", ""),
        received_at=received,
        labels=raw.get("labelIds", []),
    )


def parse_whole(raw: dict[str, Any], tz: ZoneInfo) -> WholeMail:
    """The same with its text, who else it went to and which files came with it."""
    names = _names(raw)

    def people(addresses: list[str]) -> list[str]:
        return [f"{names[a]} <{a}>" if names.get(a) else a for a in addresses]

    return WholeMail(
        **parse_message(raw, tz).model_dump(),
        to=people(raw.get("toRecipients", [])),
        cc=people(raw.get("ccRecipients", [])),
        body=raw.get("plaintextBody", ""),
        attachments=[
            Attachment(part=file.get("partId", ""), name=file.get("filename", ""))
            for file in raw.get("attachments", [])
        ],
    )


def _names(raw: dict[str, Any]) -> dict[str, str]:
    return {
        entry.get("emailAddress", ""): entry.get("displayName", "")
        for entry in raw.get("addressDisplayNames", [])
    }
