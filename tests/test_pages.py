"""Reading what is at a web address (servers/pages), over a stand-in for the web."""

import json
import logging
import re
import socket
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass

import httpx2
import pytest

from groot.domain.text import page_of
from groot.errors import ToolError
from groot.servers.outbound import Web
from groot.servers.pages.reader import FILE_BYTES, KEPT_PAGES, PAGE_BYTES, TEXT_CHARS, PageReader
from groot.servers.pages.server import PAGE_CHARS, build_server
from groot.tools.hub import ToolHub, in_its_words
from tests.conftest import PUBLIC_ADDRESS, shipped_spec
from tests.files import docx, pdf, pptx, xlsx
from tests.online import Online

pytestmark = pytest.mark.anyio

ARTICLE = "https://news.example/story"
SENTENCE = "Somebody wrote this sentence for people to read. "
HTML = (
    "<html><head><title>The story</title></head><body><nav><a href='/'>Home</a></nav>"
    f"<main><h1>The story</h1><p>{SENTENCE * 6}</p>"
    "<p>See <a href='/next'>the next part</a>.</p></main></body></html>"
)


@dataclass
class Pages:
    online: Online
    hub: ToolHub

    async def __call__(self, url: str, **more: object) -> str:
        tool = self.hub.get("pages__read_page")
        assert tool is not None
        result = await self.hub.call(tool, {"url": url, **more})
        if result.is_error:
            raise ToolError(in_its_words(result.content))
        return result.content


@asynccontextmanager
async def opened(online: Online) -> AsyncIterator[Pages]:
    server = build_server(online.reader())
    async with ToolHub([(shipped_spec("pages"), server)]) as hub:
        yield Pages(online, hub)


@pytest.fixture
async def read() -> AsyncIterator[Pages]:
    async with opened(Online({ARTICLE: httpx2.Response(200, html=HTML)})) as pages:
        yield pages


def text(body: bytes | str, kind: str = "text/plain", status: int = 200) -> httpx2.Response:
    content = body.encode() if isinstance(body, str) else body
    return httpx2.Response(status, content=content, headers={"content-type": kind} if kind else {})


# A page


async def test_a_page_comes_as_its_title_address_and_words(read: Pages) -> None:
    # Act
    said = await read(ARTICLE)

    # Assert
    assert said == f"The story\n{ARTICLE}\n\n# The story\n\n{SENTENCE * 6}".strip() + (
        "\n\nSee the next part."
    )


async def test_nothing_of_the_users_goes_along(read: Pages) -> None:
    # Arrange
    def sets_cookie(request: httpx2.Request) -> httpx2.Response:
        return httpx2.Response(200, html=HTML, headers={"set-cookie": "id=1"})

    read.online.pages["https://news.example/a"] = sets_cookie
    read.online.pages["https://news.example/b"] = sets_cookie

    # Act
    await read("https://news.example/a")
    await read("https://news.example/b")

    # Assert
    for request in read.online.asked:
        assert request.method == "GET"
        assert request.url.host == PUBLIC_ADDRESS
        assert set(request.headers) <= {
            "accept",
            "accept-encoding",
            "accept-language",
            "connection",
            "host",
            "user-agent",
        }
        assert "groot" not in request.headers["user-agent"].lower()


@pytest.mark.parametrize(
    "written",
    [
        "news.example/story",
        "http://news.example/story",
        "http://news.example:80/story",
        " <https://news.example/story> ",
        "https://news.example/story#comments",
        "HTTPS://NEWS.EXAMPLE/story",
    ],
)
async def test_an_address_may_be_written_as_people_do(read: Pages, written: str) -> None:
    # Act
    said = await read(written)

    # Assert
    assert said.startswith(f"The story\n{ARTICLE}\n")


async def test_links_are_given_when_asked_for(read: Pages) -> None:
    # Act
    said = await read(ARTICLE, links=True)

    # Assert
    assert "See [the next part](https://news.example/next)." in said
    assert "- [Home](https://news.example/)" in said


