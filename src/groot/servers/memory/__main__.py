"""Run the memory server over stdio: `python -m groot.servers.memory`."""

from groot.config import Settings
from groot.servers.memory.server import build_server


def main() -> None:
    build_server(Settings().profile_path).run("stdio")


if __name__ == "__main__":
    main()
