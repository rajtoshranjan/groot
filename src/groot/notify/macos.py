"""macOS notifications: a banner on this Mac, and for reminders a chime and a voice.

Everything uses built-in commands (`osascript`, `afplay`, `say`). Text travels
as script arguments or on stdin, never inside a script or as an option, so
nothing in a reminder can change what runs. Only for a Groot on your Mac.
"""

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from groot.errors import NotifyError
from groot.notify.base import Notifier

OSASCRIPT = "/usr/bin/osascript"
AFPLAY = "/usr/bin/afplay"
SAY = "/usr/bin/say"
SCRIPT = "on run argv\ndisplay notification (item 2 of argv) with title (item 1 of argv)\nend run"
CHIME = "/System/Library/Sounds/Glass.aiff"
BANNER_TIMEOUT_SECONDS = 10
SPEECH_TIMEOUT_SECONDS = 60


class MacNotifier(Notifier):
    name = "macos"

    def __init__(self, *, voice: str = "") -> None:
        self._voice = voice

    async def _deliver(self, title: str, body: str) -> None:
        async with _within(BANNER_TIMEOUT_SECONDS, "macOS notification"):
            await _run([OSASCRIPT, "-e", SCRIPT, title or "Groot", body], what="macOS notification")

    async def _speak(self, text: str) -> None:
        async with _within(BANNER_TIMEOUT_SECONDS, "the chime"):
            await _run([AFPLAY, CHIME], what="the chime")
        voice = ["-v", self._voice] if self._voice else []
        async with _within(SPEECH_TIMEOUT_SECONDS, "speaking the reminder"):
            await _run([SAY, *voice], stdin=text, what="speaking the reminder")


@asynccontextmanager
async def _within(seconds: float, what: str) -> AsyncIterator[None]:
    try:
        async with asyncio.timeout(seconds):
            yield
    except TimeoutError as exc:
        raise NotifyError(f"{what} timed out") from exc


async def _run(args: list[str], *, what: str, stdin: str | None = None) -> None:
    try:
        process = await asyncio.create_subprocess_exec(
            *args,
            stdin=asyncio.subprocess.PIPE if stdin is not None else asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.DEVNULL,
            stderr=asyncio.subprocess.PIPE,
        )
        _, stderr = await process.communicate(stdin.encode() if stdin is not None else None)
    except OSError as exc:
        raise NotifyError(f"{what} failed: {exc}") from exc
    if process.returncode != 0:
        raise NotifyError(f"{what} failed: {stderr.decode().strip()[:200]}")
