"""What was said and done, in the words a conversation that wasn't part of it is told."""

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field

NOTE_LIMIT = 20_000


class Note(BaseModel):
    """One thing said or done. The user's devices tell each other of them."""

    model_config = ConfigDict(frozen=True)

    id: str = Field(max_length=100)
    at: datetime
    text: str = Field(max_length=NOTE_LIMIT)
    # It may hold what other people wrote.
    tainted: bool = False
    # A question with its answer, not something done without the model.
    exchange: bool = False
    # Web addresses the user said yes to: they may be opened (domain/addresses.py).
    opens: tuple[str, ...] = ()
    # Changes the user said yes to that were made: the very same again needs another yes.
    done: tuple[str, ...] = ()
    # The name of the device it happened on. Empty for somebody with one device.
    device: str = Field(default="", max_length=100)
