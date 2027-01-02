"""How things are done for this user: what the model is told of its skills, and working out
a new one from what was just done.

The model sees each skill's title and when it applies, and reads the rest when it needs it
(servers/skills). When a question plainly names one, it is read before the model's first
turn, which saves the round spent asking for it (`fitting`).

`worked_out` asks a model, apart from the conversation and with no tools, whether what
Groot just did is worth keeping (core/jobs/skills.py). What it is shown may hold other
people's words, so what it says is only text: the job decides what becomes of it.
"""

import json
from collections.abc import Collection, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from groot.agent.prompt import SKILL_INSTRUCTIONS, with_skill
from groot.domain.redact import redact_text
from groot.domain.skills import SKILLS, Skill, Step, fitting
from groot.domain.text import truncate
from groot.llm.base import StructuredModel, Usage
from groot.tools.hub import SEPARATOR, ToolHub

READ_SKILL = f"{SKILLS}{SEPARATOR}read_skill"
SAVE_SKILL = f"{SKILLS}{SEPARATOR}save_skill"
FORGET_SKILL = f"{SKILLS}{SEPARATOR}forget_skill"
ALL_SKILLS = f"{SKILLS}{SEPARATOR}all_skills"
# How much of the instructions the skills may take.
INDEX_CHARS = 4_000

# How sure the model must be that a skill is worth having.
SURE = 0.7
# What it is shown of a task: so many steps, from both ends, and so much of each.
STEPS = 40
LAST_STEPS = 12
ARGUMENT_CHARS = 600
RESULT_CHARS = 200
FAILURE_CHARS = 500
WORDS_CHARS = 1_000
# A skill it may correct is shown whole, up to this.
SHOWN_CHARS = 6_000

_LINES = {"type": "array", "items": {"type": "string"}}
_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "worth": {"type": "number"},
        "title": {"type": "string"},
        "when": {"type": "string"},
        "steps": _LINES,
        "watch_out": _LINES,
        "check": {"type": "string"},
        "replaces": {"type": "string"},
    },
    "required": ["worth", "title", "when", "steps", "watch_out", "check", "replaces"],
    "additionalProperties": False,
}


class Skills:
    """`refresh` it before the first conversation and after every change."""

    def __init__(self, hub: ToolHub, *, learns: bool = False) -> None:
        """`learns`: what Groot works out by itself is kept afterwards, so the model
        needn't."""
        self._hub = hub
        self.learns = learns
        self.index = ""
        self._on: list[tuple[Skill, str]] = []

    async def refresh(self) -> None:
        """Reads again which there are, for the conversations to come."""
        listed = (await self._hub.call_internal_json(ALL_SKILLS, {}))["skills"]
        on = [one for one in listed if one["on"]]
        self._on = [(as_skill(one), one["title"]) for one in on]
        on.sort(key=lambda one: str(one["last_used"] or one["changed"]), reverse=True)
        chosen, used = set[str](), 0
        for one in on:
            used += len(as_skill(one).line()) + 1
            if used > INDEX_CHARS:
                break
            chosen.add(one["title"])
        # By title, so that the instructions stay the same whichever was used last.
        lines = [skill.line() for skill, title in self._on if title in chosen]
        if more := len(on) - len(chosen):
            lines.append(f"({more} more: {READ_SKILL} finds them by their words)")
        self.index = "\n".join(lines)

    def fitting(self, question: str) -> str | None:
        """The title of the one skill the question plainly names."""
        return fitting(question, self._on)

    def again(self, titles: Collection[str]) -> list[str]:
        """These as they are now, for a transcript that hasn't got them any more."""
        return [with_skill(title, one.how) for one, title in self._on if title in titles]


def title_read(result: str) -> list[str]:
    """The title of the skill a call to `read` gave; none when it gave a list to choose from."""
    found = json.loads(result)
    return [found["title"]] if "title" in found else []


def as_skill(listed: dict[str, Any]) -> Skill:
    """One as the server lists it."""
    return Skill.model_construct(title=listed["title"], when=listed["when"], how=listed["how"])


@dataclass(frozen=True)
class Done:
    """A request that was carried out, as far as a skill could come of it."""

    at: datetime
    # The user's own words in the conversation, this request's last.
    said: tuple[str, ...]
    steps: tuple[Step, ...]
    # The titles of the skills it went by.
    used: tuple[str, ...] = ()
    # They said it should be done differently.
    corrected: bool = False
    # Other people's words may be in the steps.
    tainted: bool = False


@dataclass(frozen=True)
class WorkedOut:
    """`skill` is None when nothing is worth keeping."""

    skill: dict[str, str] | None
    # The title of the skill it is a better version of.
    replaces: str = ""
    usage: Usage = field(default_factory=Usage)


async def worked_out(
    provider: StructuredModel,
    done: Done,
    known: Sequence[Skill],
    *,
    unwanted: Sequence[str] = (),
) -> WorkedOut:
    """What to keep of how `done` went. `known` are the skills there are, `unwanted` the titles
    of those the user deleted. Raises LLMError when it can't be told."""
    result = await provider.complete_structured(
        system=SKILL_INSTRUCTIONS,
        prompt=json.dumps(
            {
                "said": [_clean(text, WORDS_CHARS) for text in done.said],
                "corrected": done.corrected,
                "steps": _steps(done.steps),
                "skills": [
                    {"title": skill.title, "when": skill.when}
                    | (
                        {"how": truncate(skill.how, SHOWN_CHARS)}
                        if skill.title in done.used
                        else {}
                    )
                    for skill in known
                ],
                "unwanted": list(unwanted),
            },
            ensure_ascii=False,
        ),
        schema=_SCHEMA,
    )
    found = result.data
    if found["worth"] < SURE or not found["title"].strip() or not found["steps"]:
        return WorkedOut(None, usage=result.usage)
    return WorkedOut(
        {"title": found["title"], "when": found["when"], "how": _how(found)},
        replaces=found["replaces"],
        usage=result.usage,
    )


def _steps(steps: Sequence[Step]) -> list[dict[str, object] | str]:
    if len(steps) <= STEPS:
        return [_step(step) for step in steps]
    return [
        *(_step(step) for step in steps[: STEPS - LAST_STEPS]),
        f"({len(steps) - STEPS} more in between)",
        *(_step(step) for step in steps[-LAST_STEPS:]),
    ]


def _step(step: Step) -> dict[str, object]:
    given = json.dumps(step.arguments, ensure_ascii=False, default=str)
    return {
        "tool": step.tool,
        "arguments": _clean(given, ARGUMENT_CHARS),
        "failed" if step.failed else "result": _clean(
            step.result, FAILURE_CHARS if step.failed else RESULT_CHARS
        ),
    }


def _clean(text: str, limit: int) -> str:
    return truncate(redact_text(text, limit * 2), limit)


def _how(found: dict[str, Any]) -> str:
    parts = ["\n".join(f"{number}. {step}" for number, step in enumerate(found["steps"], 1))]
    if watch := [line for line in found["watch_out"] if line.strip()]:
        parts.append("Watch out:\n" + "\n".join(f"- {line}" for line in watch))
    if check := found["check"].strip():
        parts.append(f"Check: {check}")
    return "\n\n".join(parts)
