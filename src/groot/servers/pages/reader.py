"""Opens an address and makes text of what is there.

A page that was just read is kept in memory for a few minutes, so going on to its next
part, or looking for something in it, asks the website nothing more. Nothing is written
down.
"""

import asyncio
import io
import re
import time
import zipfile
from collections import OrderedDict
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import PurePosixPath

import httpx2

from groot.domain.text import visible
from groot.errors import ToolError
from groot.servers.documents import text_in
from groot.servers.html_page import html_text, read_html
from groot.servers.outbound import Answer, Web, decoded, https_only

PAGE_BYTES = 4_000_000
FILE_BYTES = 20_000_000
# A hundred pages of a book. Nobody reads more of one at a time.
TEXT_CHARS = 400_000
SECONDS = 25.0
# Making text of it that takes longer is given up.
READING_SECONDS = 30
KEPT_SECONDS = 900.0
KEPT_PAGES = 12
HEADERS = {
    "Accept": "text/html,application/xhtml+xml,text/*;q=0.9,application/pdf;q=0.8,*/*;q=0.5",
    # A page in many languages would else be in that of where it was asked from.
    "Accept-Language": "en,*;q=0.5",
}
# With less text than this, what a page says about itself is worth more.
SHORT = 200

_HTML = ("text/html", "application/xhtml+xml")
_TEXT = ("text/", "application/json", "application/xml", "application/x-ndjson")
_TEXT_ENDINGS = ("+json", "+xml")
_OFFICE = "application/vnd.openxmlformats-officedocument."
_DOCUMENTS = {
    "application/pdf": ".pdf",
    f"{_OFFICE}wordprocessingml.document": ".docx",
    f"{_OFFICE}presentationml.presentation": ".pptx",
    f"{_OFFICE}spreadsheetml.sheet": ".xlsx",
}
# What a file in an Office format holds, by which it is told apart.
_INSIDE = {"word/": ".docx", "ppt/": ".pptx", "xl/": ".xlsx"}
# A website that doesn't say what it sends, or says only that it is a file.
_UNNAMED = frozenset({"", "application/octet-stream", "binary/octet-stream", "application/zip"})
_SCHEME = re.compile(r"^[a-z][a-z0-9+.-]*:", re.IGNORECASE)
_REFUSED = {
    401: "needs a sign-in, which Groot hasn't got",
    402: "has to be paid for",
    403: "doesn't let Groot in",
    404: "has no such page",
    410: "has taken that page down",
    429: "says it was asked too often: try again later",
    451: "may not show that page here",
}


@dataclass(frozen=True)
class Page:
    title: str
    url: str
    text: str
    # The same with where its links lead.
    linked: str
    # What else there is to say of it, a line each: when it was published, that it was cut.
    about: tuple[str, ...] = ()


class Site:
    """A website whose pages don't hold what one comes for, or only in their scripts."""

    def handles(self, url: httpx2.URL) -> bool:
        raise NotImplementedError

    async def read(self, web: Web, url: httpx2.URL) -> Page | None:
        """What is there, or None to read it like any other page."""
        raise NotImplementedError


