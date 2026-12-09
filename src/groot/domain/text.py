"""Text hygiene for anything written by other people or sent off the machine."""

import re

_URL = re.compile(r"(?:https?://|www\.)\S+", re.IGNORECASE)
_MARKDOWN_LINK = re.compile(r"!?\[([^\]]*)\]\([^)]*\)")
_SPACE = re.compile(r"[ \t]+")


def strip_links(text: str) -> str:
    """Remove URLs and markdown links/images, keeping link text.

    Untrusted text loses its links before the model sees it, and outgoing
    notifications lose theirs so no client fetches a preview.
    """
    text = _MARKDOWN_LINK.sub(r"\1", text)
    text = _URL.sub("[link removed]", text)
    return _SPACE.sub(" ", text).strip()


def truncate(text: str, limit: int) -> str:
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"
