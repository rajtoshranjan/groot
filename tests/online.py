"""A stand-in for the web, for the server that reads pages."""

from collections.abc import Callable, Sequence
from dataclasses import dataclass, field

import httpx2

from groot.servers.outbound import Web
from groot.servers.pages.reader import PageReader
from groot.servers.pages.sites import SITES
from tests.conftest import PUBLIC_ADDRESS

Answers = Callable[[httpx2.Request], httpx2.Response]


@dataclass
class Online:
    """The web: what each address answers, and what it was asked."""

    pages: dict[str, httpx2.Response | Answers] = field(default_factory=dict)
    addresses: dict[str, Sequence[str]] = field(default_factory=dict)
    asked: list[httpx2.Request] = field(default_factory=list)
    clock: float = 0.0

    def answer(self, request: httpx2.Request) -> httpx2.Response:
        self.asked.append(request)
        # The request goes to an address; the name is in its header.
        url = str(request.url.copy_with(host=request.headers["host"]))
        found = self.pages.get(url)
        if found is None:
            return httpx2.Response(404, html="<p>no such page</p>")
        return found(request) if callable(found) else found

    async def resolve(self, host: str) -> Sequence[str]:
        return self.addresses.get(host.strip("[]"), (PUBLIC_ADDRESS,))

    def reader(self) -> PageReader:
        web = Web(transport=httpx2.MockTransport(self.answer), resolve=self.resolve)
        return PageReader(web, SITES, clock=lambda: self.clock)

    @property
    def visited(self) -> list[str]:
        """The addresses that were asked for, each as often as it was."""
        return [str(r.url.copy_with(host=r.headers["host"])) for r in self.asked]
