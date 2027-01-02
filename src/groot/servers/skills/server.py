"""The skills server: how things are done for this user, kept as text (domain/skills.py).

The model reads one, saves what the user teaches it, and forgets one when they say so.
What Groot works out by itself comes through `learn` (core/jobs/skills.py), and waits as a
draft whenever other people's words may be in it. A draft is never given to the model:
only the user can keep one. That, and what else they click, are internal tools.
"""

from datetime import datetime, timedelta
from typing import Annotated, Any
from zoneinfo import ZoneInfo

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from pydantic import Field

from groot.domain.skills import SKILLS, Skill, closest, one_line, skill_from
from groot.domain.text import same_words
from groot.servers.local import LocalServer
from groot.servers.refusals import saying_why
from groot.servers.skills.store import KeptSkill, SkillStore

MAX_SKILLS = 200
# With this many waiting, the user isn't looking: nothing more is learned.
MAX_DRAFTS = 10
# How many a search names, when no one of them is plainly meant.
FOUND = 8

How = Annotated[
    str,
    Field(
        description="All it takes to do it again without asking: numbered steps with exact "
        "names, a format or example, what to watch out for, how to check it worked. "
        "Never a password or key"
    ),
]
When = Annotated[str, Field(description="When to use it, in one line")]


def build_server(store: SkillStore, *, tz: ZoneInfo, retention: timedelta) -> MCPServer:
    server = LocalServer(SKILLS, instructions="How things are done for this user.")

    def now() -> datetime:
        return datetime.now(tz)

    def checked(title: str, when: str, how: str) -> Skill:
        with saying_why():
            return skill_from({"title": title, "when": when, "how": how})

    def there(skill_id: str) -> KeptSkill:
        found = store.get(skill_id)
        if found is None or found.deleted_at is not None:
            raise ToolError(f"there is no skill {skill_id!r}")
        return found

    def kept(skill_id: str) -> KeptSkill:
        found = there(skill_id)
        if found.draft:
            raise ToolError("that one is a draft: keep it first")
        return found

    def named(title: str) -> KeptSkill:
        found = store.titled(one_line(title))
        if found is None:
            near = closest(title, [(one.skill, one) for one in store.kept()])[:FOUND]
            names = ", ".join(one.skill.title for one in near)
            raise ToolError(
                f"there is no skill {title!r}" + (f". Close to it: {names}" if names else "")
            )
        return found

    def room() -> None:
        if len(store.kept()) >= MAX_SKILLS:
            raise ToolError(f"Groot keeps at most {MAX_SKILLS} skills: forget one first")

    def write(skill: Skill, old: KeptSkill | None, *, learned: bool = False) -> KeptSkill:
        """Saves it as a new one, or over `old`."""
        taken = store.titled(skill.title)
        if taken is not None and (old is None or taken.id != old.id):
            raise ToolError(f"there is already a skill {skill.title!r}")
        if old is None:
            room()
            return store.add(skill, now(), learned=learned)
        return store.change(old, skill, now(), learned=learned)

    def shown(one: KeptSkill) -> dict[str, Any]:
        item: dict[str, Any] = {
            "id": one.id,
            "title": one.skill.title,
            "when": one.skill.when,
            "how": one.skill.how,
            "on": one.on,
            "learned": one.learned,
            "made": _local(one.created_at, tz),
            "changed": _local(one.changed_at, tz),
            "uses": one.uses,
            "last_used": _local(one.last_used_at, tz),
            "can_go_back": one.previous is not None,
        }
        if one.draft:
            before = store.get(one.replaces) if one.replaces else None
            there_still = before is not None and before.deleted_at is None
            item["changes"] = before.skill.title if before is not None and there_still else ""
        return item

    @server.tool()
    def read_skill(
        skill: Annotated[
            str, Field(description="Its title under <skills>, or words to look for one not there")
        ],
    ) -> dict[str, Any]:
        """Read how something is done for this user, before doing it."""
        every = [one for one in store.kept() if one.on]
        found = [one for one in every if same_words(one.skill.title, skill)]
        if not found:
            near = closest(skill, [(one.skill, one) for one in every])
            if len(near) != 1:
                return {"skills": [one.skill.line() for one in near[:FOUND]]}
            found = near
        store.used(found[0].id, now())
        return {"title": found[0].skill.title, "how": found[0].skill.how}

    @server.tool()
    def save_skill(title: str, when: When, how: How, replaces: str = "") -> dict[str, Any]:
        """Keep how the user wants something done, for next time, when they teach you or
        a skill proved wrong. `replaces`: the title of the skill this takes the place of."""
        skill = checked(title, when, how)
        old = named(replaces) if replaces.strip() else store.titled(skill.title)
        saved = write(skill, old)
        off = {} if saved.on else {"off": "the user turned it off; they turn it on in Tools"}
        return {"id": saved.id, "saved": saved.skill.title, "changed": old is not None} | off

    @server.tool()
    def forget_skill(skill: str) -> dict[str, Any]:
        """Forget a skill, by its title, when the user asks. They can bring it back."""
        found = named(skill)
        store.mark_deleted(found.id, now())
        return {"id": found.id, "forgot": found.skill.title}

    @server.tool()
    def all_skills() -> dict[str, Any]:
        """Internal: every skill in full, the drafts, and the deleted ones."""
        return {
            "skills": [shown(one) for one in store.kept()],
            "drafts": [shown(one) for one in store.drafts()],
            "deleted": [
                {
                    "id": one.id,
                    "title": one.skill.title,
                    "when": one.skill.when,
                    "deleted": _local(one.deleted_at, tz),
                }
                for one in store.deleted()
            ],
        }

    @server.tool()
    def learn(
        title: str, when: str, how: str, replaces: str = "", draft: bool = True
    ) -> dict[str, Any]:
        """Internal: keep what Groot worked out by itself. `draft`: until the user has seen
        it. So it is always when it would change what the user wrote. Nothing is kept that
        is known already, or that they deleted or turned off."""
        skill = checked(title, when, how)
        if any(same_words(one.skill.title, skill.title) for one in store.deleted()):
            return {"kept": False, "why": "deleted"}
        old = store.titled(one_line(replaces)) if replaces.strip() else None
        old = old or store.titled(skill.title)
        if old is not None and not old.on:
            return {"kept": False, "why": "off"}
        if old is not None:
            # It keeps the name the user knows it by.
            skill = skill.model_copy(update={"title": old.skill.title})
            if same_words(old.skill.how, skill.how):
                return {"kept": False, "why": "known"}
        if not draft and (old is None or old.learned):
            return _learned(write(skill, old, learned=True), changed=old is not None)
        for one in store.drafts():
            if same_words(one.skill.title, skill.title):
                store.remove(one.id)
        if len(store.drafts()) >= MAX_DRAFTS:
            return {"kept": False, "why": "full"}
        saved = store.add(
            skill, now(), learned=True, draft=True, replaces=old.id if old is not None else ""
        )
        return _learned(saved, changed=old is not None)

    @server.tool()
    def write_skill(title: str, when: str, how: str, skill_id: str = "") -> dict[str, Any]:
        """Internal: the user wrote a skill, or changed one. Changing a draft keeps it."""
        skill = checked(title, when, how)
        old = there(skill_id) if skill_id else store.titled(skill.title)
        if old is not None and old.draft:
            taken = store.titled(skill.title)
            if taken is not None and taken.id != old.replaces:
                raise ToolError(f"there is already a skill {skill.title!r}")
            old = store.change(old, skill, now(), learned=False)
            return {"id": keep(old).id}
        return {"id": write(skill, old).id, "changed": old is not None}

    def keep(draft: KeptSkill) -> KeptSkill:
        before = store.get(draft.replaces) if draft.replaces else None
        if before is None or before.deleted_at is not None:
            # The one it was to change is gone, or was never there.
            before = store.titled(draft.skill.title)
        if before is None:
            room()
            return store.keep(draft, now())
        changed = write(draft.skill, before, learned=draft.learned)
        store.turn(changed.id, on=True)
        store.remove(draft.id)
        return changed

    @server.tool()
    def keep_draft(skill_id: str) -> dict[str, Any]:
        """Internal: the user kept a draft. One that changes a skill takes its place."""
        found = there(skill_id)
        return {"id": keep(found).id if found.draft else found.id}

    @server.tool()
    def turn(skill_id: str, on: bool) -> dict[str, Any]:
        """Internal: the user turned a skill on or off."""
        found = kept(skill_id)
        store.turn(found.id, on=on)
        return {"id": found.id}

    @server.tool()
    def delete(skill_id: str) -> dict[str, Any]:
        """Internal: the user deleted a skill, or a draft they don't want."""
        found = there(skill_id)
        store.mark_deleted(found.id, now())
        return {"id": found.id}

    @server.tool()
    def restore(skill_id: str) -> dict[str, Any]:
        """Internal: the user brought a deleted one back."""
        found = store.get(skill_id)
        if found is None or found.deleted_at is None:
            raise ToolError("that skill is not among the deleted ones")
        if not found.draft:
            if store.titled(found.skill.title) is not None:
                raise ToolError(f"there is a newer skill called {found.skill.title!r}")
            room()
        store.mark_deleted(found.id, None)
        return {"id": found.id}

    @server.tool()
    def go_back(skill_id: str) -> dict[str, Any]:
        """Internal: the user went back to what it said before the last change."""
        found = kept(skill_id)
        if found.previous is None:
            raise ToolError("there is no older version of it")
        return {"id": write(found.previous, found, learned=found.previous_learned).id}

    @server.tool()
    def purge_old() -> dict[str, Any]:
        """Internal: drop for good what was deleted, or waited, longer than the retention."""
        return {"purged": store.purge(now() - retention)}

    return server


def _learned(one: KeptSkill, *, changed: bool) -> dict[str, Any]:
    return {
        "kept": True,
        "id": one.id,
        "title": one.skill.title,
        "draft": one.draft,
        "changed": changed,
    }


def _local(moment: datetime | None, tz: ZoneInfo) -> str | None:
    return moment.astimezone(tz).isoformat(timespec="seconds") if moment else None
