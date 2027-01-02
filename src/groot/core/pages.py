"""What follows the user's yes to a web address the model put together.

Once it has read other people's text, Groot opens by itself only an address somebody
named (domain/addresses.py). Any other waits on a card. A yes to that is a yes to go on:
the address counts as named from then on, and the question it was for is answered with it.
"""

import html
import json
from datetime import datetime

from groot.core.actions import Follow
from groot.core.handler import EventHandler
from groot.domain.permissions import PermissionLevel
from groot.storage.actions import PendingAction
from groot.tools.hub import RegisteredTool, ToolHub


def after_opening(hub: ToolHub, handler: EventHandler) -> dict[str, Follow]:
    def of(tool: RegisteredTool) -> Follow:
        async def go_on(action: PendingAction, said: str, now: datetime) -> str:
            # The model reads the page itself, as it would any other: what it said just now
            # only shows that it can be opened.
            called = html.escape(json.dumps(action.arguments, ensure_ascii=False))
            return await handler.go_on(
                action.id,
                f"The user said yes to action {action.id}: call {action.tool} with {called}.",
                opens=tool.server.opens(action.arguments),
                now=now,
            )

        return go_on

    return {
        tool.spec.name: of(tool)
        for tool in hub.registered()
        if tool.server.addresses and tool.permission is PermissionLevel.READ
    }
