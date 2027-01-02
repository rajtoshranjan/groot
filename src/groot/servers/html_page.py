"""What a web page says, from its HTML: the text a reader came for.

Headings, paragraphs, lists, tables and code keep their shape. Menus, footers, scripts
and whatever the page hides are left out. Nothing in it is run or fetched, and it takes
nothing but the standard library, so it is the same on a phone.
"""

import codecs
import json
import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from html.parser import HTMLParser
from urllib.parse import urljoin, urlsplit

from groot.domain.text import truncate, visible

# With less than this, what was taken for the page's own text isn't.
ENOUGH = 200
TITLE_CHARS = 300
ABOUT_CHARS = 1_000
MENU_LINKS = 60
# Nested deeper than any page is. What lies below still counts, as part of this.
_DEEPEST = 300
_DATA_CHARS = 500_000
# A row longer than this lays out a page rather than holding values.
_ROW_CHARS = 400

_NEVER_CLOSED = frozenset(
    {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "source"}
    | {"track", "wbr"}
)
_LEFT_OUT = frozenset(
    {"button", "canvas", "dialog", "iframe", "math", "noscript", "object", "script", "select"}
    | {"style", "svg", "template", "textarea"}
)
_HEADINGS = {f"h{level}": level for level in range(1, 7)}
_BLOCKS = frozenset(
    {"address", "article", "aside", "blockquote", "body", "center", "dd", "details", "div", "dl"}
    | {"dt", "fieldset", "figcaption", "figure", "footer", "form", "header", "legend", "li"}
    | {"main", "nav", "ol", "p", "pre", "section", "summary", "table", "tr", "ul", *_HEADINGS}
)
# What ends one that was left open, and how far up that holds.
_ENDS = {
    "li": (frozenset({"li"}), frozenset({"ul", "ol"})),
    "dt": (frozenset({"dt", "dd"}), frozenset({"dl"})),
    "dd": (frozenset({"dt", "dd"}), frozenset({"dl"})),
    "tr": (frozenset({"tr"}), frozenset({"table"})),
    "td": (frozenset({"td", "th"}), frozenset({"tr", "table"})),
    "th": (frozenset({"td", "th"}), frozenset({"tr", "table"})),
}
_AROUND = frozenset({"aside", "footer", "nav"})
_AROUND_ROLES = frozenset(
    {"banner", "complementary", "contentinfo", "dialog", "navigation", "search"}
)
_HIDDEN_STYLE = re.compile(r"display\s*:\s*none|visibility\s*:\s*hidden")
_FONT_SIZE = re.compile(r"font-size\s*:\s*(?:(\d*\.?\d+)\s*)?([a-z%]*)")
# A size that goes by the one around it: of nothing it is nothing.
_RELATIVE = frozenset({"%", "em", "ex", "ch", "inherit", "larger", "smaller", "unset"})
_HIDDEN_CLASS = re.compile(
    r"(?:^|\s)(?:headerlink|mw-editsection|noprint|screen-reader-text|sr-only|visually-?hidden)(?:\s|$)"
)
_SPACE = re.compile(r"\s+")
_CHARSET = re.compile(rb"<meta[^>]{0,200}?charset\s*=\s*[\"']?\s*([\w-]+)", re.IGNORECASE)
_DATED = {
    "published": re.compile(r'"datePublished"\s*:\s*"([^"]{4,40})"'),
    "changed": re.compile(r'"dateModified"\s*:\s*"([^"]{4,40})"'),
}
_DAY = re.compile(r"\d{4}-\d{2}-\d{2}")
_BODY = re.compile(r'"articleBody"\s*:\s*("(?:[^"\\]|\\.)*")')


@dataclass(frozen=True)
class HtmlPage:
    title: str
    # What the page says it is about, for one whose text isn't there.
    about: str
    # Days, as "2026-12-09". Empty when it doesn't say.
    published: str
    changed: str
    text: str
    # The same with where each link leads, and the menus at the end.
    linked: str


