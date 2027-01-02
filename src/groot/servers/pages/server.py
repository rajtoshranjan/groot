"""Reading what is at a web address: a page, a document, a video's transcript.

It only reads. Which address may be opened is not decided here but in the agent loop, by
the registry's `addresses`: once other people's text has been read, one that nobody named
waits for the user's yes, so nothing of theirs can leave inside it.
"""

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError

from groot.domain.text import page_of, passages
from groot.servers.pages.reader import Page, PageReader
from groot.servers.refusals import AskingServer

# About 3,000 tokens: most articles are one or two of these.
PAGE_CHARS = 12_000


def build_server(reader: PageReader) -> MCPServer:
    server = AskingServer("pages", instructions="What web pages and documents say.")

    @server.tool()
    async def read_page(url: str, page: int = 1, find: str = "", links: bool = False) -> str:
        """Read a web page or document by its address: an article, docs, a PDF or Office
        file, a GitHub repository or file, a YouTube video's transcript.

        Use it for a link the user gives, to check what a search result really says, and
        for a page you know the address of. Not when they want to see it on their screen.
        `page` goes on in a long one. `find` gives only the passages with those words.
        `links` adds where its links lead, to go on from there.
        It can't sign in, fill a form or run a page's scripts.
        """
        found = await reader.open(url)
        text = found.linked if links else found.text
        said = [*found.about]
        if find.strip():
            text = passages(text, find)
            if not text:
                raise ToolError(f"nothing on that page has the words {find!r}")
            said.append(f"Only the passages with “{find.strip()}”")
        part, pages = page_of(text, page, PAGE_CHARS)
        if not 1 <= page <= pages:
            raise ToolError(f"there is no page {page}: it has {pages}")
        if pages > 1:
            said.append(f"Page {page} of {pages}")
        return "\n".join([*_head(found), *said, "", part]).strip()

    return server


def _head(page: Page) -> list[str]:
    return [line for line in (page.title, page.url) if line]
