"""Working out a skill from what Groot has just done (agent/skills.py).

Only once the user has gone quiet, so that no answer waits for it, and only for a task that
took finding out: something failed before it worked, the user said it should go differently,
or it took many steps. Then one short request to the model, with no tools, says what to keep,
which is mostly nothing.

What comes of a task in which Groot read other people's words (the screen, mail, a page) is
a draft: it does nothing until the user has read it and kept it. So is a change to a skill
the user wrote. Anything else is kept at once and can be taken back. Either way the user is
told with the next answer (`news`).

What was done waits in memory only, on the device that did it, and is never written down.
"""

from collections import deque
from collections.abc import Awaitable, Callable
from datetime import date, datetime, timedelta
from typing import Any

from groot.agent.skills import ALL_SKILLS, Done, as_skill, worked_out
from groot.core.jobs.base import JobResult
from groot.domain.permissions import PermissionLevel
from groot.domain.redact import redact_text
from groot.domain.skills import HOW_CHARS, SKILLS, Step
from groot.domain.text import strip_links
from groot.errors import ToolError
from groot.llm.base import StructuredModel
from groot.storage.writes import Write, WriteLog
from groot.tools.hub import SEPARATOR, ToolHub

LEARN_SKILL = f"{SKILLS}{SEPARATOR}learn"
# The talk is over once nothing was asked for this long.
QUIET_FOR = timedelta(minutes=1)
# How many tasks wait at most, and how many are looked at in a day.
WAITING = 5
A_DAY = 12
# With so many drafts waiting, the user isn't looking: no more are made.
MANY_DRAFTS = 10
UNWANTED = 30

# How much was done before there is something to learn: in any task, in one where something
# failed first, and in one the user corrected.
MANY_STEPS = 6
AFTER_FAILURE = 3
AFTER_CORRECTION = 2
# What a task always does, whatever it is about.
_ANYWAY = frozenset({"tasks", "whiteboard", "memory"})
_LOOKING = frozenset({"computer__screenshot", "computer__wait", "computer__zoom"})


class SkillsJob:
    def __init__(
        self,
        *,
        hub: ToolHub,
        provider: StructuredModel,
        writes: WriteLog,
        changed: Callable[[], Awaitable[None]],
    ) -> None:
        """`changed` is told once there is another skill."""
        self._hub = hub
        self._provider = provider
        self._writes = writes
        self._changed = changed
        self._waiting: deque[Done] = deque(maxlen=WAITING)
        self._news: list[str] = []
        # The day `_looked` counts.
        self._day: date | None = None
        self._looked = 0

    def saw(self, done: Done) -> None:
        """A request was carried out. Costs nothing: it is looked at later, if at all."""
        if worth_a_look(done):
            self._waiting.append(done)

    def news(self) -> str:
        """What came of it that the user hasn't been told, once."""
        told, self._news = " ".join(self._news), []
        return told

    async def run(self, now: datetime) -> JobResult:
        """One task at a time, the latest first: it is what they are likeliest to need."""
        if not self._waiting or now - self._waiting[-1].at < QUIET_FOR:
            return JobResult("", quiet=True)
        if self._day != now.date():
            self._day, self._looked = now.date(), 0
        listed = await self._hub.call_internal_json(ALL_SKILLS, {})
        if self._looked >= A_DAY or len(listed["drafts"]) >= MANY_DRAFTS:
            self._waiting.clear()
            return JobResult("", quiet=True)
        self._looked += 1
        done = self._waiting.pop()
        known = [as_skill(one) for one in listed["skills"] if one["on"]]
        off = [one["title"] for one in listed["skills"] if not one["on"]]
        found = await worked_out(
            self._provider,
            done,
            known,
            unwanted=[*off, *(one["title"] for one in listed["deleted"])][:UNWANTED],
        )
        result = JobResult("Nothing worth keeping.", usage=found.usage)
        if found.skill is None or _private(found.skill):
            return result
        try:
            saved = await self._hub.call_internal_json(
                LEARN_SKILL, {**found.skill, "replaces": found.replaces, "draft": done.tainted}
            )
        except ToolError:
            # Too long, or with something in it that is never kept.
            return result
        result.tools_called.append(LEARN_SKILL)
        if not saved["kept"]:
            return result
        self._writes.record(
            Write(now, "skills", LEARN_SKILL, PermissionLevel.PRIVATE_WRITE, saved["id"])
        )
        self._news.append(_told(saved))
        if not saved["draft"]:
            await self._changed()
        result.summary = "Worked out one skill."
        return result


def worth_a_look(done: Done) -> bool:
    """Whether the task may have taught anything."""
    steps = [step for step in done.steps if _counts(step)]
    if not steps or steps[-1].failed:
        return False
    if done.corrected:
        return len(steps) >= AFTER_CORRECTION
    if any(step.failed for step in steps):
        return len(steps) >= AFTER_FAILURE
    # It went as the skill said: there is nothing to add.
    return len(steps) >= MANY_STEPS and not done.used


def _counts(step: Step) -> bool:
    return step.tool.partition(SEPARATOR)[0] not in _ANYWAY and step.tool not in _LOOKING


def _private(skill: dict[str, str]) -> bool:
    """Whether an address, a key or the like got into it all the same."""
    return any(redact_text(text, HOW_CHARS * 2) != text for text in skill.values())


def _told(saved: dict[str, Any]) -> str:
    title = strip_links(saved["title"])
    if saved["draft"]:
        what = "a better way to do" if saved["changed"] else "how to do"
        return f"Groot worked out {what} “{title}”. Keep it in Tools on the board to have it used."
    if saved["changed"]:
        return f"Groot improved its skill “{title}”. See Tools on the board."
    return f"Groot learned a skill for next time: “{title}”. See Tools on the board."
