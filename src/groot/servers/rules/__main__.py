"""Run the rules server over stdio: `python -m groot.servers.rules`."""

from contextlib import ExitStack

from mcp.server.mcpserver import MCPServer

from groot.config import Settings
from groot.servers.rules.server import build_server
from groot.servers.rules.sources import build_sources


def create(settings: Settings, stack: ExitStack) -> MCPServer:
    sources = build_sources(settings)
    return build_server(
        tz=settings.tz,
        calendar=sources.calendar,
        mail=sources.mail,
        rulebook_path=settings.rulebook_path,
        holds=sources.holds,
        events=sources.events,
        sender=sources.sender,
        whole_mail=settings.mail_read_enabled,
    )


def main() -> None:
    with ExitStack() as stack:
        create(Settings(), stack).run("stdio")


if __name__ == "__main__":
    main()
