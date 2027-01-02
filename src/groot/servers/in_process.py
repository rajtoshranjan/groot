"""Groot's own servers inside the service's process, for a machine where no other can be
started: the app on a phone. Each server's `__main__` makes the same one it would run."""

from contextlib import ExitStack
from importlib import import_module
from pathlib import Path

from mcp.server.mcpserver import MCPServer
from pydantic import TypeAdapter, ValidationError

from groot.config import Settings
from groot.tools.connect import LocalServerFactory, open_client
from groot.tools.hub import descriptions
from groot.tools.known import KnownTool
from groot.tools.registry import ServerSpec, load_servers


def in_process(settings: Settings, stack: ExitStack) -> LocalServerFactory:
    """`stack` closes what the servers opened."""

    def create(spec: ServerSpec) -> MCPServer:
        server: MCPServer = import_module(f"{spec.module}.__main__").create(settings, stack)
        return server

    return create


# Only shipped servers whose tools and descriptions are independent of settings.
# Rules and workspace, for example, decide what to offer on this device.
_FIXED = frozenset(
    f"groot.servers.{name}"
    for name in ("computer", "desk", "memory", "pages", "recall", "skills", "todos", "toolbox")
)
_CATALOG = TypeAdapter(dict[str, tuple[KnownTool, ...]])


async def describe_builtin(settings: Settings) -> dict[str, tuple[KnownTool, ...]]:
    """Discover these schemas once while assembling the APK, using empty stores."""
    found = {}
    with ExitStack() as stack:
        local = in_process(settings, stack)
        for spec in load_servers(settings.servers_file):
            if spec.module and spec.module in _FIXED and not spec.required:
                async with open_client(local(spec)) as client:
                    found[spec.module] = tuple([tool async for tool in descriptions(client)])
    return found


def bundled_tools(path: Path) -> dict[str, tuple[KnownTool, ...]]:
    """A missing or incompatible bundle falls back to normal discovery."""
    try:
        tools = _CATALOG.validate_json(path.read_bytes())
    except (OSError, ValidationError):
        return {}
    return {name: value for name, value in tools.items() if name in _FIXED}


if __name__ == "__main__":
    import asyncio
    import sys
    import tempfile

    with tempfile.TemporaryDirectory() as root:
        settings = Settings(data_dir=Path(root), timezone="UTC", _env_file=None)
        Path(sys.argv[1]).write_bytes(_CATALOG.dump_json(asyncio.run(describe_builtin(settings))))
