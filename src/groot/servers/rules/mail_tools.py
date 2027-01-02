"""Mail tools: the user's mail, filtered through your rulebook.

`mail_digest` is what the model sees, a line for each message. `mail_scan` and `mail_lookup` are for
Groot's own jobs (briefings, alerts, the labelling eval) and are registered as
internal tools, so the model never gets them.
"""

import re
from collections import Counter
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError

from groot.domain.mail import MailSource, TriagedMail, Verdict
from groot.servers.rules.rulebook.mail import load_mail_rulebook
from groot.servers.timeutil import parse_local

MAX_LOOKBACK = timedelta(days=14)
# What looks for something may look this far back.
MAX_SEARCH_BACK = timedelta(days=366)
MAX_MESSAGES = 50
MAX_LOOKUP = 100
QUERY_CHARS = 200

DIGEST = """\
List the user's Gmail since a local date-time, newest first, after their rulebook.

This is Groot's Gmail access: use it whenever they ask to read, check or
find mail ("my latest email", "did Sam write back", "what came in
that matters since this morning"), however they name it (Gmail, inbox,
the Gmail MCP). Each message has its sender, subject and a short preview{more}
`since` is a local ISO 8601 date-time with no offset: two days ago for the
latest mail, never more than 14. To look for something, give `query` and a
`since` up to a year ago: words in the message, or Gmail's from:, subject: and
has:attachment. It lists the newest message of each conversation found.
Each message has a verdict: "surface" and "alert" always matter to the
user; "judge" means you decide whether it matters. Messages the rulebook
drops are not included, only counted.
"""
WHOLE = ": read_mail opens the whole of it."
PREVIEW_ONLY = ",\nnever the full text: if the answer isn't in the preview, say so."
# What groups words in Gmail's search.
_GROUPING = re.compile(r"[(){}]")


def register_mail_tools(
    server: MCPServer, source: MailSource, rulebook_path: Path, tz: ZoneInfo, *, whole: bool
) -> None:
    """`whole`: whether there is a way to read more of a message than its preview."""

    async def triaged_since(since: str, query: str = "") -> list[TriagedMail]:
        moment = parse_local(since, tz)
        back = datetime.now(tz) - moment
        if not query and back > MAX_LOOKBACK:
            raise ToolError("since may be at most 14 days ago, or a year with a query")
        if back > MAX_SEARCH_BACK:
            raise ToolError("since may be at most a year ago")
        messages = await source.search(moment, MAX_MESSAGES, query)
        return load_mail_rulebook(rulebook_path).classify_all(messages)

    @server.tool(description=DIGEST.format(more=WHOLE if whole else PREVIEW_ONLY))
    async def mail_digest(since: str, query: str = "") -> dict[str, Any]:
        triaged = await triaged_since(since, _plain(query))
        kept = [t for t in triaged if t.verdict is not Verdict.IGNORE]
        hidden = Counter(t.rule or "rule" for t in triaged if t.verdict is Verdict.IGNORE)
        response: dict[str, Any] = {"messages": [t.for_model() for t in kept]}
        if hidden:
            response["hidden_by_rules"] = dict(hidden)
        return response

    @server.tool()
    async def mail_scan(since: str) -> dict[str, Any]:
        """Internal: every forwarded message since a time, with verdict and rule."""
        return {"messages": [_internal(t) for t in await triaged_since(since)]}

    @server.tool()
    async def mail_lookup(message_ids: list[str]) -> dict[str, Any]:
        """Internal: specific messages by id, with verdict and rule."""
        if len(message_ids) > MAX_LOOKUP:
            raise ToolError(f"at most {MAX_LOOKUP} ids per call")
        rulebook = load_mail_rulebook(rulebook_path)
        messages = await source.get(message_ids)
        return {"messages": [_internal(t) for t in rulebook.classify_all(messages)]}


def _plain(query: str) -> str:
    """The query without what could break out of it: brackets and a quote left open."""
    query = _GROUPING.sub(" ", query)
    if query.count('"') % 2:
        query = query.replace('"', " ")
    query = " ".join(query.split())
    if len(query) > QUERY_CHARS:
        raise ToolError(f"a query may be at most {QUERY_CHARS} characters")
    return query


def _internal(triaged: TriagedMail) -> dict[str, Any]:
    return {**triaged.for_model(), "rule": triaged.rule}
