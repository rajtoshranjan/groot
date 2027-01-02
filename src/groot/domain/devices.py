"""The user's devices: who they are, how to reach them and what they say to each other.

A device is known by its public key, which is its address too. Everything here comes from
another machine at some point, so sizes are limited and names are made safe to show.
"""

import base64
import json
from datetime import datetime
from enum import StrEnum
from typing import Annotated, Any, Protocol, TypeAlias

from pydantic import BaseModel, BeforeValidator, ConfigDict, Field, ValidationError

from groot.domain.text import truncate
from groot.errors import DeviceError

# How the devices talk. Raised when one with an earlier Groot couldn't safely belong with one
# that has this: up to 1, one that was removed erased all it had.
FORMAT = 2
NAME_LIMIT = 60
CODE_PREFIX = "groot-"
NOT_A_CODE = "that isn't a code for adding a device; copy the whole line Groot showed you"

DeviceId: TypeAlias = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]
# One question or answer between devices.
Message: TypeAlias = dict[str, Any]


def clean_name(value: object) -> str:
    """A name as it can be shown anywhere, a terminal included."""
    text = "".join(c for c in str(value) if c.isprintable())
    return truncate(" ".join(text.split()), NAME_LIMIT) or "Unnamed"


Name: TypeAlias = Annotated[str, BeforeValidator(clean_name)]


class _Frozen(BaseModel):
    model_config = ConfigDict(frozen=True)


class Contact(_Frozen):
    """Where a device was last found. Only a hint: its key says whether it is the one."""

    relay: str = Field(default="", max_length=300)
    addresses: tuple[Annotated[str, Field(max_length=100)], ...] = Field(default=(), max_length=32)


class About(_Frozen):
    """What a device says about itself."""

    name: Name
    system: Name
    contact: Contact = Contact()
    # The random name its data goes by (storage/this_device.py): whose work something is.
    here: str = Field(default="", max_length=32)
    # One that runs on a battery is more often off than one that doesn't.
    battery: bool = False
    # Whether the user lets it be the master, and lets it take work from the others.
    leads: bool = True
    takes_work: bool = True
    # Whether it can show a notification.
    shows: bool = False
    # What not every device can do, such as starting an agent, by name.
    can: tuple[Annotated[str, Field(max_length=60)], ...] = Field(default=(), max_length=100)


class WaitingRun(_Frozen):
    """An agent run that waits for a device that can do it."""

    id: str
    title: str
    # What the device must have, in words.
    needs: str
    asked: datetime


class Device(About):
    id: DeviceId
    added_at: datetime
    # When it last answered, as far as was kept.
    seen_at: datetime | None = None


class Claim(_Frozen):
    """Who is the master, as far as a device knows (core/master.py)."""

    term: int = Field(ge=0, le=2**53)
    holder: str = Field(max_length=32)
    stale: bool = False
    # Which sign-ins it has the newest of all the same.
    fresh: tuple[Annotated[str, Field(max_length=200)], ...] = Field(default=(), max_length=200)
    # Seconds since that device was in touch with it. None: it wasn't.
    seen_ago: float | None = Field(default=None, ge=0)


class Hello(_Frozen):
    """What two devices tell each other every few seconds: themselves, and whom they know.
    A device once removed stays so: its key never counts again."""

    me: About
    devices: tuple[Device, ...] = Field(default=(), max_length=100)
    removed: tuple[DeviceId, ...] = Field(default=(), max_length=10_000)
    master: Claim | None = None
    # Tells one state of the conversation from another (core/talks.py). Empty: none goes on.
    talk: str = Field(default="", max_length=100)


class Invitation(_Frozen):
    """What the code for adding a device holds: whom to reach, and a secret that shows the
    newcomer was given it."""

    device: DeviceId
    secret: str = Field(min_length=20, max_length=100)
    contact: Contact = Contact()

    @property
    def code(self) -> str:
        packed = json.dumps(self.model_dump(mode="json"), separators=(",", ":")).encode()
        return CODE_PREFIX + base64.urlsafe_b64encode(packed).decode().rstrip("=")

    @classmethod
    def read(cls, code: str) -> "Invitation":
        # Pasted from a terminal or a chat, it may have been broken into lines.
        packed = "".join(code.split())
        if not packed.startswith(CODE_PREFIX):
            raise DeviceError(NOT_A_CODE)
        packed = packed.removeprefix(CODE_PREFIX)
        try:
            raw = base64.b64decode(packed + "=" * (-len(packed) % 4), altchars=b"-_", validate=True)
            return cls.model_validate_json(raw)
        except (ValueError, ValidationError):
            raise DeviceError(NOT_A_CODE) from None


class Admission(StrEnum):
    """Whether a device that connects is heard."""

    YES = "yes"
    UNKNOWN = "unknown"
    REMOVED = "removed"


class Answers(Protocol):
    """Who answers what other devices ask (core/devices.py)."""

    def admit(self, device: str) -> Admission:
        """Asked with the key a device has proved to hold, before anything it sent is read."""
        ...

    async def answer(self, device: str, message: Message) -> Message: ...


class Line(Protocol):
    """The connection to the other devices (integrations/iroh)."""

    @property
    def id(self) -> str: ...

    async def contact(self) -> Contact: ...

    async def ask(
        self, device: str, contact: Contact, message: Message, *, wait: float
    ) -> Message: ...

    def hang_up(self, device: str) -> None: ...

    async def close(self) -> None: ...


class Follower:
    """Told of who comes and goes (core/devices.py). Never holds anything up."""

    def says(self) -> dict[str, Any]:
        """What this device adds to its hellos."""
        return {}

    def heard(self, device: str, hello: Hello) -> None:
        """A device was in touch just now: every few seconds while it is there."""

    def caught_up(self, device: str, since: datetime) -> None:
        """All that a device had when it was asked, at `since`, is here now."""

    def signed_in(self, kind: str) -> None:
        """The user signed in to one of their accounts on this device: the one renewed by
        that name (core/signins.py)."""

    def dropped(self, device: str) -> None:
        """A device is no longer one of the user's."""

    def welcomes(self) -> None:
        """The user let a device in here."""

    async def joins(self) -> None:
        """This device is about to join others."""

    async def left(self) -> None:
        """This device went its own way, with all it has."""

    async def alone(self) -> None:
        """There is no other device any more."""

    async def removed(self) -> None:
        """The user took this device off the list on another one. What is on it stays."""


class OpenLine(Protocol):
    async def __call__(self, key: bytes, answers: Answers) -> Line: ...
