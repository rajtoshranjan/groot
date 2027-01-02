"""Files and pictures the user sends with a question (docs/attachments.md).

They are for that conversation only, in memory: nothing of them is stored or logged but how
many there were. What is in them others may have written, so they taint it as the screen does.
"""

import base64
from typing import Literal, TypeAlias

from pydantic import Base64Bytes, BaseModel, ConfigDict, Field, field_validator

MAX_FILES = 5
FILE_BYTES = 20_000_000
# As base64, which is how it travels.
_ENCODED_CHARS = (FILE_BYTES + 2) // 3 * 4
# What a model takes of one picture. The apps make a larger one smaller before they send it.
PICTURE_BYTES = 3_700_000
# How much of one file the model reads, and of all of them together.
TEXT_CHARS = 60_000
ALL_CHARS = 120_000
NAME_CHARS = 255
# What is asked when something is sent without a word.
WITHOUT_WORDS = "What is this?"

PictureType: TypeAlias = Literal["image/jpeg", "image/png", "image/webp", "image/gif"]


class Attachment(BaseModel):
    """One of them, as a client sends it."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    name: str = Field(min_length=1, max_length=NAME_CHARS)
    data: Base64Bytes = Field(max_length=_ENCODED_CHARS)

    @field_validator("name")
    @classmethod
    def _on_one_line(cls, name: str) -> str:
        return " ".join(name.split()) or "file"

    @classmethod
    def of(cls, name: str, data: bytes) -> "Attachment":
        return cls(name=name[-NAME_CHARS:] or "file", data=base64.b64encode(data))


def picture_type(data: bytes) -> PictureType | None:
    """What kind of picture this is, by how it begins: a name can say anything."""
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if data.startswith((b"GIF87a", b"GIF89a")):
        return "image/gif"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    return None


def is_other_picture(data: bytes) -> bool:
    """A picture of a kind no model takes: HEIC and AVIF, TIFF, BMP."""
    return (data[4:8] == b"ftyp" and data[8:12] in _HEIF) or data.startswith(_OTHERS)


_HEIF = frozenset({b"heic", b"heix", b"hevc", b"mif1", b"msf1", b"avif"})
_OTHERS = (b"II*\x00", b"MM\x00*", b"BM")
