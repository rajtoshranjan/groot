"""What the user approved for good: a rule that lets one kind of change run without a click.

A rule only ever allows. It names one tool at the level it had when the user made the rule,
and the arguments that must stay as they were then, such as who a message goes to: anything
else of that tool may differ. It does nothing while the tool has another level.
"""

import json
import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from groot.domain.permissions import PermissionLevel

# Said of a change that ran because the user's own words ordered it, in place of a rule's id.
ASKED = "asked"
# Words for where a change goes, whom it reaches or who may see it: an argument called so is
# kept the same unless the user says otherwise.
WHERE = frozenset(
    [
        "to",
        "cc",
        "bcc",
        "recipient",
        "attendee",
        "guest",
        "invitee",
        "participant",
        "member",
        "assignee",
        "reviewer",
        "owner",
        "user",
        "people",
        "person",
        "contact",
        "email",
        "phone",
        "channel",
        "chat",
        "conversation",
        "group",
        "audience",
        "org",
        "organization",
        "repo",
        "repository",
        "project",
        "team",
        "workspace",
        "calendar",
        "folder",
        "drive",
        "parent",
        "board",
        "list",
        "database",
        "account",
        "site",
        "space",
        "branch",
        "base",
        "visibility",
        "access",
        "role",
        "permission",
    ]
)
# What a name may end with that says nothing of what it names: `channel_id`, `toRecipients`.
_ENDINGS = frozenset(
    ["id", "ids", "key", "keys", "name", "names", "slug", "slugs", "address", "addresses", "emails"]
)
_WORDS = re.compile(r"[A-Z]?[a-z]+|[A-Z]+(?![a-z])")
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


def limits(
    arguments: Mapping[str, object], always: tuple[str, ...] = (), known: Iterable[str] = ()
) -> list[Limit]:
    """What a rule made from a change with these arguments could hold on to, those the
    registry insists on first. One that says where it goes is held whatever it is, and has to
    stay away if it isn't there: `known` are all that the tool takes."""
    found = [Limit(name, arguments.get(name), True, True) for name in always]
    for name in sorted({*arguments, *known} - set(always)):
        value = arguments.get(name)
        given = bool(_plain(value))
        where = _says_where(name) or _names_where(value)
        if where or (given and _is_short(value)):
            found.append(Limit(name, value if given else None, where, False))
    return found


def same_change(tool: str, arguments: Mapping[str, object]) -> str:
    """One text for a change, the same however what it leaves out is left out."""
    return json.dumps([tool, _given(arguments)], ensure_ascii=False, sort_keys=True)


def _given(value: object) -> object:
    if isinstance(value, Mapping):
        return {name: _given(part) for name, part in value.items() if _plain(part)}
    return value.strip() if isinstance(value, str) else value


def _says_where(name: str) -> bool:
    words = [word.lower() for word in _WORDS.findall(name)]
    while len(words) > 1 and words[-1] in _ENDINGS:
        words.pop()
    return any(word in WHERE or word.removesuffix("s") in WHERE for word in words[-1:])


def _names_where(value: object) -> bool:
    """Whether something within it says where: a message with its recipients in it."""
    if isinstance(value, Mapping):
        return any(_says_where(name) or _names_where(part) for name, part in value.items())
    return isinstance(value, list) and any(map(_names_where, value))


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
