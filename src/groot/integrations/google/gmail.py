"""Gmail through Google's official Gmail MCP server, read-only.

The assistant account receives only mail your Gmail filters forward to it.
"""

from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo

from groot.domain.mail import MailMessage
from groot.integrations.google.mcp import GoogleMCP

MAX_PAGE = 50


class GmailSource:
    def __init__(self, mcp: GoogleMCP, tz: ZoneInfo) -> None:
        self._mcp = mcp
        self._tz = tz

    async def search(self, since: datetime, limit: int) -> list[MailMessage]:
        async with self._mcp.session() as session:
            page = await session.call(
                "search_threads",
                {
                    "query": f"in:inbox after:{int(since.timestamp())}",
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
                    await session.call(
                        "get_message", {"messageId": mid, "messageFormat": "METADATA_ONLY"}
                    ),
                    self._tz,
                )
                for mid in message_ids
            ]


def parse_message(raw: dict[str, Any], tz: ZoneInfo) -> MailMessage:
    """Map one Gmail message to MailMessage. Bodies and links are never kept."""
    sender = raw.get("sender", "")
    names = {
        entry.get("emailAddress"): entry.get("displayName")
        for entry in raw.get("addressDisplayNames", [])
    }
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