class PageReader:
    def __init__(
        self,
        web: Web,
        sites: Sequence[Site] = (),
        *,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._web = web
        self._sites = sites
        self._clock = clock
        self._kept: OrderedDict[str, tuple[float, Page]] = OrderedDict()

    async def open(self, address: str) -> Page:
        url = web_address(address)
        key = str(url)
        if (kept := self._kept.get(key)) and self._clock() - kept[0] < KEPT_SECONDS:
            return kept[1]
        page = await self._read(url)
        self._kept[key] = (self._clock(), page)
        self._kept.move_to_end(key)
        while len(self._kept) > KEPT_PAGES:
            self._kept.popitem(last=False)
        return page

    async def _read(self, url: httpx2.URL) -> Page:
        for site in self._sites:
            if site.handles(url) and (page := await site.read(self._web, url)):
                return page
        answer = await self._web.ask(
            url, check=_secure, limit=_limit, seconds=SECONDS, headers=HEADERS
        )
        if answer.status >= 400:
            why = _REFUSED.get(answer.status, "has a problem of its own just now")
            raise ToolError(f"{answer.url.host} {why} ({answer.status})")
        try:
            async with asyncio.timeout(READING_SECONDS):
                return await asyncio.to_thread(_page, answer)
        except TimeoutError as exc:
            raise ToolError("making text of it took too long") from exc


def web_address(address: str) -> httpx2.URL:
    """An address as the user or a page gives it. Raises ToolError for none."""
    address = address.strip().strip("<>")
    if not _SCHEME.match(address):
        address = f"https://{address}"
    try:
        url = httpx2.URL(address).copy_with(fragment=None)
    except (httpx2.InvalidURL, ValueError) as exc:
        raise ToolError("that is not a web address") from exc
    return _secure(url)


def _secure(url: httpx2.URL) -> httpx2.URL:
    """The same address over https, which nearly every website has."""
    if url.scheme == "http" and url.port in (None, 80):
        url = url.copy_with(scheme="https", port=None)
    return https_only(url)


def _limit(kind: str) -> int:
    if kind in _DOCUMENTS or kind in _UNNAMED:
        return FILE_BYTES
    if kind.startswith(_TEXT) or kind.endswith(_TEXT_ENDINGS):
        return PAGE_BYTES
    what = {"image": "a picture", "video": "a video", "audio": "a recording"}
    raise ToolError(f"it is {what.get(kind.partition('/')[0], f'of the kind {kind}')}, not text")


def _page(answer: Answer) -> Page:
    url = str(answer.url)
    name = PurePosixPath(answer.url.path).name
    if document := _document(answer):
        if answer.cut:
            raise ToolError(f"it is over {FILE_BYTES // 1_000_000} MB")
        text = visible(text_in(answer.body, f"a{document}", TEXT_CHARS))
        return Page(name, url, text, text, _cut(len(text) >= TEXT_CHARS))
    if answer.kind in _HTML or (not answer.kind and answer.body.lstrip()[:1] == b"<"):
        return _from_html(answer)
    if b"\x00" in answer.body:
        raise ToolError("it isn't a kind of file Groot reads")
    text = visible(decoded(answer.body, answer.charset)).strip()
    if not text:
        raise ToolError("there is nothing on it")
    shown = text[:TEXT_CHARS]
    return Page(name, url, shown, shown, _cut(answer.cut or len(text) > TEXT_CHARS))


def _document(answer: Answer) -> str:
    """Which kind of document it is, by what it holds more than by what it is called."""
    if answer.body.startswith(b"%PDF-"):
        return ".pdf"
    if answer.body.startswith(b"PK\x03\x04"):
        try:
            with zipfile.ZipFile(io.BytesIO(answer.body)) as packed:
                inside = packed.namelist()
        except zipfile.BadZipFile:
            inside = []
        for start, ending in _INSIDE.items():
            if any(name.startswith(start) for name in inside):
                return ending
    return _DOCUMENTS.get(answer.kind, "")


def _from_html(answer: Answer) -> Page:
    url = str(answer.url)
    html = read_html(html_text(answer.body, answer.charset), url)
    about = [
        f"{what} {day}"
        for what, day in (("Published", html.published), ("Changed", html.changed))
        if day
    ]
    text, linked = html.text, html.linked
    if len(text) < SHORT and html.about and html.about not in text:
        text, linked = (f"{html.about}\n\n{one}".strip() for one in (text, linked))
        about.append("Most of this page may be made by its scripts, which Groot doesn't run")
    if not text:
        raise ToolError(
            "there is no text on it: its scripts make the page, and Groot doesn't run those. "
            "The user can open it in their browser"
        )
    about += _cut(answer.cut or len(text) > TEXT_CHARS)
    return Page(html.title, url, text[:TEXT_CHARS], linked[: 2 * TEXT_CHARS], tuple(about))


def _cut(cut: bool) -> tuple[str, ...]:
    return ("Only its beginning: it is longer than Groot reads",) if cut else ()
