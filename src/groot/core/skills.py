"""The skills as you see and change them: Tools on the board and `groot skills`.

These are the user's own clicks and typing. Keeping what Groot worked out, writing one by
hand, turning one on and bringing one back are internal tools, so the model can't.
"""

from collections.abc import Awaitable, Callable
from datetime import datetime
from typing import Any

from groot.agent.loop import AgentLoop
from groot.agent.skills import ALL_SKILLS, FORGET_SKILL, SAVE_SKILL
from groot.core.actions import Follow
from groot.domain.skills import SKILLS, from_markdown
from groot.storage.actions import PendingAction
from groot.tools.hub import SEPARATOR, ToolHub


class SkillBook:
    def __init__(self, hub: ToolHub, changed: Callable[[], Awaitable[None]]) -> None:
        """`changed` is told after each change."""
        self._hub = hub
        self._changed = changed

    async def listing(self) -> dict[str, Any]:
        """Every skill in full, the drafts that wait for a yes, and the deleted ones."""
        if self._hub.lookup(ALL_SKILLS) is None:
            return {"skills": [], "drafts": [], "deleted": []}
        return await self._hub.call_internal_json(ALL_SKILLS, {})

    async def write(self, title: str, when: str, how: str, skill_id: str = "") -> dict[str, Any]:
        """Saves what the user wrote, over the skill with `skill_id` if there is one."""
        return await self._change("write_skill", title=title, when=when, how=how, skill_id=skill_id)

    async def add(self, text: str) -> dict[str, Any]:
        """Saves a SKILL.md, or notes under a heading. Raises ToolError."""
        skill = from_markdown(text)
        return await self.write(skill.title, skill.when, skill.how)

    async def keep(self, skill_id: str) -> None:
        await self._change("keep_draft", skill_id=skill_id)

    async def turn(self, skill_id: str, *, on: bool) -> None:
        await self._change("turn", skill_id=skill_id, on=on)

    async def delete(self, skill_id: str) -> None:
        await self._change("delete", skill_id=skill_id)

    async def restore(self, skill_id: str) -> None:
        await self._change("restore", skill_id=skill_id)

    async def go_back(self, skill_id: str) -> None:
        await self._change("go_back", skill_id=skill_id)

    async def _change(self, tool: str, **arguments: object) -> dict[str, Any]:
        said = await self._hub.call_internal_json(f"{SKILLS}{SEPARATOR}{tool}", arguments)
        await self._changed()
        return said


def after_learning(agent: AgentLoop) -> dict[str, Follow]:
    """What follows your yes to a change of the skills: later conversations know of it."""

    async def told(action: PendingAction, said: str, now: datetime) -> str:
        await agent.skills_changed()
        return said

    return {SAVE_SKILL: told, FORGET_SKILL: told}
