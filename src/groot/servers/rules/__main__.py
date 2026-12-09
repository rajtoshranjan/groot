"""Run the rules server over stdio: `python -m groot.servers.rules`."""

from groot.config import Settings
from groot.servers.rules.server import build_server
from groot.servers.rules.sources import build_sources


def main() -> None:
    settings = Settings()
    sources = build_sources(settings)
    build_server(
        tz=settings.tz,
        calendar=sources.calendar,
        mail=sources.mail,
        rulebook_path=settings.rulebook_path,
        holds=sources.holds,
    ).run("stdio")


if __name__ == "__main__":
    main()
