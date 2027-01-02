"""What the user approved for good: a rule that lets one kind of change run without a click.

A rule only ever allows. It names one tool at the level it had when the user made the rule,
and the arguments that must stay as they were then, such as who a message goes to: anything
else of that tool may differ. It ends by itself when the tool's level changes.
"""

import json
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from groot.domain.permissions import PermissionLevel

# Said of a change that ran because the user's own words ordered it, in place of a rule's id.
ASKED = "asked"
# Arguments that say where a change goes or whom it reaches: kept the same unless the user
# says otherwise.
WHERE = frozenset(
    {
        "to",
        "cc",
        "bcc",
        "recipient",
        "recipients",
        "assignee",
        "channel",
        "channel_id",
        "chat",
        "chat_id",
        "owner",
        "org",
        "organization",
        "repo",
        "repository",
        "project",
        "project_id",
        "project_key",
        "team",
        "team_id",
        "workspace",
        "workspace_id",
        "calendar",
        "calendar_id",
        "folder",
        "folder_id",
        "parent",
        "parent_id",
        "board",
        "board_id",
        "list",
        "list_id",
        "database",
        "database_id",
        "account",
        "site",
        "space",
        "space_id",
        "branch",
    }
)
# A value longer than this is what the change says, not where it goes.
LIMIT_CHARS = 200


@dataclass(frozen=True)
class Rule:
    id: str
    created_at: datetime
    tool: str
    permission: PermissionLevel
    # Arguments that must be as they are here. None: it must be left out or empty.
    same: Mapping[str, Any] = field(default_factory=dict)

    def covers(
        self, tool: str, permission: PermissionLevel, arguments: Mapping[str, object]
    ) -> bool:
        return (
            self.tool == tool
            and self.permission is permission
            and all(_plain(arguments.get(name)) == _plain(v) for name, v in self.same.items())
        )


@dataclass(frozen=True)
class Limit:
    """An argument of a proposed change that a rule made from it could keep the same."""

    name: str
    value: Any
    # Whether it is meant to be, until the user says otherwise.
    suggested: bool
    # The user can't say otherwise.
    fixed: bool


def limits(arguments: Mapping[str, object], always: tuple[str, ...] = ()) -> list[Limit]:
    """What a rule made from a change with these arguments could hold on to, those the
    registry insists on first. An argument it insists on that isn't there has to stay away."""
    found = [Limit(name, arguments.get(name), True, True) for name in always]
    found += [
        Limit(name, value, name.lower() in WHERE, False)
        for name, value in sorted(arguments.items())
        if name not in always and _is_short(value)
    ]
    return found


def _is_short(value: object) -> bool:
    if isinstance(value, list):
        return bool(value) and all(map(_is_short, value)) and len(_plain(value)) <= LIMIT_CHARS
    if isinstance(value, str):
        return bool(value.strip()) and "\n" not in value and len(value) <= LIMIT_CHARS
    return isinstance(value, bool | int | float)


def _plain(value: object) -> str:
    """One text for what means the same: nothing given, or the same names in another order."""
    if value is None or value in ("", [], {}):
        return ""
    if isinstance(value, list):
        return json.dumps(sorted(map(_plain, value)), ensure_ascii=False)
    return json.dumps(value, ensure_ascii=False, sort_keys=True)