async def test_a_long_page_comes_in_parts_from_one_visit(read: Pages) -> None:
    # Arrange
    paragraphs = [f"Paragraph {n}. {SENTENCE * 3}" for n in range(200)]
    whole = "".join(f"<p>{p}</p>" for p in paragraphs)
    read.online.pages[ARTICLE] = httpx2.Response(200, html=f"<main>{whole}</main>")

    # Act
    first, second = await read(ARTICLE), await read(ARTICLE, page=2)
    last = await read(ARTICLE, page=int(first.split("Page 1 of ")[1].split("\n")[0]))

    # Assert
    assert "Paragraph 0." in first and len(first) < PAGE_CHARS + 200
    assert "Page 2 of" in second and "Paragraph 0." not in second
    assert "Paragraph 199." in last
    assert len(read.online.asked) == 1


@pytest.mark.parametrize("page", [0, -1, 2, 10**9])
async def test_a_part_that_isnt_there(read: Pages, page: int) -> None:
    # Act & Assert
    with pytest.raises(ToolError, match=f"there is no page {page}: it has 1"):
        await read(ARTICLE, page=page)


async def test_finding_words_gives_only_the_passages_with_them(read: Pages) -> None:
    # Arrange
    body = f"<h2>Prices</h2><p>A ticket costs 12 euros.</p><h2>Hours</h2><p>{SENTENCE * 8}</p>"
    read.online.pages[ARTICLE] = httpx2.Response(200, html=f"<main>{body}</main>")

    # Act
    said = await read(ARTICLE, find="TICKET euros")

    # Assert
    assert said.endswith(
        "Only the passages with “TICKET euros”\n\n## Prices\n\nA ticket costs 12 euros."
    )


async def test_words_that_arent_on_it(read: Pages) -> None:
    # Act & Assert
    with pytest.raises(ToolError, match="nothing on that page has the words 'refund'"):
        await read(ARTICLE, find="refund")


async def test_a_page_is_asked_for_again_after_a_while(read: Pages) -> None:
    # Arrange
    await read(ARTICLE)
    read.online.pages[ARTICLE] = httpx2.Response(200, html=HTML.replace("Somebody", "Nobody"))

    # Act
    read.online.clock = 899
    soon = await read(ARTICLE)
    read.online.clock = 901
    later = await read(ARTICLE)

    # Assert
    assert "Somebody" in soon
    assert "Nobody" in later


async def test_only_a_few_pages_are_kept(read: Pages) -> None:
    # Arrange
    for n in range(KEPT_PAGES + 1):
        read.online.pages[f"https://news.example/{n}"] = text(f"page {n}")

    # Act
    for n in range(KEPT_PAGES + 1):
        await read(f"https://news.example/{n}")
    before = len(read.online.asked)
    await read(f"https://news.example/{KEPT_PAGES}")
    kept = len(read.online.asked) - before
    await read("https://news.example/0")

    # Assert
    assert kept == 0
    assert len(read.online.asked) == before + 1


async def test_a_page_that_failed_is_asked_for_again(read: Pages) -> None:
    # Arrange
    read.online.pages[ARTICLE] = text("busy", status=503)
    with pytest.raises(ToolError):
        await read(ARTICLE)
    read.online.pages[ARTICLE] = text("It is back.")

    # Act
    said = await read(ARTICLE)

    # Assert
    assert said.endswith("It is back.")


# Other than a page


