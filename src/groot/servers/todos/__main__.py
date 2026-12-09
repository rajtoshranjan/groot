"""Run the to-dos server over stdio: `python -m groot.servers.todos`."""

from datetime import timedelta

from groot.config import Settings
from groot.servers.todos.server import build_server
from groot.servers.todos.store import TodoStore


def main() -> None:
    settings = Settings()
    build_server(
        TodoStore(settings.todos_path),
        tz=settings.tz,
        retention=timedelta(days=settings.retention_days),
    ).run("stdio")


if __name__ == "__main__":
    main()
