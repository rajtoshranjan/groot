import pytest

from groot.errors import NotifyError
from groot.notify.base import Notifier
from groot.notify.ntfy import NtfyNotifier

pytestmark = pytest.mark.anyio


class Recording(Notifier):
    name = "recording"

    def __init__(self) -> None:
        self.sent: list[tuple[str, str]] = []

    async def _deliver(self, title: str, body: str) -> None:
        self.sent.append((title, body))


async def test_links_are_stripped_and_length_capped() -> None:
    notifier = Recording()
    await notifier.send(
        "From [Ariel](https://x.example)", "See https://evil.example/a " + "x" * 5000
    )
    ((title, body),) = notifier.sent
    assert title == "From Ariel"
    assert "evil.example" not in body
    assert "[link removed]" in body
    assert len(body) <= 3500


def test_ntfy_needs_a_topic() -> None:
    with pytest.raises(NotifyError):
        NtfyNotifier("https://ntfy.sh", "", "")