def read_html(source: str, base: str = "") -> HtmlPage:
    """`base`: the page's own address, for links that don't give a full one."""
    reader = _Reader(base)
    reader.feed(source)
    reader.close()
    reader.end()
    blocks = _own_text(reader.blocks)
    text = _written(blocks)
    data = "".join(reader.data)
    if len(text) < ENOUGH and len(body := _body(data)) > len(text):
        text = body
        blocks = [_Block("p", text, text)]
    title = reader.meta.get("og:title") or " ".join("".join(reader.title).split())
    about = reader.meta.get("description") or reader.meta.get("og:description", "")
    return HtmlPage(
        title=truncate(visible(title), TITLE_CHARS),
        about=truncate(visible(about), ABOUT_CHARS),
        published=_day(reader.meta.get("article:published_time", ""), "published", data),
        changed=_day(reader.meta.get("article:modified_time", ""), "changed", data),
        text=text,
        linked=_with_menus(_written(blocks, linked=True), reader.blocks, blocks),
    )


def _body(data: str) -> str:
    """The article as the page gives it to search engines, or nothing."""
    found = _BODY.search(data)
    try:
        return visible(json.loads(found[1], strict=False)).strip() if found else ""
    except ValueError:
        return ""


def _day(said: str, kind: str, data: str) -> str:
    found = _DAY.match(said) or _DAY.match("".join(_DATED[kind].findall(data)[:1]))
    return found[0] if found else ""


def html_text(body: bytes, charset: str | None = None) -> str:
    """The source of a page, by the character set it names or else the likeliest."""
    for mark, marked in ((codecs.BOM_UTF8, "utf-8-sig"), (codecs.BOM_UTF16_LE, "utf-16")):
        if body.startswith(mark):
            return body.decode(marked, "replace")
    named = _CHARSET.search(body[:4_096])
    for name in (charset, named[1].decode("ascii") if named else None, "utf-8"):
        try:
            if name:
                return body.decode(name)
        except (LookupError, UnicodeDecodeError):
            continue
    # Whatever isn't UTF-8 and doesn't say so is mostly an old page from the West.
    return body.decode("cp1252", "replace")


@dataclass(frozen=True)
class _Block:
    kind: str
    text: str
    linked: str
    # How many of its characters lead somewhere.
    links: int = 0
    main: bool = False
    around: bool = False


@dataclass
class _Open:
    tag: str
    hidden: bool = False
    # Its letters have no size. What is in it shows again with a size of its own.
    sizeless: bool = False
    around: bool = False
    main: bool = False
    # How deep in lists it is, and how many items a numbered one has had.
    lists: int = 0
    items: int | None = None


