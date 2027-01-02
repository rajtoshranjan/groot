"""Which web addresses a conversation may open by itself.

An address can carry something out: `https://example.com/?d=what-groot-just-read`. Before
Groot has read anything by other people, nobody is there to make it do that. Afterwards it
opens by itself only an address somebody else put into words, letter for letter: the user,
what they showed of their screen, or a website and a search that were read (a link found
there). One the model puts together is shown to the user first. So is one the model wrote
itself before it turned up in a result: what a tool repeats, nobody has named.
"""

import html
import re
import string
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
from urllib.parse import quote, urlsplit

# A long page has a few hundred. The oldest go first.
MAX_NAMED = 1_000
# Past this many of its own, a conversation learns no more from what it reads.
MAX_WRITTEN = 2_000
# A longer one is never taken for named.
MAX_CHARS = 2_000

_ADDRESS = re.compile(r"(?:https?://|\bwww\.)[^\s<>\"'`\\|^{}]+", re.IGNORECASE)
# As people write one, and as a browser shows it: example.com/page.
# A name's letters may come in parts: a Hindi vowel sign is no letter to Python.
_LETTER = r"[^\s\d.,;:!?/#@&=+*%$~_()\[\]<>\"'`\\|^{}“”…-]"
_LABEL = rf"(?:{_LETTER}|\d)(?:{_LETTER}|[\d-]){{0,62}}"
_BARE = re.compile(
    rf"(?<![\w@./-])(?:{_LABEL}\.)+{_LETTER}{{2,24}}(?![\w@-])(?::\d{{2,5}})?"
    r"(?:[/?#][^\s<>\"'`\\|^{}]*)?"
)
_PAIRS = {")": "(", "]": "["}


@dataclass(frozen=True)
class Addresses:
    """Those of one conversation. Each change makes a new one, so two conversations that
    came from the same one can share it."""

    named: tuple[str, ...] = ()
    # What the model wrote before anybody named it.
    written: tuple[str, ...] = ()

    def knows(self, address: str, said: Iterable[str] = ()) -> bool:
        """Whether somebody else named it. What the user `said` always counts."""
        wanted = plain(address)
        if not wanted:
            return False
        return wanted in self.named or any(wanted in found_in(text, bare=True) for text in said)

    def writing(self, arguments: Mapping[str, object]) -> "Addresses":
        """The model is about to call a tool with these."""
        own = [
            address
            for text in _texts(arguments)
            for address in found_in(text, bare=True)
            if address not in self.named
        ]
        return replace(self, written=_with(self.written, own)) if own else self

    def reading(self, text: str, *, bare: bool = False) -> "Addresses":
        """The model is shown this, and others wrote it. `bare`: also example.com/page."""
        if len(self.written) >= MAX_WRITTEN:
            return self
        written = set(self.written)
        return self.opening(a for a in found_in(text, bare=bare) if a not in written)

    def opening(self, addresses: Iterable[str]) -> "Addresses":
        """These may be opened from now on: opening one again tells nobody more."""
        new = [address for given in addresses if (address := plain(given))]
        return replace(self, named=_with(self.named, new)[-MAX_NAMED:]) if new else self


def plain(address: str) -> str:
    """An address as it goes out, without what makes no difference. Empty for none.

    Nothing else is made alike: how a named one is written (which letters are %-encoded,
    how many slashes end it) could otherwise carry something out as well."""
    address = address.strip().strip("<>")
    if "://" not in address:
        address = f"https://{address}"
    try:
        parts = urlsplit(address)
        host, port = (parts.hostname or "").removeprefix("www."), parts.port
    except ValueError:
        return ""
    if not host or parts.scheme.lower() not in ("http", "https") or len(address) > MAX_CHARS:
        return ""
    if parts.username is not None or parts.password is not None:
        return ""
    where = host if port in (None, 80, 443) else f"{host}:{port}"
    query = f"?{parts.query}" if parts.query else ""
    return quote(where + parts.path.removesuffix("/") + query, safe=string.punctuation)


def found_in(text: str, *, bare: bool = False) -> list[str]:
    """The addresses in a text, each as `plain` writes it."""
    # As JSON and as HTML may write them.
    text = html.unescape(text.replace("\\/", "/").replace("\\u0026", "&"))
    found = [match[0] for match in _ADDRESS.finditer(text)]
    if bare:
        found += [match[0] for match in _BARE.finditer(text)]
    return list(dict.fromkeys(address for part in found if (address := plain(_trimmed(part)))))


def _trimmed(address: str) -> str:
    """Without what belongs to the sentence or the link around it."""
    opened: list[str] = []
    for at, char in enumerate(address):
        if char in _PAIRS.values():
            opened.append(char)
        elif char in _PAIRS and (not opened or opened.pop() != _PAIRS[char]):
            address = address[:at]
            break
    return address.rstrip(".,;:!?*_~…“”\u2018\u2019\u3001\u3002")


def _texts(value: object) -> Iterable[str]:
    match value:
        case str():
            yield value
        case Mapping():
            for part in value.values():
                yield from _texts(part)
        case Sequence():
            for part in value:
                yield from _texts(part)


def _with(kept: tuple[str, ...], more: Iterable[str]) -> tuple[str, ...]:
    return tuple(dict.fromkeys((*kept, *more)))
