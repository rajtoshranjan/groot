"""What the agent loop is given so that a change the user already said yes to needs no card.

The loop proposes every change others can see, as before. Whoever keeps the proposals runs
one the user has already approved, by a rule or in the words they asked with, exactly as
it would after a click (core/actions.py).
"""

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import datetime
from typing import TypeAlias

from groot.domain.permissions import MAY_BE_APPROVED
from groot.storage.actions import PendingAction
from groot.tools.hub import RegisteredTool


@dataclass(frozen=True)
class CarriedOut:
    """What came of a change that ran without a click."""

    content: str
    failed: bool = False


# Given the proposal, why it needs no click (`ASKED`, or a rule's id) and the time. None: it
# can't run now, and waits for the user like any other.
CarryOut: TypeAlias = Callable[[PendingAction, str, datetime], Awaitable[CarriedOut | None]]


def may_be_approved(tool: RegisteredTool) -> bool:
    """Whether the user can let this tool's changes run without a click: never one that moves
    something in the world, nor what Groot saves for itself."""
    return not tool.internal and tool.permission in MAY_BE_APPROVED
