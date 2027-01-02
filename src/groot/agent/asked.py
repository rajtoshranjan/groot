"""Did the user ask for this? Decided apart from the conversation.

Two questions come here. Once a conversation has read other people's text (mail,
invites, the screen), a change it wants to make to Groot's own data may be theirs or
the user's (`asked_for`). And what others will see, or what is hard to undo, needs no
card when the user has already ordered exactly that (`ordered`).

Either is asked of the model in a request of its own, with no tools, that is given
only what the user said, what was already known about them and the change itself: never
what other people wrote, so nothing they wrote can answer for the user. The
loop goes ahead on a yes and shows it to the user first on anything else.
"""

import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from groot.agent.prompt import ASKED_INSTRUCTIONS, ORDERED_INSTRUCTIONS, time_context
from groot.domain.permissions import RunState
from groot.domain.text import truncate
from groot.llm.base import BaseLLMProvider, ToolCall, ToolSpec, Usage

# How far back the user's own words go, and how much of each.
EARLIER = 10
WORDS_LIMIT = 1000


def _answers(*names: str) -> dict[str, Any]:
    return {
        "type": "object",
        "properties": {name: {"type": "boolean"} for name in names},
        "required": list(names),
        "additionalProperties": False,
    }


_ASKED = _answers("asked", "theirs")
_ORDERED = _answers("ordered", "expected")


@dataclass(frozen=True)
class Asked:
    # The user's words ask for this change.
    asked: bool
    # What it writes comes from the user, not from something Groot read.
    theirs: bool
    usage: Usage

    @property
    def runs(self) -> bool:
        return self.asked and self.theirs


async def asked_for(
    provider: BaseLLMProvider, call: ToolCall, tool: ToolSpec, state: RunState
) -> Asked:
    """Whether the user asked for exactly this call. Raises LLMError when it can't be told."""
    result = await provider.complete_structured(
        system=ASKED_INSTRUCTIONS,
        prompt=json.dumps(
            {
                "said_earlier": _words(state.said[: state.now_from][-EARLIER:]),
                "said_now": _words(state.said[state.now_from :]),
                "known": state.profile,
                "change": {
                    "tool": tool.name,
                    "does": tool.description,
                    "arguments": call.arguments,
                },
            },
            ensure_ascii=False,
        ),
        schema=_ASKED,
    )
    # Anything but a plain true is a no: the user is then shown the change.
    return Asked(
        asked=result.data.get("asked") is True,
        theirs=result.data.get("theirs") is True,
        usage=result.usage,
    )


@dataclass(frozen=True)
class Ordered:
    # The user's words order this, or a task it is plainly part of.
    ordered: bool
    # Nothing in it would surprise them.
    expected: bool
    usage: Usage

    @property
    def runs(self) -> bool:
        return self.ordered and self.expected


async def ordered(
    provider: BaseLLMProvider, what: Mapping[str, object], state: RunState, now: datetime
) -> Ordered:
    """Whether the user has already told Groot to do `what`, so that asking once more
    would be asking twice. Raises LLMError when it can't be told."""
    earlier, latest = state.orders()
    if not latest:
        # Somebody else may have said it: no words of theirs to go by.
        return Ordered(ordered=False, expected=False, usage=Usage())
    result = await provider.complete_structured(
        system=ORDERED_INSTRUCTIONS,
        prompt=json.dumps(
            {
                "now": time_context(now),
                "said_earlier": _words(earlier[-EARLIER:]),
                "said_now": _words(latest),
                "known": state.profile,
                "about_to": what,
            },
            ensure_ascii=False,
        ),
        schema=_ORDERED,
    )
    return Ordered(
        ordered=result.data.get("ordered") is True,
        expected=result.data.get("expected") is True,
        usage=result.usage,
    )


def _words(said: Sequence[str]) -> list[str]:
    return [truncate(text, WORDS_LIMIT) for text in said]
