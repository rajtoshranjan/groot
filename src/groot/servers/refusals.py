"""How a refusal leaves one of Groot's own servers: in words.

The SDK passes on only its own ToolError. Any other error reaches the caller as "Error
executing tool …" without its reason, and the server's log with a traceback. "Sign in to
Google again" is what the user has to hear, so Groot's errors, all meant to be read, go on
as they are.
"""

import functools
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from typing import Any

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError

from groot.errors import GrootError


@contextmanager
def saying_why() -> Iterator[None]:
    try:
        yield
    except GrootError as exc:
        raise ToolError(str(exc)) from None


class AskingServer(MCPServer):
    """A server whose tools ask something elsewhere, which may refuse. All are `async`."""

    def add_tool(self, fn: Callable[..., Any], *args: Any, **kwargs: Any) -> None:
        @functools.wraps(fn)
        async def told(*given: Any, **named: Any) -> Any:
            with saying_why():
                return await fn(*given, **named)

        super().add_tool(told, *args, **kwargs)
