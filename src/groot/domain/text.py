"""Text hygiene for anything written by other people or sent off the machine."""

import re

LINK_REMOVED = "[link removed]"
_URL = re.compile(r"(?:https?://|www\.)\S+", re.IGNORECASE)
# Nothing in it may span another bracket, or a long text of them would take forever.
_MARKDOWN_LINK = re.compile(r"!?\[([^\[\]]*)\]\((?:[^()]|\([^()]*\))*\)")
_SPACE = re.compile(r"[ \t]+")
# Characters nobody sees: what a sender hid from the reader, and the filling of a preview.
_HIDDEN = re.compile(
    r"[\u00ad\u034f\u061c\u115f\u1160\u17b4\u17b5\u180b-\u180e\u200b\u200e\u200f\u202a-\u202e"
    r"\u2060-\u206f\u3164\ufe00-\ufe0e\ufeff\uffa0\ufff9-\ufffb\U000e0000-\U000e0fff]"
    # These two join letters in Hindi, and emoji: between spaces they are only filling. A
    # long run of them is looked at once, not again from each of its characters.
    r"|(?<!\S)[\u200c\u200d]+|(?<![\u200c\u200d])[\u200c\u200d]++(?!\S)"
    r"|[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]"
)
_PASSAGE_CHARS = 1_500
_EMAIL = re.compile(r"^[^@\s<>,;]+@[^@\s<>,;]+\.[^@\s<>,;]+$")


def strip_links(text: str) -> str:
    """Remove URLs and markdown links/images, keeping link text.

    Untrusted text loses its links before the model sees it, and outgoing
    notifications lose theirs so no client fetches a preview.
    """
    return _SPACE.sub(" ", unlinked(text)).strip()


def unlinked(text: str) -> str:
    """The same with every space and tab as it was, for a text in which they hold a table."""
    # A picture may be inside a link.
    for _ in range(2):
        text = _MARKDOWN_LINK.sub(r"\1", text)
    return _URL.sub(LINK_REMOVED, text)


def visible(text: str) -> str:
    """The text as a reader sees it: without what is hidden in it, and with plain line ends."""
    return _HIDDEN.sub("", text.replace("\r\n", "\n").replace("\r", "\n")).replace("\xa0", " ")


def truncate(text: str, limit: int) -> str:
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def page_of(text: str, page: int, size: int) -> tuple[str, int]:
    """One page of a long text, and how many there are. A page ends where a paragraph, a
    line or at least a word does, and the same text always has the same pages."""
    starts = [0]
    while len(text) - starts[-1] > size:
        start = starts[-1]
        ends = (text.rfind(end, start + size // 2, start + size) for end in ("\n\n", "\n", " "))
        starts.append(next((end for end in ends if end > 0), start + size))
    if not 1 <= page <= len(starts):
        return "", len(starts)
    end = starts[page] if page < len(starts) else len(text)
    # A row of a table may begin with an empty cell.
    return text[starts[page - 1] : end].strip(" \n"), len(starts)


def passages(text: str, words: str) -> str:
    """The parts of a long text that have all of these words, each with the heading it is
    under. Empty when none has."""
    wanted = words.casefold().split()
    found: list[str] = []
    heading = ""
    for paragraph in re.split(r"\n{2,}", text):
        if re.match(r"#{1,6} ", paragraph):
            heading = paragraph
        # A PDF has no paragraphs, only pages.
        _, parts = page_of(paragraph, 1, _PASSAGE_CHARS)
        for number in range(1, parts + 1):
            part, _ = page_of(paragraph, number, _PASSAGE_CHARS)
            if not all(word in part.casefold() for word in wanted):
                continue
            if heading and heading not in found[-2:] and heading != part:
                found.append(heading)
            found.append(part)
    return "\n\n".join(found)


def same_words(one: str, other: str) -> bool:
    """Whether two titles read the same, whatever their case and spacing."""
    return _plain(one) == _plain(other)


def _plain(text: str) -> str:
    return " ".join(text.split()).casefold()


def is_email(value: str) -> bool:
    """A plain address like ariel@example.com: no name, brackets or lists."""
    return bool(_EMAIL.match(value))
