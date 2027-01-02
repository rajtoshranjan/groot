"""What the user's other devices do for the tools of this one (core/work.py)."""

from collections.abc import Mapping
from dataclasses import dataclass
from typing import TYPE_CHECKING, Protocol

if TYPE_CHECKING:
    from groot.tools.hub import CallResult, RegisteredTool


@dataclass(frozen=True)
class RanThere:
    """How a made tool's run on another device ended: what the model is told, and the
    value itself."""

    content: str
    is_error: bool
    value: object = None


class Elsewhere(Protocol):
    """Every method raises ToolError, in words for the user, when it can't be done."""

    def missing(self, tool: "RegisteredTool") -> str | None:
        """Why nobody can run the tool right now. None: a device that can is there."""
        ...

    def comes_back(self, tool: "RegisteredTool") -> bool:
        """Whether a device that can run the tool is only away for now."""
        ...

    async def call(
        self, tool: "RegisteredTool", arguments: dict[str, object], *, whole: bool, confirmed: str
    ) -> "CallResult":
        """Runs one call where the server is. `confirmed`: the proposal the user said yes to."""
        ...

    def is_there(self, device: str) -> bool:
        """Whether the device by that name of its data can be asked right now."""
        ...

    async def run_made(
        self, device: str, tool_id: str, arguments: Mapping[str, object], *, tainted: bool
    ) -> RanThere:
        """Runs a made tool whole on the device whose folders it reads."""
        ...
