"""What the user sent with a question, as the model is given it: what is written in a file as
text, and pictures as pictures (core/attachments.py reads them)."""

import html
import re
from collections.abc import Sequence
from dataclasses import dataclass

from groot.domain.attachments import TEXT_CHARS
from groot.llm.base import ImageInput

# A conversation holds on to this many, for when it has to start its transcript over.
HELD = 10
# About what each costs to read, which is no reason to shorten a conversation.
_CHARS_A_TOKEN, _PICTURE_TOKENS = 4, 1_600
_CLOSES = re.compile(r"</(?=\s*files?\b)", re.IGNORECASE)


@dataclass(frozen=True)
class Attached:
    name: str
    text: str = ""
    picture: ImageInput | None = None
    # There is more in the file than `text`.
    cut: bool = False
    # Why nothing of it could be read.
    problem: str = ""

    @property
    def tokens(self) -> int:
        return len(self.text) // _CHARS_A_TOKEN + (_PICTURE_TOKENS if self.picture else 0)


def pictures(files: Sequence[Attached]) -> list[ImageInput]:
    return [file.picture for file in files if file.picture is not None]


def block(files: Sequence[Attached]) -> str:
    """The files for the model, after the question they came with."""
    if not files:
        return ""
    parts, number = [], 0
    for file in files:
        if file.picture is not None:
            number += 1
            within = f"Picture {number} of those with this message."
        elif file.problem:
            within = f"Not read: {file.problem}. Tell the user."
        else:
            within = _CLOSES.sub("</ ", file.text)
        if file.cut:
            within += (
                f"\n[Only its first {TEXT_CHARS:,} characters or less are here. If the rest "
                "matters, say so: the user can add the file to a workspace.]"
            )
        # Neither a name nor a text can end the block it is in.
        parts.append(f'<file name="{html.escape(file.name)}">\n{within}\n</file>')
    return "\n\n<files>\n" + "\n".join(parts) + "\n</files>"


def sent_with(question: str, files: Sequence[str]) -> str:
    """A question as its conversation remembers it: “what does it say? (with report.pdf)”."""
    return f"{question} (with {', '.join(files)})" if files else question


def looked_at(files: Sequence[str], answer: str) -> str:
    """An answer as the journal keeps it: “(About report.pdf.) Up 4%.”"""
    return f"(About {', '.join(files)}.) {answer}" if files else answer
