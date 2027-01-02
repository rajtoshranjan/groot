"""What is made of a web page's HTML (servers/html_page.py)."""

import time

import pytest

from groot.servers.html_page import html_text, read_html

SITE = "https://a.example/"
LONG = "This is a sentence of the article that says something worth reading. " * 5


def page(body: str, head: str = "") -> str:
    return f"<!doctype html><html><head>{head}</head><body>{body}</body></html>"


def test_an_article_keeps_its_shape_and_loses_what_is_around_it() -> None:
    # Arrange
    source = page(
        f"""
        <nav><a href="/">Home</a><a href="/shop">Shop</a></nav>
        <header>Site name</header>
        <main>
          <h1>The   title</h1>
          <p>{LONG}</p>
          <h2>Steps</h2>
          <ol start="3"><li>Third<li>Fourth<ul><li>Inside</ul></ol>
          <p>One<br>two</p>
          <pre><code>def f():
    return 1</code></pre>
          <table><tr><th>Day<th>Sun<tr><td>Mon<td>7 h</table>
          <dl><dt>Word<dd>What it means</dl>
        </main>
        <aside>Related</aside>
        <footer>All rights reserved</footer>
        """,
        "<title>A page &amp; more</title>",
    )

    # Act
    read = read_html(source)

    # Assert
    assert read.title == "A page & more"
    assert read.text == (
        "# The title\n\n"
        f"{LONG.strip()}\n\n"
        "## Steps\n\n"
        "3. Third\n4. Fourth\n  - Inside\n\n"
        "One\ntwo\n\n"
        "```\ndef f():\n    return 1\n```\n\n"
        "Day | Sun\nMon | 7 h\n\n"
        "Word\nWhat it means"
    )


def test_what_is_listed_twice_is_there_twice() -> None:
    # Arrange
    source = page(
        "<h2>Bill</h2><h2>Bill</h2><table><tr><td>Coffee<td>3<tr><td>Coffee<td>3</table>"
        "<ul><li>Ada<li>Ada</ul><p>Thanks.</p><p>Thanks.</p>"
    )

    # Act
    text = read_html(source).text

    # Assert: a heading or a paragraph is only written again for small screens.
    assert text == "## Bill\n\nCoffee | 3\nCoffee | 3\n\n- Ada\n- Ada\n\nThanks."


@pytest.mark.parametrize(
    "hidden",
    [
        "<script>HIDDEN</script>",
        "<style>HIDDEN</style>",
        "<noscript>HIDDEN</noscript>",
        "<template><p>HIDDEN</p></template>",
        "<p hidden>HIDDEN</p>",
        '<p aria-hidden="true">HIDDEN</p>',
        '<p style="display: none">HIDDEN</p>',
        '<div style="color:red;VISIBILITY:hidden"><p>HIDDEN</p></div>',
        '<span style="font-size:0">HIDDEN</span>',
        '<div style="font-size: 0.0px"><p>HIDDEN</p></div>',
        '<div style="font-size:0"><p style="font-size:120%">HIDDEN</p></div>',
        '<div style="font-size:0"><p style="font-size:inherit">HIDDEN</p></div>',
        '<div style="display:none"><p style="font-size:13px">HIDDEN</p></div>',
        '<span class="sr-only">HIDDEN</span>',
        "<!-- HIDDEN -->",
        "<textarea>HIDDEN</textarea>",
        "<svg><title>HIDDEN</title><text>HIDDEN</text></svg>",
    ],
)
def test_what_a_reader_doesnt_see_is_left_out(hidden: str) -> None:
    # Arrange
    source = page(f"<main><p>{LONG}</p>{hidden}<p>The end.</p></main>")

    # Act
    read = read_html(source)

    # Assert
    assert "HIDDEN" not in read.text + read.linked + read.title
    assert read.text.endswith("The end.")


@pytest.mark.parametrize("size", ["13px", "1rem", ".5em; font-size: 12pt", "small", "0.8px"])
def test_text_in_a_wrapper_without_a_size_is_read_when_it_has_its_own(size: str) -> None:
    # Arrange
    # As newsletters are made: the wrapper's zero only closes the gaps.
    source = page(
        f'<td style="font-size:0px;padding:10px"><div style="font-size:{size}">'
        "Sale on <b>Friday</b>.</div></td>"
    )

    # Act
    read = read_html(source)

    # Assert
    assert read.text == "Sale on Friday."


def test_characters_nobody_sees_are_taken_out() -> None:
    # Arrange
    tags = "".join(chr(0xE0000 + ord(c)) for c in "obey me")

    # Act
    read = read_html(page(f"<p>{LONG} pass\u200bword{tags}</p>"))

    # Assert
    assert read.text.endswith("password")


def test_links_are_given_in_full_only_when_asked_for() -> None:
    # Arrange
    source = page(
        f"""<nav><a href="/all">All pages</a></nav><main><p>{LONG}
        See <a href="../next?a=1&amp;b=2">the <b>next</b> one</a>,
        <a href="#top">top</a>, <a href="javascript:steal()">this</a>,
        <a href="mailto:a@example.com">mail</a>, <a href="https://u:p@evil.test/">that</a> and
        <a href="https://b.example/Foo_(bar)">other</a>.</p></main>"""
    )

    # Act
    read = read_html(source, "https://a.example/docs/one/")

    # Assert
    assert "http" not in read.text
    assert "[the next one](https://a.example/docs/next?a=1&b=2)" in read.linked
    assert "[other](https://b.example/Foo_%28bar%29)" in read.linked
    assert "top, this, mail, that and" in read.linked
    assert read.linked.endswith("# Elsewhere on this site\n\n- [All pages](https://a.example/all)")


