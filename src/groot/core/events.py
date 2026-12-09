"""Events: every trigger enters Groot as one of these.

A new trigger (phone message, webhook) is a new model here plus a branch in
EventHandler.handle. Clients stay thin.
"""

from typing import Annotated, Literal

from pydantic import BaseModel, Field

from groot.storage.actions import PendingAction


class UserMessage(BaseModel):
    type: Literal["user_message"] = "user_message"
    text: str = Field(min_length=1, max_length=4000)
    client: str = Field(default="unknown", pattern=r"^[a-z0-9_-]{1,32}$")


JobName = Literal["morning_briefing", "mail_alerts", "purge", "reminders"]


class TimerEvent(BaseModel):
    """Fired by the scheduler (Phase 4), or on demand by `groot run-job`."""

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


class EventResult(BaseModel):
    request_id: str
    answer: str
    outcome: str
    proposals: list[Proposal] = []
