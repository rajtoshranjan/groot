"""Run the toolbox server over stdio: `python -m groot.servers.toolbox`."""

from contextlib import ExitStack
from datetime import timedelta

from mcp.server.mcpserver import MCPServer

from groot.config import Settings
from groot.servers.toolbox.gate import Gate
from groot.servers.toolbox.server import build_server
from groot.servers.toolbox.store import ToolboxStore
from groot.storage.this_device import this_device


def create(settings: Settings, stack: ExitStack) -> MCPServer:
    store = ToolboxStore(settings.toolbox_path, device=this_device(settings.data_dir))
    stack.callback(store.close)
    return build_server(
        store,
        Gate(data_dir=settings.data_dir),
        tz=settings.tz,
        retention=timedelta(days=settings.retention_days),
        timers=settings.runs_on_timers,
    )


def main() -> None:
    with ExitStack() as stack:
        create(Settings(), stack).run("stdio")


if __name__ == "__main__":
    main()
