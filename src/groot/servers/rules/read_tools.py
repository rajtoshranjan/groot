"""Reading one message whole: its text, the conversation it belongs to, or what is in a
file that came with it.

`mail_digest` says which messages there are, in a line each. This opens the one an answer
needs, and only if the rulebook lets it through. What the sender hid, links and codes to
sign in with are left out, and a long text comes a page at a time.
"""

import asyncio
from collections import Counter
from pathlib import Path
from typing import Annotated, Any

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from pydantic import Field

from groot.domain.mail import MailSource, TriagedMail, Verdict, WholeMail
from groot.domain.mail_text import readable, without_trail
from groot.domain.text import page_of, truncate
from groot.servers.documents import text_in
from groot.servers.rules.rulebook.mail import load_mail_rulebook

# About 3,000 tokens: most messages are far shorter, and a contract is a few pages.
PAGE_CHARS = 12_000
# Of one message among others. Its own id gives all of it.
MESSAGE_CHARS = 4_000
# What is cleaned up at all. Nobody writes this much; a file made to keep Groot busy might.
TEXT_CHARS = 400_000
FILE_BYTES = 20_000_000
# Reading a file that takes longer is given up.
FILE_SECONDS = 30
EARLIER = "[earlier messages, quoted]"

MailId = Annotated[str, Field(pattern=r"^[\w-]{1,200}$")]


def register_read_tools(server: MCPServer, source: MailSource, rulebook_path: Path) -> None:
    @server.tool()
    async def read_mail(
        id: MailId, thread: bool = False, attachment: str = "", page: int = 1
    ) -> dict[str, Any]:
        """Read one of the user's messages whole, by its id from mail_digest.

        Use it when the preview doesn't hold the answer, or they ask for the message
        itself. `thread` gives the conversation instead, oldest first. `attachment`, one
        of the names it lists, gives the text in that file. `page` goes on in a long one.
        Nothing is marked as read.
        """
        message = await source.read(id)
        allowed(load_mail_rulebook(rulebook_path).classify(message))
        if attachment:
            name, text = await in_file(message, attachment)
            return {"id": id, "attachment": name, **_page(text, page)}
        if thread:
            return await conversation(message, page)
        shown = _page(_whole(message), page)
        if page > 1:
            return {"id": id, **shown}
        return message.heading() | shown | _files(message)

    async def in_file(message: WholeMail, wanted: str) -> tuple[str, str]:
        files = message.files()
        names = [n for n in files if n.casefold() == wanted.strip().casefold()]
        names = names or [n for n in files if wanted.strip().casefold() in n.casefold()]
        if len(names) != 1:
            have = f"it has {', '.join(files)}" if files else "it has none"
            raise ToolError(f"no attachment called {wanted!r} on that message: {have}")
        name = names[0]
        try:
            async with asyncio.timeout(FILE_SECONDS):
                data = await source.attachment(message, files[name], FILE_BYTES)
                # By the name it was sent with: the one it is shown by may be cut or numbered.
                text = await asyncio.to_thread(text_in, data, files[name].name, TEXT_CHARS)
        except TimeoutError as exc:
            raise ToolError(f"reading {name} took too long") from exc
        return name, await asyncio.to_thread(readable, text)

    async def conversation(message: WholeMail, page: int) -> dict[str, Any]:
        rulebook = load_mail_rulebook(rulebook_path)
        triaged = rulebook.classify_all(await source.conversation(message))
        kept = [m for m, t in _with_mail(triaged) if t.verdict is not Verdict.IGNORE]
        shown = [_in_conversation(m, first=at == 0) for at, m in enumerate(kept)]
        pages = _packed(shown)
        response: dict[str, Any] = {"messages": pages[_within(page, len(pages)) - 1]}
        if len(pages) > 1:
            response |= {"page": page, "pages": len(pages)}
        hidden = Counter(t.rule or "rule" for t in triaged if t.verdict is Verdict.IGNORE)
        return response | ({"hidden_by_rules": dict(hidden)} if hidden else {})


def allowed(triaged: TriagedMail) -> None:
    """Raises ToolError for a message the rules keep from the model."""
    if triaged.verdict is not Verdict.IGNORE:
        return
    if triaged.rule == "sensitive":
        raise ToolError("that message is about a code or a password, which Groot never reads")
    raise ToolError(f"the user's own mail rule {triaged.rule!r} keeps that message from Groot")


def _with_mail(triaged: list[TriagedMail]) -> list[tuple[WholeMail, TriagedMail]]:
    return [(t.message, t) for t in triaged if isinstance(t.message, WholeMail)]


def _whole(message: WholeMail) -> str:
    """Its text, with what it quotes from earlier ones told apart."""
    text = readable(message.body[:TEXT_CHARS])
    own = without_trail(text, message.subject)
    earlier = text[len(own) :].strip()
    return f"{own}\n\n{EARLIER}\n{earlier}" if earlier else text


def _in_conversation(message: WholeMail, *, first: bool) -> dict[str, Any]:
    text = readable(message.body[:TEXT_CHARS])
    # What a later one quotes is in those before it. The first has nothing before it here.
    text = text if first else without_trail(text, message.subject)
    cut = {"cut": True} if len(text) > MESSAGE_CHARS else {}
    return message.heading() | {"text": truncate(text, MESSAGE_CHARS)} | cut | _files(message)


def _files(message: WholeMail) -> dict[str, Any]:
    files = list(message.files())
    return {"attachments": files} if files else {}


def _page(text: str, page: int) -> dict[str, Any]:
    part, pages = page_of(text, page, PAGE_CHARS)
    _within(page, pages)
    return {"text": part} | ({"page": page, "pages": pages} if pages > 1 else {})


def _within(page: int, pages: int) -> int:
    if not 1 <= page <= pages:
        raise ToolError(f"there is no page {page}: it has {pages}")
    return page


def _packed(messages: list[dict[str, Any]]) -> list[list[dict[str, Any]]]:
    """The messages over as many pages as they need, none of them split."""
    pages: list[list[dict[str, Any]]] = [[]]
    size = 0
    for message in messages:
        length = len(message["text"])
        if pages[-1] and size + length > PAGE_CHARS:
            pages.append([])
            size = 0
        pages[-1].append(message)
        size += length
    return pages
