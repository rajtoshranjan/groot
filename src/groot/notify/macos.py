"""macOS notifications: a banner on this Mac, through the built-in `osascript`.

The text travels as script arguments, never inside the script, so nothing in a
reminder can change what runs. Only for a Groot that runs on your Mac.
"""

import asyncio

from groot.errors import NotifyError
from groot.notify.base import Notifier

OSASCRIPT = "/usr/bin/osascript"
SCRIPT = "on run argv\ndisplay notification (item 2 of argv) with title (item 1 of argv)\nend run"
TIMEOUT_SECONDS = 10


class MacNotifier(Notifier):
    name = "macos"

    async def _deliver(self, title: str, body: str) -> None:
        try:
            process = await asyncio.create_subprocess_exec(
                OSASCRIPT,
                "-e",
                SCRIPT,
                title or "Groot",
                body,
                stdout=asyncio.subprocess.DEVNULL,
                stderr=asyncio.subprocess.PIPE,
            )
            _, stderr = await asyncio.wait_for(process.communicate(), TIMEOUT_SECONDS)
        except (OSError, TimeoutError) as exc:
            raise NotifyError(f"macOS notification failed: {exc}") from exc
        if process.returncode != 0:
            raise NotifyError(f"macOS notification failed: {stderr.decode().strip()[:200]}")
