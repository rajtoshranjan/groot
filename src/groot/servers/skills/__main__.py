"""Run the skills server over stdio: `python -m groot.servers.skills`."""

from contextlib import ExitStack
from datetime import timedelta

from mcp.server.mcpserver import MCPServer

from groot.config import Settings
from groot.servers.skills.server import build_server
from groot.servers.skills.store import SkillStore


def create(settings: Settings, stack: ExitStack) -> MCPServer:
    store = SkillStore(settings.skills_path)
    stack.callback(store.close)
    return build_server(store, tz=settings.tz, retention=timedelta(days=settings.retention_days))


def main() -> None:
    with ExitStack() as stack:
        create(Settings(), stack).run("stdio")


if __name__ == "__main__":
    main()
