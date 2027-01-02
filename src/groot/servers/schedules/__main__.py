"""Run the schedules server over stdio: `python -m groot.servers.schedules`."""

from contextlib import ExitStack
from datetime import timedelta

from mcp.server.mcpserver import MCPServer

from groot.config import Settings
from groot.servers.schedules.server import build_server
from groot.servers.schedules.store import ScheduleStore


def create(settings: Settings, stack: ExitStack) -> MCPServer:
    store = ScheduleStore(settings.schedules_path)
    stack.callback(store.close)
    return build_server(
        store,
        tz=settings.tz,
        retention=timedelta(days=settings.retention_days),
        runs=settings.runs_on_timers,
    )


def main() -> None:
    with ExitStack() as stack:
        create(Settings(), stack).run("stdio")


if __name__ == "__main__":
    main()
