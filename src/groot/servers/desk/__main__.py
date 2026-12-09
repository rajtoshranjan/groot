"""Run the desk server over stdio: `python -m groot.servers.desk`."""

from groot.servers.desk.server import build_server


def main() -> None:
    build_server().run("stdio")


if __name__ == "__main__":
    main()
