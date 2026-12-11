"""Events: every trigger enters Groot as one of these.

A new trigger (phone message, webhook) is a new model here plus a branch in
EventHandler.handle. Clients stay thin.
"""

from typing import Annotated, Literal

from pydantic import BaseModel, Field

from groot.domain.screen import ScreenCapture
from groot.storage.actions import PendingAction


class UserMessage(BaseModel):
    type: Literal["user_message"] = "user_message"
    text: str = Field(min_length=1, max_length=4000)
    client: str = Field(default="unknown", pattern=r"^[a-z0-9_-]{1,32}$")
    # The front window, sent only when the user pressed the screen hotkey.
    screen: ScreenCapture | None = None
    # Whether the client can type into the user's focused field.
    can_fill: bool = False
    # Start fresh instead of following up on the last conversation.
    new_conversation: bool = False


JobName = Literal["morning_briefing", "mail_alerts", "purge", "reminders"]


class TimerEvent(BaseModel):
    """Fired by the scheduler, or on demand by `groot run-job`."""

    type: Literal["timer"] = "timer"
    job: JobName


type Event = Annotated[UserMessage | TimerEvent, Field(discriminator="type")]


class Proposal(BaseModel):
    """A write the model proposed, shown in full so you can confirm it."""

    id: str
    tool: str
    permission: str
    arguments: dict[str, object]

    @classmethod
    def of(cls, action: PendingAction) -> "Proposal":
        return cls(
            id=action.id,
            tool=action.tool,
            permission=action.permission.value,
            arguments=action.arguments,
        )


class ClientAction(BaseModel):
    """Something the client does on the user's Mac after the answer arrives."""

    kind: Literal["fill"]
    text: str


class EventResult(BaseModel):
    request_id: str
    answer: str
    outcome: str
    proposals: list[Proposal] = []
    client_actions: list[ClientAction] = []