@dataclass
class _Reader(HTMLParser):
    """Goes through the page once and keeps a block for each piece of text."""

    base: str
    blocks: list[_Block] = field(default_factory=list)
    title: list[str] = field(default_factory=list)
    meta: dict[str, str] = field(default_factory=dict)
    # What the page tells search engines, as JSON.
    data: list[str] = field(default_factory=list)

    def __post_init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self._open = [_Open("")]
        self._deeper = 0
        # The words of the block being read, each with where it leads.
        self._words: list[tuple[str, str]] = []
        self._kind = "p"
        self._href = ""
        self._reads_data = False
        self._data_size = 0

    # From the parser

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        given = {name: value or "" for name, value in attrs}
        if tag in _NEVER_CLOSED:
            self._single(tag, given)
            return
        self._end_what_was_left_open(tag)
        if tag in _BLOCKS and not self._kept_whole():
            self._flush()
        if len(self._open) >= _DEEPEST:
            self._deeper += 1
            return
        opened = self._opened(tag, given)
        self._open.append(opened)
        if opened.hidden:
            self._reads_data = tag == "script" and "ld+json" in given.get("type", "")
            return
        match tag:
            case "a":
                self._href = self._leads_to(given.get("href", ""))
            case "td" | "th":
                self._words.append(("\t", ""))
            case "tr":
                self._kind = "tr"
            case "pre" if not self._kept_whole():
                self._kind = "pre"
            case "dt" | "dd" if not self._kept_whole():
                self._kind = "dl"
            case "li" if not self._kept_whole():
                self._kind = self._item()
            case _ if tag in _BLOCKS and self._kept_whole():
                self._words.append(("\n", ""))
            case _ if tag in _HEADINGS:
                self._kind = tag

    def handle_endtag(self, tag: str) -> None:
        if self._deeper and tag not in _NEVER_CLOSED:
            self._deeper -= 1
            return
        at = next((n for n in range(len(self._open) - 1, 0, -1) if self._open[n].tag == tag), 0)
        if at:
            self._close(at)

    def handle_data(self, data: str) -> None:
        top = self._open[-1]
        if top.hidden:
            if self._reads_data and self._data_size < _DATA_CHARS:
                self.data.append(data)
                self._data_size += len(data)
        elif top.tag == "title":
            self.title.append(data)
        elif not top.sizeless:
            # Only <br> breaks a line, but for code.
            self._words.append((data if self._kind == "pre" else _SPACE.sub(" ", data), self._href))

    def end(self) -> None:
        self._close(1)
        self._flush()

    # Keeping track

    def _single(self, tag: str, given: dict[str, str]) -> None:
        if tag == "br":
            self._words.append(("\n", ""))
        elif tag == "hr":
            self._flush()
        elif tag == "base":
            self.base = self._leads_to(given.get("href", "")) or self.base
        elif tag == "meta":
            name = given.get("property") or given.get("name") or given.get("itemprop", "")
            self.meta.setdefault(name.lower(), given.get("content", "").strip())

    def _opened(self, tag: str, given: dict[str, str]) -> _Open:
        above = self._open[-1]
        role = given.get("role", "").lower()
        main = above.main or tag in ("main", "article") or role == "main"
        return _Open(
            tag,
            hidden=above.hidden or tag in _LEFT_OUT or _is_hidden(tag, given),
            sizeless=_is_sizeless(given.get("style", "").lower(), above.sizeless),
            around=above.around
            or tag in _AROUND
            or role in _AROUND_ROLES
            or (tag == "header" and not main),
            main=main,
            lists=above.lists + (tag in ("ul", "ol")),
            items=_first(given.get("start", "")) if tag == "ol" else None,
        )

    def _end_what_was_left_open(self, tag: str) -> None:
        ends, within = _ENDS.get(tag, (frozenset[str](), frozenset[str]()))
        for at in range(len(self._open) - 1, 0, -1):
            opened = self._open[at].tag
            # A paragraph ends where any other block begins.
            if opened in ends or (opened == "p" and tag in _BLOCKS):
                self._close(at)
                if opened != "p":
                    return
            elif opened in within or (not ends and opened in _BLOCKS):
                return

    def _close(self, at: int) -> None:
        """Ends every element from `at` in."""
        for closed in reversed(self._open[at:]):
            self._open.pop()
            if closed.tag == "a":
                self._href = ""
            if closed.tag in ("tr", "pre") or (closed.tag in _BLOCKS and not self._kept_whole()):
                self._flush(closed)
            self._reads_data = False

    def _kept_whole(self) -> bool:
        """In a row of a table or in code, a block is only a new line."""
        return self._kind in ("tr", "pre")

    def _item(self) -> str:
        """`li` with how deep it is, and its number in a numbered list."""
        holder = next((one for one in reversed(self._open) if one.tag in ("ul", "ol")), None)
        if holder is None:
            return "li:1:-"
        mark = "-"
        if holder.items is not None:
            mark = f"{holder.items}."
            holder.items += 1
        return f"li:{min(holder.lists, 4)}:{mark}"

    def _leads_to(self, href: str) -> str:
        """The full address of a link, or nothing for one that leads nowhere else."""
        href = href.strip()
        if not href or href.startswith("#"):
            return ""
        try:
            target = urljoin(self.base, href)
            parts = urlsplit(target)
        except ValueError:
            return ""
        if parts.scheme not in ("http", "https") or not parts.hostname or parts.username:
            return ""
        return "".join(target.split()).replace("(", "%28").replace(")", "%29")

    def _flush(self, of: _Open | None = None) -> None:
        """Ends the block that is being read."""
        words, self._words = self._words, []
        kind, self._kind = self._kind, "p"
        where = of or self._open[-1]
        text = _joined(((word, "") for word, _ in words), kind)
        if text:
            self.blocks.append(
                _Block(
                    kind,
                    text,
                    _joined(words, kind),
                    links=sum(len(word.strip()) for word, href in words if href),
                    main=where.main,
                    around=where.around,
                )
            )


def _first(start: str) -> int:
    return int(start) if start.isdecimal() and len(start) < 7 else 1


def _is_hidden(tag: str, given: dict[str, str]) -> bool:
    return (
        "hidden" in given
        or given.get("aria-hidden", "").lower() == "true"
        or bool(_HIDDEN_STYLE.search(given.get("style", "").lower()))
        or bool(_HIDDEN_CLASS.search(given.get("class", "")))
        # Wikipedia's [12].
        or (tag == "sup" and "reference" in given.get("class", ""))
    )


