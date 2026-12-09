"""What the helper captured of the user's front window, when they asked it to.

Everything here was written by someone else (a web page, a mail, a chat), so a
run that carries it starts tainted, exactly like one that read mail.
"""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

TEXT_LIMIT = 20_000
# A 1568-pixel JPEG is well under this once base64-encoded.
IMAGE_LIMIT = 8_000_000


class ScreenCapture(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    app: str = Field(min_length=1, max_length=200)
    title: str = Field(default="", max_length=500)
    text: str = Field(default="", max_length=TEXT_LIMIT)
    image_base64: str | None = Field(default=None, max_length=IMAGE_LIMIT)
    image_media_type: Literal["image/jpeg", "image/png"] = "image/jpeg"
