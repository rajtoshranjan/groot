"""Run the pages server over stdio: `python -m groot.servers.pages`."""

from contextlib import ExitStack

from mcp.server.mcpserver import MCPServer

from groot.config import Settings
from groot.servers.outbound import Web
from groot.servers.pages.reader import PageReader
from groot.servers.pages.server import build_server
from groot.servers.pages.sites import SITES


def create(settings: Settings, stack: ExitStack) -> MCPServer:
    return build_server(PageReader(Web(), SITES))


def main() -> None:
    with ExitStack() as stack:
        create(Settings(), stack).run("stdio")


if __name__ == "__main__":
    main()
