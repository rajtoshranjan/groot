"""Groot inside the app: the same service as everywhere else, on a thread of this process,
and the same `groot` commands the Mac's app runs, called instead of started.

The app (`Groot.kt`) knows only what is here, and sets what a phone can't choose in the
environment before Python starts. Nothing is decided here that `groot` itself could decide.
"""

import io
import json
import os
import sys
import threading
import time
from collections.abc import Callable, Iterator
from contextlib import ExitStack, contextmanager
from pathlib import Path
from typing import TYPE_CHECKING, Any

from groot.config import Settings
from groot.errors import GrootError

if TYPE_CHECKING:
    from groot.service import Service

# How long a start may take: on a slow phone, right after an update.
START_SECONDS = 90.0
LOOKS = 0.05

_starting = threading.Lock()
_running: "_Running | None" = None


def preview(timezone: str) -> str | None:
    """Show the saved board before importing the service or connecting any tools."""
    from groot.tools.registry import load_registry

    settings = Settings(timezone=timezone)
    registry = load_registry(settings.servers_file, settings.added_servers_path)
    if not any(
        s.name == "whiteboard" and s.module == "groot.servers.whiteboard" for s in registry.active()
    ):
        return None
    from groot.servers.whiteboard.store import BoardStore

    saved = BoardStore.preview(settings.board_path)
    if not saved:
        return json.dumps({"cards": []})

    from groot.core.timeline import tool_words

    cards = [card.display(settings.tz) | {"source": tool_words(card.face.live)} for card in saved]
    return json.dumps({"cards": cards})


class _Running:
    """The service on its thread, started again whenever it asks to be."""

    def __init__(self) -> None:
        self._service: Service | None = None
        self.problem = ""
        self.thread = threading.Thread(target=self._serve, name="groot-service", daemon=True)
        self.thread.start()

    def _serve(self) -> None:
        again = True
        while again:
            try:
                from groot.servers.in_process import in_process
                from groot.service import Service
                from groot.settings_catalog import env_file

                self._once()
                settings = Settings()
                with ExitStack() as stack:
                    self._service = Service(
                        settings, env_file(), servers=in_process(settings, stack)
                    )
                    again = self._service.run()
            except (Exception, SystemExit) as exc:
                # A settings file may be quoted in it, so only Groot's own words go further.
                self.problem = str(exc) if isinstance(exc, GrootError) else type(exc).__name__
                return
        self.problem = "it stopped"

    def _once(self) -> None:
        """What the installers do on a computer."""
        from groot import cli, envfile
        from groot.settings_catalog import env_file

        with _streams.own(""):
            cli.main(["init"])
        if not envfile.has(env_file(), "GROOT_NOTIFY_CHANNEL"):
            envfile.change(env_file(), "GROOT_NOTIFY_CHANNEL", "android", lambda _: None)

    def restart(self) -> None:
        before = self._service
        if before is not None:
            before.restart()
            self._wait(lambda: self._service is not before)

    def settle(self) -> None:
        """Waits until the service answers, or can't."""
        self._wait(lambda: self._service is not None and self._service.started)

    def _wait(self, done: Callable[[], bool]) -> None:
        until = time.monotonic() + START_SECONDS
        while not done() and not self.problem and time.monotonic() < until:
            time.sleep(LOOKS)


def start(timezone: str) -> None:
    """Starts the service unless it runs, and waits until it answers. It starts again when
    the phone's time zone has changed."""
    with _starting:
        moved = os.environ.get("GROOT_TIMEZONE") != timezone
        os.environ["GROOT_TIMEZONE"] = timezone
        if _running is None:
            import webbrowser

            import certifi

            from groot import cli
            from groot.integrations.android import PhoneBrowser

            os.environ["SSL_CERT_FILE"] = certifi.where()
            webbrowser.register("phone", None, PhoneBrowser(), preferred=True)
            cli.log_to_stderr()
            _streams.install()
        _run(again=moved)


def restart() -> None:
    """Starts the service again, to use settings and sign-ins that changed."""
    with _starting:
        _run(again=True)


def _run(*, again: bool) -> None:
    global _running
    if _running is None or _running.problem:
        # What kept the last one from starting may have been put right.
        _running = _Running()
    elif again:
        _running.restart()
    _running.settle()
    if _running.problem:
        raise GrootError(f"Groot could not start: {_running.problem}")


def run(arguments: str, given: str) -> str:
    """Runs a `groot` command, a JSON list, with `given` on its stdin. Returns what it
    printed, or raises with what it said went wrong."""
    from groot import cli

    _ready()
    with _streams.own(given) as (out, err), _can_be_called_off(arguments):
        try:
            cli.main(json.loads(arguments))
        except SystemExit as stopped:
            if stopped.code:
                said = err.getvalue().strip().removeprefix("groot: ")
                raise GrootError(said or "that didn't work") from None
    return out.getvalue()


def call_off(arguments: str) -> None:
    """Ends a sign-in that waits for the browser: here there is no process to end."""
    if (off := _waiting.get(arguments)) is not None:
        off.set()


def ask(event: str) -> str:
    """Sends a question, a JSON object, and returns the whole result once it is answered.
    Its `files` are where the app's copies of what goes with it are."""
    from groot import client

    _ready()
    settings = Settings()
    asked = json.loads(event) | {"client": "android", "device": client.device_id(settings)}
    if files := asked.pop("files", None):
        asked["attachments"] = client.read_files([Path(file) for file in files])
    return json.dumps(client.ask(settings, asked))


def finished(after: str | None) -> str | None:
    """The next answer to something that went on in the background, waiting a while for it."""
    from groot import client

    _ready()
    work = client.next_finished(Settings(), after)
    return None if work is None else json.dumps(work)


def board(after: str | None) -> str | None:
    """The board, or with `after` once it has changed, waiting a while for that."""
    from groot import client

    _ready()
    found = client.next_board(Settings(), after)
    return None if found is None else json.dumps(found)


def _ready() -> None:
    """A service that is starting again is there in a moment. One that can't start doesn't
    keep the user from the settings that would put it right."""
    if _running is not None:
        _running.settle()


_waiting: dict[str, threading.Event] = {}


@contextmanager
def _can_be_called_off(arguments: str) -> Iterator[None]:
    from groot import callback

    off = _waiting[arguments] = threading.Event()
    token = callback.called_off.set(off.is_set)
    try:
        yield
    finally:
        callback.called_off.reset(token)
        if _waiting.get(arguments) is off:
            del _waiting[arguments]


class _Streams:
    """Gives a thread that runs a command its own stdin, stdout and stderr. All others keep
    the app's."""

    def __init__(self) -> None:
        self._thread = threading.local()

    def install(self) -> None:
        for name in ("stdin", "stdout", "stderr"):
            setattr(sys, name, _Stream(self._thread, name, getattr(sys, name)))

    @contextmanager
    def own(self, given: str) -> Iterator[tuple[io.StringIO, io.StringIO]]:
        out, err = io.StringIO(), io.StringIO()
        self._thread.streams = {"stdin": io.StringIO(given), "stdout": out, "stderr": err}
        try:
            yield out, err
        finally:
            del self._thread.streams


class _Stream:
    def __init__(self, thread: threading.local, name: str, usual: Any) -> None:
        self._thread, self._name, self._usual = thread, name, usual

    def __getattr__(self, attribute: str) -> Any:
        streams = getattr(self._thread, "streams", None)
        return getattr(self._usual if streams is None else streams[self._name], attribute)


_streams = _Streams()