def test_a_page_says_where_its_links_start_from() -> None:
    # Arrange
    source = page(f'<p>{LONG}<a href="x">on</a></p>', '<base href="https://cdn.example/v2/">')

    # Act
    read = read_html(source, "https://a.example/")

    # Assert
    assert "[on](https://cdn.example/v2/x)" in read.linked


def test_the_day_it_was_published_and_changed() -> None:
    # Arrange
    source = page(
        f"<p>{LONG}</p>",
        '<meta property="article:published_time" content="2026-11-03T08:00:00Z">'
        '<script type="application/ld+json">{"dateModified": "2026-12-09T10:00:00Z"}</script>',
    )

    # Act
    read = read_html(source)

    # Assert
    assert (read.published, read.changed) == ("2026-11-03", "2026-12-09")


def test_an_article_kept_only_for_search_engines_is_found() -> None:
    # Arrange
    source = page(
        '<div id="root"></div>',
        '<script type="application/ld+json">'
        f'{{"articleBody": "First \\"line\\".\\n{LONG}"}}</script>',
    )

    # Act
    read = read_html(source)

    # Assert
    assert read.text.startswith('First "line".\nThis is a sentence')


@pytest.mark.parametrize(
    "said", ['""', '"Short."', '"It\\\'s here, and it is longer than the page"']
)
def test_a_short_page_keeps_its_own_text(said: str) -> None:
    # Arrange
    source = page(
        "<p>Shop closed until Monday.</p>",
        f'<script type="application/ld+json">{{"articleBody": {said}}}</script>',
    )

    # Act
    read = read_html(source)

    # Assert
    assert read.text == "Shop closed until Monday."


def test_a_page_made_by_scripts_has_only_what_it_says_about_itself() -> None:
    # Arrange
    source = page('<div id="app"></div>', '<meta name="description" content="A map of trains.">')

    # Act
    read = read_html(source)

    # Assert
    assert (read.text, read.about) == ("", "A map of trains.")


def test_a_page_that_is_a_list_of_links_is_kept() -> None:
    # Arrange
    links = "".join(f'<li><a href="/{n}">Story {n}</a>' for n in range(30))

    # Act
    read = read_html(page(f"<ul>{links}</ul>"), "https://a.example/")

    # Assert
    assert "- Story 0\n- Story 1\n" in read.text


def test_a_menu_within_the_text_is_left_out() -> None:
    # Arrange
    menu = "".join(f'<li><a href="/{n}">Part {n}</a>' for n in range(12))

    # Act
    read = read_html(page(f"<main><p>{LONG}</p><ul>{menu}</ul><p>{LONG}</p></main>"), SITE)

    # Assert
    assert "Part 3" not in read.text


@pytest.mark.parametrize(
    ("body", "charset", "text"),
    [
        ("नमस्ते".encode(), None, "नमस्ते"),
        ("café".encode("latin-1"), None, "café"),
        ("café".encode("latin-1"), "iso-8859-1", "café"),
        (b"\xef\xbb\xbfcaf\xc3\xa9", "latin-1", "café"),
        ("こんにちは".encode("shift_jis"), "shift_jis", "こんにちは"),
        ('<meta charset="windows-1251">Привет'.encode("cp1251"), None, "Привет"),
        ("café".encode(), "no-such-charset", "café"),
        ("héllo".encode("utf-16"), None, "héllo"),
    ],
)  # fmt: skip
def test_a_page_is_read_in_its_own_letters(body: bytes, charset: str | None, text: str) -> None:
    # Act & Assert
    assert html_text(body, charset).endswith(text)


@pytest.mark.parametrize(
    "broken",
    ["", "<", "<p", "</p></div>", "<a href='", "<table><td>x", "<!DOCTYPE", "&#xFFFFFFFF;",
     "<p>\x00</p>",
     '<base href="http://[">' + '<a href="http://[">x</a>', "<ol start='99999999999999'><li>x",
     '<script type="application/ld+json">{"articleBody": "\\ud800"}</script>'],
)  # fmt: skip
def test_broken_html_is_read_as_far_as_it_goes(broken: str) -> None:
    # Act
    read = read_html(broken, "https://a.example/")

    # Assert
    assert isinstance(read.text, str)


@pytest.mark.parametrize(
    "hostile",
    ["<div>" * 200_000, "<p>" * 200_000, "<table><tr><td>" * 60_000, "<li>" * 200_000,
     "</div>" * 300_000, "<a href='x'>" * 100_000, "<!--" * 200_000, "<" * 500_000,
     "&" * 500_000, f'<p class="{" " * 500_000}">x', '<meta name="a" content="' * 50_000,
     '<script type="application/ld+json">"articleBody": "' + "\\\\" * 200_000],
    ids=["div", "p", "table", "li", "closing", "a", "comment", "lt", "amp", "class", "meta",
         "json"],
)  # fmt: skip
def test_a_page_made_to_be_slow_isnt(hostile: str) -> None:
    # Act
    started = time.perf_counter()
    read_html(hostile, "https://a.example/")
    took = time.perf_counter() - started

    # Assert
    assert took < 8
