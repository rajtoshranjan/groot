"""What the user always allows, as they see and change it: Settings → Approvals, a card's
“Always allow”, and `groot approvals` (docs/approvals.md).

These are the user's own clicks: the model has no tool for them and isn't told of them. A
rule names a tool and what must stay the same of what it is given, and does nothing while
the tool has another level.
"""

import json
from collections.abc import Mapping, Sequence
from dataclasses import asdict, dataclass
from datetime import datetime
from typing import Any

from groot.agent.approvals import may_be_approved
from groot.domain.approvals import Limit, Rule, limits
from groot.domain.text import truncate
from groot.errors import GrootError
from groot.storage.actions import ActionStatus, ActionStore
from groot.storage.approvals import ApprovalStore
from groot.tools.hub import SEPARATOR, RegisteredTool, ToolHub

ABOUT_CHARS = 200


class ApprovalError(GrootError):
    """That can't be always allowed, and why."""


@dataclass(frozen=True)
class RuleView:
    id: str
    tool: str
    title: str
    permission: str
    # What must stay the same, each as the user reads it.
    same: dict[str, str]
    created_at: datetime
    # How often it let something run, as far back as that is kept.
    used: int
    last_used: datetime | None
    # Why it does nothing now. Empty: it works.
    off: str


@dataclass(frozen=True)
class Allowable:
    """A tool whose changes can be always allowed."""

    tool: str
    title: str
    about: str
    permission: str
    # Arguments a rule for it has to name.
    needs: list[str]


class Approvals:
    def __init__(self, hub: ToolHub, actions: ActionStore, store: ApprovalStore) -> None:
        self._hub = hub
        self._actions = actions
        self._store = store

    def listing(self) -> dict[str, Any]:
        """The rules, the latest first, and the tools one can be made for."""
        used = self._store.used()
        rules = []
        for rule in self._store.rules():
            use = used.get(rule.id)
            rules.append(
                RuleView(
                    id=rule.id,
                    tool=rule.tool,
                    title=self._title(rule.tool),
                    permission=rule.permission.value,
                    same={name: _shown(value) for name, value in rule.same.items()},
                    created_at=rule.created_at,
                    used=use.times if use else 0,
                    last_used=use.last if use else None,
                    off=self._why_off(rule),
                )
            )
        tools = [
            Allowable(
                tool=tool.spec.name,
                title=self._title(tool.spec.name),
                about=_first_line(tool.spec.description),
                permission=tool.permission.value,
                needs=list(tool.server.keeps(tool.tool_name)),
            )
            for tool in self._hub.registered()
            if may_be_approved(tool)
        ]
        return {
            "rules": [asdict(rule) for rule in rules],
            "tools": [asdict(tool) for tool in sorted(tools, key=lambda tool: tool.title)],
        }

    def offer(self, action_id: str) -> dict[str, Any]:
        """What a rule made from a proposed change could keep the same."""
        tool, arguments = self._proposed(action_id)
        return {
            "title": self._title(tool.spec.name),
            "limits": [
                asdict(limit) | {"value": _shown(limit.value)}
                for limit in self._limits(tool, arguments)
            ],
        }

    def allow(self, action_id: str, same: Sequence[str] | None, now: datetime) -> Rule:
        """A rule from a proposed change: `same` names what must stay as it is there, None
        what is suggested."""
        tool, arguments = self._proposed(action_id)
        found = self._limits(tool, arguments)
        if same is not None and (unknown := set(same) - {limit.name for limit in found}):
            raise ApprovalError(f"nothing here is called {', '.join(sorted(unknown))}")
        kept = {
            limit.name: limit.value
            for limit in found
            if limit.fixed or (limit.suggested if same is None else limit.name in same)
        }
        return self._store.add(tool.spec.name, tool.permission, kept, now)

    def add(self, name: str, same: Mapping[str, str], now: datetime) -> Rule:
        """A rule for a tool before it was ever proposed, with what must stay the same as the
        user types it."""
        tool = self._hub.get(name)
        if tool is None or not may_be_approved(tool):
            raise ApprovalError(f"{name} isn't something you can always allow")
        known = tool.spec.input_schema.get("properties", {})
        if unknown := set(same) - set(known):
            raise ApprovalError(f"{name} is given nothing called {', '.join(sorted(unknown))}")
        kept = {key: _typed(known[key], text, key) for key, text in same.items() if text.strip()}
        needs = tool.server.keeps(tool.tool_name)
        if needs and not any(kept.get(key) for key in needs):
            raise ApprovalError(f"{name} is only ever allowed for a given {' or '.join(needs)}")
        kept |= {key: None for key in needs if key not in kept}
        return self._store.add(name, tool.permission, kept, now)

    def remove(self, rule_id: str) -> None:
        if not self._store.remove(rule_id):
            raise ApprovalError(f"there is no rule {rule_id!r}")

    def _limits(self, tool: RegisteredTool, arguments: Mapping[str, object]) -> list[Limit]:
        known = tool.spec.input_schema.get("properties", {})
        return limits(arguments, tool.server.keeps(tool.tool_name), known)

    def _proposed(self, action_id: str) -> tuple[RegisteredTool, dict[str, Any]]:
        action = self._actions.get(action_id)
        if action is None or action.status is not ActionStatus.PENDING:
            raise ApprovalError(f"nothing by the id {action_id!r} waits for your yes")
        tool = self._hub.lookup(action.tool)
        if tool is None or tool.permission is not action.permission or not may_be_approved(tool):
            raise ApprovalError("this one always waits for your yes")
        return tool, action.arguments

    def _why_off(self, rule: Rule) -> str:
        tool = self._hub.get(rule.tool)
        if tool is None:
            return "Its server is off or was removed."
        if tool.permission is not rule.permission:
            return "You changed what this tool may do since. Allow it again if you still want to."
        return ""

    def _title(self, name: str) -> str:
        """The tool in words: “Send email”, or “Create issue · jira” for a server of yours."""
        server, _, tool = name.partition(SEPARATOR)
        words = tool.replace("_", " ").replace("-", " ").strip().capitalize()
        found = self._hub.lookup(name)
        return words if found is not None and not found.server.added else f"{words} · {server}"


def _first_line(description: str) -> str:
    return truncate(description.strip().partition("\n")[0], ABOUT_CHARS)


def _shown(value: object) -> str:
    """An argument as the user reads it. Empty: it has to be left out."""
    if value in (None, "", [], {}):
        return ""
    if isinstance(value, list):
        return ", ".join(map(_shown, value))
    return value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)


def _typed(schema: Mapping[str, Any], text: str, name: str) -> object:
    """What the user typed for an argument, as the kind of thing the tool takes."""
    kinds = {part.get("type") for part in (schema, *schema.get("anyOf", ()))}
    if "array" in kinds:
        return [part.strip() for part in text.split(",") if part.strip()]
    if "string" in kinds or not kinds & {"integer", "number", "boolean"}:
        return text.strip()
    try:
        value = json.loads(text.strip().lower())
    except json.JSONDecodeError:
        value = None
    if not isinstance(value, bool | int | float):
        raise ApprovalError(f"{name} takes {' or '.join(sorted(filter(None, kinds)))}, not {text}")
    return value