def _is_sizeless(style: str, above: bool) -> bool:
    sizes = _FONT_SIZE.findall(style)
    if not sizes:
        return above
    number, unit = sizes[-1]
    if number and float(number) == 0:
        return True
    return above and unit in _RELATIVE


def _joined(words: Iterable[tuple[str, str]], kind: str) -> str:
    """The words of a block as one text, a link as [its words](where it leads)."""
    parts: list[str] = []
    leads = ""
    label: list[str] = []

    def end_link() -> None:
        said = "".join(label)
        inner = " ".join(said.split())
        if inner:
            before = " " if said[0].isspace() else ""
            after = " " if said[-1].isspace() else ""
            inner = inner.replace("[", "(").replace("]", ")")
            parts.append(f"{before}[{inner}]({leads}){after}")
        label.clear()

    for word, href in words:
        if href != leads:
            if leads:
                end_link()
            leads = href
        (label if leads else parts).append(word)
    if leads:
        end_link()
    text = visible("".join(parts))
    if kind == "pre":
        return text.strip("\n").rstrip()
    if kind == "tr":
        return _row(text)
    lines = (" ".join(line.split()) for line in text.split("\n"))
    return "\n".join(line for line in lines if line)


def _row(text: str) -> str:
    """A row of a table: its cells side by side, or their lines when it lays out a page."""
    if len(text) <= _ROW_CHARS:
        cells = [" ".join(cell.split()) for cell in text.split("\t")]
        return " | ".join(cells[1:] if not cells[0] else cells) if any(cells) else ""
    lines = (" ".join(line.split()) for line in re.split(r"[\t\n]", text))
    return "\n".join(line for line in lines if line)


def _size(blocks: Iterable[_Block]) -> int:
    return sum(len(block.text) for block in blocks)


def _own_text(blocks: Sequence[_Block]) -> list[_Block]:
    """What the page is about, without what every page of that site has around it."""
    body = [block for block in blocks if not block.around]
    main = [block for block in body if block.main]
    if _size(main) >= max(ENOUGH, _size(body) // 4):
        return _without_menus(main)
    if _size(body) < ENOUGH:
        return list(blocks)
    return _without_menus(body)


def _without_menus(blocks: list[_Block]) -> list[_Block]:
    """Leaves out long runs of short links, unless a list of links is what the page is."""
    kept: list[_Block] = []
    run: list[_Block] = []
    for block in [*blocks, _Block("p", "x" * 100, "")]:
        if len(block.text) < 40 and block.links >= 0.8 * len(block.text):
            run.append(block)
            continue
        if len(run) < 6:
            kept += run
        run = []
        kept.append(block)
    kept.pop()
    return kept if _size(kept) >= _size(blocks) // 2 else blocks


def _written(blocks: Sequence[_Block], *, linked: bool = False) -> str:
    parts: list[str] = []
    before = ""
    for block in blocks:
        text = block.linked if linked else block.text
        kind, _, item = block.kind.partition(":")
        if kind in _HEADINGS:
            text = f"{'#' * _HEADINGS[kind]} {' '.join(text.split())}"
        elif kind == "li":
            depth, _, mark = item.partition(":")
            text = f"{'  ' * (int(depth) - 1)}{mark} {text}"
        elif kind == "pre":
            text = f"```\n{text}\n```"
        listed = kind in ("li", "tr", "dl")
        # A heading or a paragraph is there twice for small screens; a row may be two purchases.
        if parts and text == parts[-1] and not listed:
            continue
        together = kind == before and listed
        if parts:
            parts.append("\n" if together else "\n\n")
        parts.append(text)
        before = kind
    return "".join(parts)


def _with_menus(text: str, blocks: Sequence[_Block], own: Sequence[_Block]) -> str:
    """Where else on that site one could go, for what the page itself doesn't hold."""
    inside = set(map(id, own))
    links = dict.fromkeys(
        link
        for block in blocks
        if id(block) not in inside
        for link in re.findall(r"\[[^\[\]]+\]\([^()\s]+\)", block.linked)
        if link not in text
    )
    if not links:
        return text
    menu = "\n".join(f"- {link}" for link in list(links)[:MENU_LINKS])
    return f"{text}\n\n# Elsewhere on this site\n\n{menu}"
