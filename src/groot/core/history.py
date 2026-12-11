"""What Groot did: every write that ran, with what it refers to looked up now.

Writes that ran without asking come from the write log (kind and id only);
confirmed writes come from the proposals you confirmed, which already hold
their arguments. A reminder, to-do or fact's text is read from its own list at
the moment history is shown, so once it is cancelled, done or forgotten its
entry says so instead of keeping a copy.
"""

from dataclasses import dataclass
from datetime import datetime
from typing import Any

from groot.errors import ToolError
from groot.storage.actions import ActionStore, PendingAction
from groot.storage.writes import Write, WriteLog
from groot.tools.hub import ToolHub

LABELS = {
    "reminders__create_reminder": "Set a reminder",
    "reminders__cancel_reminder": "Cancelled a reminder",
    "todos__add_todo": "Added a to-do",
    "todos__complete_todo": "Ticked off a to-do",
    "todos__remove_todo": "Removed a to-do",
    "memory__remember": "Remembered a fact",
    "memory__forget": "Forgot a fact",
    "desk__fill_field": "Typed into a field",
    "rules__create_hold": "Added a hold",
    "rules__remove_hold": "Removed a hold",
}

# Read tools listing things writes point at: (tool, list key, text key).
_LISTS = (
    ("reminders__list_reminders", "reminders", "text"),
    ("todos__list_todos", "todos", "text"),
    ("memory__list_memories", "facts", "fact"),
)

GONE = "(no longer listed)"

_ARGUMENT_ORDER = ("title", "text", "start", "end")


@dataclass(frozen=True)
class HistoryEntry:
    at: datetime
    what: str
    detail: str
    # True for writes you confirmed; False for those that ran without asking.
    confirmed: bool


def label(tool: str) -> str:
    return LABELS.get(tool, f"Ran {tool}")


class History:
    def __init__(self, hub: ToolHub, writes: WriteLog, actions: ActionStore) -> None:
        self._hub = hub
        self._writes = writes
        self._actions = actions

    async def since(self, cutoff: datetime) -> list[HistoryEntry]:
        """Everything Groot changed from `cutoff` on, oldest first."""
        texts = await self._current_texts()
        entries = [self._unasked(w, texts) for w in self._writes.since(cutoff)]
        entries += [self._confirmed(a) for a in self._actions.executed_since(cutoff)]
        return sorted(entries, key=lambda e: e.at)

    async def _current_texts(self) -> dict[str, str]:
        """Id to text for everything listed right now."""
        texts: dict[str, str] = {}
        for tool, key, text_key in _LISTS:
            if self._hub.get(tool) is None:
                continue
            try:
                items: list[dict[str, Any]] = (await self._hub.call_user_json(tool, {}))[key]
            except ToolError:
                continue
            texts.update({item["id"]: item[text_key] for item in items})
        return texts

    @staticmethod
    def _unasked(write: Write, texts: dict[str, str]) -> HistoryEntry:
        detail = "" if write.ref is None else texts.get(write.ref, GONE)
        return HistoryEntry(write.created_at, label(write.tool), detail, confirmed=False)

    @staticmethod
    def _confirmed(action: PendingAction) -> HistoryEntry:
        # Confirmed writes are already stored in full: show what ran, title first.
        args = action.arguments
        first = [k for k in _ARGUMENT_ORDER if k in args]
        keys = first + sorted(k for k in args if k not in _ARGUMENT_ORDER)
        detail = " · ".join(str(args[k]) for k in keys)
        at = action.decided_at or action.created_at
        return HistoryEntry(at, label(action.tool), detail, confirmed=True)
