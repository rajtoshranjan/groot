"""Opens what the user sent with a question, for the model to read.

One that can't be read doesn't stop the question: the model is told why, and says so.
"""

import asyncio
import base64
from collections.abc import Sequence

from groot.agent.files import Attached
from groot.domain.attachments import (
    ALL_CHARS,
    PICTURE_BYTES,
    TEXT_CHARS,
    Attachment,
    is_other_picture,
    picture_type,
)
from groot.errors import ToolError
from groot.llm.base import ImageInput
from groot.servers.documents import text_in


async def opened(files: Sequence[Attachment]) -> list[Attached]:
    # A long PDF takes a while, and others are asking meanwhile.
    return await asyncio.to_thread(_open, files) if files else []


def _open(files: Sequence[Attachment]) -> list[Attached]:
    read: list[Attached] = []
    left = ALL_CHARS
    for file in files:
        read.append(one := _read(file, min(left, TEXT_CHARS)))
        left -= len(one.text)
    return read


def _read(file: Attachment, limit: int) -> Attached:
    if not file.data:
        return Attached(file.name, problem="it is empty")
    if kind := picture_type(file.data):
        if len(file.data) > PICTURE_BYTES:
            megabytes = PICTURE_BYTES / 1_000_000
            return Attached(file.name, problem=f"a picture may be at most {megabytes:.1f} MB")
        return Attached(
            file.name, picture=ImageInput(kind, base64.b64encode(file.data).decode("ascii"))
        )
    if is_other_picture(file.data):
        return Attached(file.name, problem="send a picture as JPEG or PNG")
    if limit <= 0:
        return Attached(file.name, problem="the files before it are too long already")
    try:
        text = text_in(file.data, file.name, limit + 1)
    except ToolError as exc:
        return Attached(file.name, problem=str(exc))
    return Attached(file.name, text[:limit], cut=len(text) > limit)