@pytest.mark.parametrize(
    ("answer", "words"),
    [
        (text("plain words"), "plain words"),
        (text('{"rate": 84.2}', "application/json"), '{"rate": 84.2}'),
        (text("<feed><title>News</title></feed>", "application/atom+xml"), "<title>News</title>"),
        (text("# Notes", "text/markdown"), "# Notes"),
        (text("<p>No kind was said</p>", ""), "No kind was said"),
        (text("नमस्ते", "text/plain; charset=utf-8"), "नमस्ते"),
        (text(pdf("From a PDF"), "application/pdf"), "From a PDF"),
        (text(pdf("Sent as a file"), "application/octet-stream"), "Sent as a file"),
        (text(pdf("Called a page"), "text/html"), "Called a page"),
        (text(docx("From Word"), "application/octet-stream"), "From Word"),
        (text(pptx("From a talk"), "application/zip"), "From a talk"),
        (
            text(
                xlsx({"Costs": '<row r="1"><c r="A1"><v>42</v></c></row>'}),
                "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            ),
            "42",
        ),
    ],
)
async def test_what_isnt_a_page_is_read_by_what_it_is(
    read: Pages, answer: httpx2.Response, words: str
) -> None:
    # Arrange
    read.online.pages["https://files.example/a/thing"] = answer

    # Act
    said = await read("https://files.example/a/thing")

    # Assert
    assert "https://files.example/a/thing\n" in said
    assert words in said


@pytest.mark.parametrize(
    ("answer", "why"),
    [
        (text(b"\x89PNG", "image/png"), "it is a picture, not text"),
        (text(b"x", "video/mp4"), "it is a video, not text"),
        (text(b"x", "audio/mpeg"), "it is a recording, not text"),
        (text(b"x", "application/msword"), "of the kind application/msword, not text"),
        (text(b"\x00\x01\x02", "application/octet-stream"), "isn't a kind of file Groot reads"),
        (text(b"PK\x03\x04broken", "application/zip"), "isn't a kind of file|\ufffd|PK"),
        (text("   \n "), "there is nothing on it"),
        (text(b"%PDF-1.7 broken", "application/pdf"), ""),
        (text("<div id=app></div><script>x()</script>", "text/html"), "its scripts make the page"),
        (text("x", status=401), r"files.example needs a sign-in, which Groot hasn't got \(401\)"),
        (text("x", status=403), r"doesn't let Groot in \(403\)"),
        (text("x", status=404), r"has no such page \(404\)"),
        (text("x", status=429), r"asked too often: try again later \(429\)"),
        (text("x", status=500), r"has a problem of its own just now \(500\)"),
    ],
)
async def test_what_cant_be_read_is_said_in_words(
    read: Pages, answer: httpx2.Response, why: str
) -> None:
    # Arrange
    read.online.pages["https://files.example/a"] = answer

    # Act
    try:
        said = await read("https://files.example/a")
    except ToolError as exc:
        said = str(exc)

    # Assert
    assert re.search(why, said)
    assert "Error executing" not in said


async def test_a_page_its_scripts_make_still_says_what_it_is_about(read: Pages) -> None:
    # Arrange
    html = '<title>Trains</title><meta name="description" content="Live map."><div id="a"></div>'
    read.online.pages[ARTICLE] = httpx2.Response(200, html=html)

    # Act
    said = await read(ARTICLE)

    # Assert
    assert said.endswith("\n\nLive map.")
    assert "may be made by its scripts" in said


async def test_a_page_without_end_is_read_from_its_beginning(read: Pages) -> None:
    # Arrange
    read.online.pages[ARTICLE] = text("word " * (PAGE_BYTES // 5 + 10))

    # Act
    said = await read(ARTICLE)

    # Assert
    _, pages = page_of("word " * (TEXT_CHARS // 5), 1, PAGE_CHARS)
    assert "Only its beginning: it is longer than Groot reads" in said
    assert f"Page 1 of {pages}" in said


async def test_a_document_that_is_too_big_isnt_read_in_part(read: Pages) -> None:
    # Arrange
    big = b"%PDF-1.7\n" + b"0" * FILE_BYTES
    read.online.pages[ARTICLE] = text(big, "application/pdf")

    # Act & Assert
    with pytest.raises(ToolError, match="it is over 20 MB"):
        await read(ARTICLE)


# Where it may go


@pytest.mark.parametrize(
    "url",
    [
        "https://user:word@news.example/story",
        "https://news.example:8443/story",
        "http://news.example:8080/story",
        "ftp://news.example/story",
        "file:///etc/passwd",
        "javascript:alert(1)",
        "data:text/html,hi",
        "https://",
        "",
        "not an address at all",
        f"https://news.example/{'a' * 3_000}",
    ],
)
async def test_what_isnt_a_web_address_is_never_asked_for(read: Pages, url: str) -> None:
    # Act
    with pytest.raises(ToolError):
        await read(url)

    # Assert
    assert read.online.asked == []


@pytest.mark.parametrize(
    "address",
    ["127.0.0.1", "10.0.0.4", "192.168.1.1", "169.254.169.254", "100.64.0.1", "0.0.0.0", "::1",
     "fd00::1", "fe80::1", "::ffff:192.168.1.1", "64:ff9b::c0a8:101", "2002:c0a8:0101::1",
     "224.0.0.1"],
)  # fmt: skip
async def test_nothing_in_the_users_own_network_is_asked_for(read: Pages, address: str) -> None:
    # Arrange: one of its addresses is a public one.
    read.online.addresses["news.example"] = (PUBLIC_ADDRESS, address)

    # Act
    with pytest.raises(ToolError, match="leads to a private address"):
        await read(ARTICLE)

    # Assert
    assert read.online.asked == []


@pytest.mark.parametrize("url", ["https://127.0.0.1/", "https://[::1]/", "https://192.168.0.1/"])
async def test_a_private_address_itself_isnt_asked_for(url: str) -> None:
    # Arrange
    online = Online()

    online.addresses = {
        "127.0.0.1": ("127.0.0.1",),
        "::1": ("::1",),
        "192.168.0.1": ("192.168.0.1",),
    }

    # Act
    async with opened(online) as read:
        with pytest.raises(ToolError, match="leads to a private address"):
            await read(url)

    # Assert
    assert online.asked == []


async def test_it_goes_where_a_page_has_moved_to(read: Pages) -> None:
    # Arrange
    moved = {"location": "http://news.example/story"}
    read.online.pages["https://old.example/a"] = httpx2.Response(301, headers=moved)

    # Act
    said = await read("https://old.example/a")

    # Assert
    assert said.startswith(f"The story\n{ARTICLE}\n")


@pytest.mark.parametrize(
    ("to", "why"),
    [
        ("https://inside.example/", "leads to a private address"),
        ("https://news.example:8443/", "only https addresses"),
        ("ftp://news.example/a", "only https addresses"),
        ("https://u:p@news.example/", "can't hold a name or password"),
        ("https://old.example/a", "more than 5 redirects"),
        ("http://[broken", "not a web address"),
    ],
)
async def test_it_follows_a_page_to_nowhere_else(read: Pages, to: str, why: str) -> None:
    # Arrange
    read.online.addresses["inside.example"] = ("192.168.1.1",)
    read.online.pages["https://old.example/a"] = httpx2.Response(302, headers={"location": to})

    # Act & Assert
    with pytest.raises(ToolError, match=why):
        await read("https://old.example/a")
    assert {r.headers["host"] for r in read.online.asked} == {"old.example"}


@pytest.mark.parametrize(
    ("trouble", "why"),
    [
        (httpx2.ConnectError("refused"), "could not be read"),
        (httpx2.ReadError("cut"), "could not be read"),
        (httpx2.ReadTimeout("slow"), "could not be read"),
        (httpx2.RemoteProtocolError("odd"), "could not be read"),
    ],
)
async def test_a_website_that_doesnt_answer(read: Pages, trouble: Exception, why: str) -> None:
    # Arrange
    def fails(_: httpx2.Request) -> httpx2.Response:
        raise trouble

    read.online.pages[ARTICLE] = fails

    # Act & Assert
    with pytest.raises(ToolError, match=why):
        await read(ARTICLE)


async def test_a_name_that_doesnt_exist(monkeypatch: pytest.MonkeyPatch) -> None:
    # Arrange
    def unknown(*_: object, **__: object) -> list[object]:
        raise socket.gaierror(8, "nodename nor servname provided")

    monkeypatch.setattr(socket, "getaddrinfo", unknown)
    server = build_server(PageReader(Web(transport=httpx2.MockTransport(lambda _: text("x")))))

    # Act & Assert
    async with ToolHub([(shipped_spec("pages"), server)]) as hub:
        with pytest.raises(ToolError, match=r"no-such-name\.example could not be found"):
            await Pages(Online(), hub)("https://no-such-name.example/")


async def test_no_log_says_what_was_looked_up(
    read: Pages, caplog: pytest.LogCaptureFixture
) -> None:
    # Arrange
    caplog.set_level(logging.DEBUG, logger="groot")
    caplog.set_level(logging.INFO)

    # Act
    await read(ARTICLE)
    with pytest.raises(ToolError):
        await read(ARTICLE, find="my illness")
    with pytest.raises(ToolError):
        await read("https://clinic.example/me")

    # Assert
    for secret in ("news.example", "my illness", "clinic.example"):
        assert secret not in caplog.text


# YouTube

VIDEO = "dQw4w9WgXcQ"
PLAYER = "https://www.youtube.com/youtubei/v1/player"
CAPTIONS = "https://www.youtube.com/api/timedtext?v=1&lang=en&fmt=json3"


def video(*tracks: dict[str, str], **more: object) -> httpx2.Response:
    about = {
        "title": "How trees grow",
        "author": "Tree Channel",
        "lengthSeconds": "3725",
        "shortDescription": "All about trees.",
    }
    renderer = {"playerCaptionsTracklistRenderer": {"captionTracks": list(tracks)}}
    return httpx2.Response(200, json={"videoDetails": about, "captions": renderer} | more)


def track(language: str = "en", kind: str = "", **more: str) -> dict[str, str]:
    base = f"https://www.youtube.com/api/timedtext?v=1&lang={language}"
    return {"baseUrl": base, "languageCode": language, "kind": kind} | more


def captions(*said: tuple[int, str]) -> httpx2.Response:
    events = [{"tStartMs": at * 1000, "segs": [{"utf8": words}]} for at, words in said]
    return httpx2.Response(200, json={"events": [{"tStartMs": 0}, *events]})


@pytest.mark.parametrize(
    "url",
    [
        f"https://www.youtube.com/watch?v={VIDEO}&t=42s",
        f"https://youtu.be/{VIDEO}?si=abc",
        f"https://m.youtube.com/watch?v={VIDEO}",
        f"https://www.youtube.com/shorts/{VIDEO}",
        f"https://www.youtube.com/embed/{VIDEO}",
        f"youtube.com/live/{VIDEO}",
    ],
)
async def test_a_video_comes_as_what_is_said_in_it(read: Pages, url: str) -> None:
    # Arrange
    read.online.pages[PLAYER] = video(track())
    read.online.pages[CAPTIONS] = captions((5, "Trees\ngrow"), (7, "slowly."), (3700, "Bye."))

    # Act
    said = await read(url)

    # Assert
    assert said == (
        f"How trees grow\nhttps://www.youtube.com/watch?v={VIDEO}\n"
        "By Tree Channel, 1:02:05 long\nTranscript (en)\n\n"
        "# Description\n\nAll about trees.\n\n# Transcript\n\n[0:05] Trees grow slowly. Bye."
    )
    sent = json.loads(read.online.asked[0].content)
    assert sent["videoId"] == VIDEO
    assert set(sent) == {"context", "videoId"}


async def test_a_long_video_says_when_each_part_was_said(read: Pages) -> None:
    # Arrange
    read.online.pages[PLAYER] = video(track())
    read.online.pages[CAPTIONS] = captions(*((n * 10, f"{SENTENCE}({n})") for n in range(40)))

    # Act
    said = await read(f"https://youtu.be/{VIDEO}", find="(25)")

    # Assert
    assert "[3:50]" in said or "[4:" in said
    assert "(25)" in said and "(2)" not in said


@pytest.mark.parametrize(
    ("tracks", "chosen"),
    [
        ([track("hi"), track("en", "asr")], "lang=hi"),
        ([track("fr"), track("en-GB")], "lang=en-GB"),
        ([track("fr", "asr"), track("en", "asr")], "lang=en"),
    ],
)
async def test_the_best_captions_are_taken(
    read: Pages, tracks: list[dict[str, str]], chosen: str
) -> None:
    # Arrange
    read.online.pages[PLAYER] = video(*tracks)

    # Act
    with pytest.raises(ToolError):  # None of them is there to read.
        await read(f"https://youtu.be/{VIDEO}")

    # Assert
    assert chosen in str(read.online.asked[-1].url).split("&")


async def test_a_video_without_captions_says_so(read: Pages) -> None:
    # Arrange
    read.online.pages[PLAYER] = video()

    # Act
    said = await read(f"https://youtu.be/{VIDEO}")

    # Assert
    assert "It has no captions, so what is said in it can't be read" in said
    assert "All about trees." in said


async def test_captions_are_taken_only_from_youtube(read: Pages) -> None:
    # Arrange
    read.online.pages[PLAYER] = video(track(baseUrl="https://elsewhere.example/captions"))

    # Act
    said = await read(f"https://youtu.be/{VIDEO}")

    # Assert
    assert "It has no captions" in said
    assert len(read.online.asked) == 1


@pytest.mark.parametrize(
    ("answer", "why"),
    [
        (
            httpx2.Response(200, json={"playabilityStatus": {"reason": "This video is private"}}),
            "YouTube doesn't show that video: This video is private",
        ),
        (httpx2.Response(200, json={}), "there is no such video"),
        (httpx2.Response(403, text="no"), "YouTube didn't give what is said"),
        (httpx2.Response(200, text="<html>"), "YouTube didn't give what is said"),
        (httpx2.Response(200, json=["odd"]), "YouTube didn't give what is said"),
    ],
)
async def test_a_video_that_isnt_shown(read: Pages, answer: httpx2.Response, why: str) -> None:
    # Arrange
    read.online.pages[PLAYER] = answer

    # Act & Assert
    with pytest.raises(ToolError, match=why):
        await read(f"https://youtu.be/{VIDEO}")


async def test_youtubes_other_pages_are_read_as_pages(read: Pages) -> None:
    # Arrange
    url = "https://www.youtube.com/@trees/about"
    read.online.pages[url] = httpx2.Response(200, html=HTML)

    # Act
    said = await read(url)

    # Assert
    assert said.startswith("The story\n")


# GitHub


async def test_a_repository_comes_as_its_readme(read: Pages) -> None:
    # Arrange
    readme = text("# Tree\n\nGrows trees.", "application/vnd.github.raw+json; charset=utf-8")
    read.online.pages["https://api.github.com/repos/trees/tree/readme"] = readme

    # Act
    said = await read("https://github.com/trees/tree")

    # Assert
    assert said == ("trees/tree: README\nhttps://github.com/trees/tree\n\n# Tree\n\nGrows trees.")


async def test_a_file_on_github_comes_as_its_own_text(read: Pages) -> None:
    # Arrange
    read.online.pages["https://raw.githubusercontent.com/trees/tree/main/src/a.py"] = text("x = 1")

    # Act
    said = await read("https://github.com/trees/tree/blob/main/src/a.py")

    # Assert
    assert said == "a.py\nhttps://github.com/trees/tree/blob/main/src/a.py\n\nx = 1"


async def test_a_file_on_github_may_have_any_name(read: Pages) -> None:
    # Arrange
    raw = "https://raw.githubusercontent.com/trees/tree/main/C%23/what%3F%20now.md"
    read.online.pages[raw] = text("Leaves.")

    # Act
    said = await read("https://github.com/trees/tree/blob/main/C%23/what%3F%20now.md")

    # Assert
    assert said.startswith("what? now.md\n")
    assert said.endswith("\n\nLeaves.")


@pytest.mark.parametrize(
    "url",
    [
        "https://github.com/trees/tree",  # No README.
        "https://github.com/trees/tree/issues/4",
        "https://github.com/trees",
        "https://github.com/topics/trees",
        "https://github.com/trees/tree?tab=readme",
    ],
)
async def test_githubs_other_pages_are_read_as_pages(read: Pages, url: str) -> None:
    # Arrange
    read.online.pages[url] = httpx2.Response(200, html=HTML)

    # Act
    said = await read(url)

    # Assert
    assert said.startswith(f"The story\n{url}\n")
