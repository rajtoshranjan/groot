"""Run the reminders server over stdio: `python -m groot.servers.reminders`."""

from datetime import timedelta

from groot.config import Settings
from groot.servers.reminders.server import build_server
from groot.servers.reminders.store import ReminderStore


def main() -> None:
    settings = Settings()
    build_server(
        ReminderStore(settings.reminders_path),
        tz=settings.tz,
        retention=timedelta(days=settings.retention_days),
    ).run("stdio")


if __name__ == "__main__":
    main()
