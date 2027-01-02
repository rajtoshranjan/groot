"""The one way Groot's own servers ask a website for something.

It only asks. Nothing of the user's goes along: no cookie, no sign-in, no proxy, no name
of its own. Only over https, and never to an address inside the user's own network: a name
is looked up once, every address it leads to is checked, and the request goes to the one
that was checked, whatever the name says a moment later. Which websites may be asked at
all is for who calls it to say, for every address on the way.
"""

import asyncio
import ipaddress
import json
import logging
import re
import socket
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass
from types import MappingProxyType
from typing import Any, TypeAlias

import httpx2

from groot.errors import ToolError

SECONDS = 15.0
CONNECT_SECONDS = 4.0
MAX_REDIRECTS = 5
# Says what is asking, not who: a name of its own would single the user out.
USER_AGENT = "Mozilla/5.0 (compatible; personal-assistant)"
URL_CHARS = 2_000
NO_HEADERS: Mapping[str, str] = MappingProxyType({})
# Addresses that carry an IPv4 one inside, which is what they lead to.
_NAT64 = ipaddress.ip_network("64:ff9b::/96")

# A name as the network knows it, or a number in its place.
_HOST = re.compile(r"[a-z0-9_.-]+|\[?[0-9a-f:.]+\]?")

Address: TypeAlias = ipaddress.IPv4Address | ipaddress.IPv6Address
Resolve: TypeAlias = Callable[[str], Awaitable[Sequence[str]]]
# The address to ask, or a ToolError for one that may not be asked.
Check: TypeAlias = Callable[[httpx2.URL], httpx2.URL]
# How many bytes of a kind of content to take, or a ToolError for one nobody wants.
Limit: TypeAlias = Callable[[str], int]


@dataclass(frozen=True)
class Answer:
    url: httpx2.URL
    status: int
    # "text/html", or empty when the website doesn't say.
    kind: str
    charset: str | None
    body: bytes
    # There was more than the limit.
    cut: bool


async def resolve(host: str) -> Sequence[str]:
    """The addresses a name stands for, IPv4 first."""
    try:
        found = await asyncio.get_running_loop().getaddrinfo(host, 443, type=socket.SOCK_STREAM)
    except (OSError, UnicodeError) as exc:
        raise ToolError(f"{host} could not be found") from exc
    ordered = sorted(found, key=lambda entry: entry[0] != socket.AF_INET)
    return list(dict.fromkeys(str(entry[4][0]) for entry in ordered))


class Web:
    def __init__(
        self, *, transport: httpx2.AsyncBaseTransport | None = None, resolve: Resolve = resolve
    ) -> None:
        # At INFO it logs each address asked for, which says what the user looked up.
        logging.getLogger("httpx2").setLevel(logging.WARNING)
        self._transport = transport
        self._resolve = resolve

    async def ask(
        self,
        url: httpx2.URL,
        *,
        check: Check,
        limit: Limit,
        seconds: float = SECONDS,
        headers: Mapping[str, str] = NO_HEADERS,
        question: dict[str, Any] | None = None,
    ) -> Answer:
        """What is at an address, wherever it sends us on to. A GET, or with `question` a
        POST of that as JSON, for a website that answers only those. `headers` may say what
        is wanted, never who asks. Raises ToolError."""
        try:
            async with (
                asyncio.timeout(seconds),
                httpx2.AsyncClient(
                    transport=self._transport,
                    # No proxy, no .netrc.
                    trust_env=False,
                    follow_redirects=False,
                    timeout=httpx2.Timeout(seconds, connect=CONNECT_SECONDS),
                ) as client,
            ):
                for _ in range(MAX_REDIRECTS + 1):
                    answer = await self._ask(client, check(url), limit, headers, question)
                    if isinstance(answer, Answer):
                        return answer
                    url = answer
        except TimeoutError as exc:
            raise ToolError(f"no answer within {seconds:g} seconds") from exc
        except httpx2.InvalidURL as exc:
            raise ToolError("it sends on to something that is not a web address") from exc
        except httpx2.HTTPError as exc:
            raise ToolError(f"the website could not be read ({type(exc).__name__})") from exc
        raise ToolError(f"more than {MAX_REDIRECTS} redirects")

    async def _ask(
        self,
        client: httpx2.AsyncClient,
        url: httpx2.URL,
        limit: Limit,
        headers: Mapping[str, str],
        question: dict[str, Any] | None,
    ) -> Answer | httpx2.URL:
        """What is there, or where it sends us on to."""
        host = _host(url)
        response = await self._reach(client, url, host, headers, question)
        try:
            if response.has_redirect_location:
                return url.join(response.headers["location"])
            kind = response.headers.get("content-type", "").partition(";")[0].strip().lower()
            most = limit(kind)
            body = bytearray()
            async for chunk in response.aiter_bytes():
                body += chunk
                if len(body) > most:
                    break
        finally:
            await response.aclose()
        return Answer(
            url=url,
            status=response.status_code,
            kind=kind,
            charset=response.charset_encoding,
            body=bytes(body[:most]),
            cut=len(body) > most,
        )

    async def _reach(
        self,
        client: httpx2.AsyncClient,
        url: httpx2.URL,
        host: str,
        headers: Mapping[str, str],
        question: dict[str, Any] | None,
    ) -> httpx2.Response:
        """Asks the website, at the first of its addresses that answers."""
        addresses = await self._resolve(host)
        if not addresses or not all(_is_public(address) for address in addresses):
            raise ToolError(f"{host} leads to a private address")
        headers = {
            "Accept": "*/*",
            **headers,
            "Host": host,
            "User-Agent": USER_AGENT,
            "Accept-Encoding": "identity",
        }
        if question is not None:
            headers["Content-Type"] = "application/json"
        for left, address in enumerate(addresses, start=1 - len(addresses)):
            # To the address that was checked; the certificate must still be the website's own.
            request = client.build_request(
                "GET" if question is None else "POST",
                url.copy_with(host=address, fragment=None),
                headers=headers,
                content=None if question is None else json.dumps(question),
                extensions={"sni_hostname": host},
            )
            try:
                return await client.send(request, stream=True)
            except (httpx2.ConnectError, httpx2.ConnectTimeout):
                if left == 0:
                    raise
        raise ToolError(f"{host} could not be reached")


def https_only(url: httpx2.URL) -> httpx2.URL:
    """The same address, if it is one that may be asked at all."""
    if url.host and not _HOST.fullmatch(_host(url)):
        raise ToolError("that is not a web address")
    if url.scheme != "https" or url.port not in (None, 443) or not url.host:
        raise ToolError("only https addresses can be read")
    if url.userinfo:
        raise ToolError("an address can't hold a name or password")
    if len(str(url)) > URL_CHARS:
        raise ToolError(f"an address may be at most {URL_CHARS} characters")
    return url


def decoded(body: bytes, charset: str | None) -> str:
    try:
        return body.decode(charset or "utf-8", "replace")
    except LookupError:
        return body.decode("utf-8", "replace")


def _host(url: httpx2.URL) -> str:
    return url.raw_host.decode("ascii").lower()


def _is_public(address: str) -> bool:
    try:
        found: Address = ipaddress.ip_address(address)
    except ValueError:
        return False
    if isinstance(found, ipaddress.IPv6Address):
        carried = found.ipv4_mapped or found.sixtofour
        if carried is None and found in _NAT64:
            carried = ipaddress.IPv4Address(int(found) & 0xFFFFFFFF)
        if carried is not None:
            found = carried
    return found.is_global and not found.is_multicast
