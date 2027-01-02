"""Sign-ins that several of the user's devices share.

Some replace what renews them each time: a second device that renews the same one is refused,
and may end it for all. So one device renews them, and the others ask it (core/signins.py).
"""

from collections.abc import Awaitable, Callable
from typing import Protocol, TypeAlias

from groot.errors import AuthError

Renew: TypeAlias = Callable[[], Awaitable[object]]

# What the user is told where a device uses a sign-in that only the others renew.
BORROWED = (
    "Your other devices renew this sign-in, so it stops working here about an hour after they "
    "go off. Sign in on this device, and Groot needs none of them for it."
)


class Renewals(Protocol):
    def renews(self, kind: str, how: Renew) -> None:
        """How this device renews a sign-in when it is due, also for the others."""
        ...

    async def renewed_elsewhere(self, kind: str) -> bool:
        """True once the device that renews it has done so and it is here; False when that is
        this device. Raises AuthError when it can't be renewed for now."""
        ...

    def certain(self) -> bool:
        """Whether every device is there: none can have renewed a sign-in unseen."""
        ...


class LeftToTheService:
    """For a command run beside Groot's service while other devices share its sign-ins."""

    def renews(self, kind: str, how: Renew) -> None:
        return None

    async def renewed_elsewhere(self, kind: str) -> bool:
        raise AuthError("Groot's service renews this sign-in; try again in a moment")

    def certain(self) -> bool:
        return False
