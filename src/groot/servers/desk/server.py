"""The desk server: text for the client to type into the field the user had focused.

The tool only cleans the text and hands it back; the loop passes it to the
client (the macOS helper), which types it and never submits or presses a key.
The registry gives it the `local_input` level, offered only to clients that
can fill.
"""

import re

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError

from groot.domain.text import strip_links

FILL_LIMIT = 4000
# Control characters other than newline; a tab becomes a space first.
_CONTROL = re.compile(r"[\x00-\x09\x0b-\x1f\x7f]")


def build_server() -> MCPServer:
    server = MCPServer("desk", instructions="Typing into the user's focused field.")

    @server.tool()
    def fill_field(text: str) -> dict[str, str]:
        """Type `text` into the field the user had focused when they asked. Never submits.

        Use when the user asks you to fill, type or write something "here" or
        "in this box". `text` is exactly what should appear in the field. One
        fill per answer.
        """
        return {"fill": clean_fill(text)}

    return server


def clean_fill(text: str) -> str:
    kept = [_CONTROL.sub("", strip_links(line.replace("\t", " "))) for line in text.splitlines()]
    clean = "\n".join(kept).strip()
    if not clean:
        raise ToolError("text must not be empty")
    if len(clean) > FILL_LIMIT:
        raise ToolError(f"a fill may be at most {FILL_LIMIT} characters")
    return clean
