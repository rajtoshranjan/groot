"""What Groot keeps about the user, for how long, and deleting it: Settings → Privacy.

Counts and dates only: nothing kept is ever part of the listing. A deletion is
the user's own click, never a tool the model can call.
"""

import asyncio
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Literal, TypeAlias

from groot.agent.skills import ALL_SKILLS
from groot.config import Settings
from groot.core.sync import Sync
from groot.core.workspaces import Workspaces
from groot.domain.schedules import LIST_SCHEDULED
from groot.errors import GrootError, ToolError
from groot.storage.approvals import ApprovalStore
from groot.storage.journal import Journal
from groot.storage.trace import Trace, TraceLog, trace_extent
from groot.tools.hub import ToolHub

Deletable: TypeAlias = Literal["journal", "trace", "backups"]


@dataclass(frozen=True)
class Kept:
    id: str
    title: str
    what: str
    # The file it is in, and how long it stays, in words.
    where: str
    kept_for: str
    # How many there are and the day of the oldest, where that can be counted.
    count: int | None = None
    oldest: str | None = None
    # What deleting it all does, to be read before saying yes. Empty: not from here.
    deleting: str = ""
    # What bringing it back does, likewise.
    bringing_back: str = ""
    # The user's other devices that have yet to hear of a deletion, by name.
    still_on: tuple[str, ...] = ()


class Privacy:
    def __init__(
        self,
        settings: Settings,
        hub: ToolHub,
        workspaces: Workspaces,
        journal: Journal | None,
        trace: Trace,
        forget_conversation: Callable[[], None],
        sync: Sync | None = None,
        approvals: ApprovalStore | None = None,
    ) -> None:
        self._settings = settings
        self._hub = hub
        self._workspaces = workspaces
        self._journal = journal
        self._trace = trace
        self._forget_conversation = forget_conversation
        self._sync = sync
        self._approvals = approvals

    async def listing(self) -> list[Kept]:
        settings = self._settings
        return [
            Kept(
                "memory",
                "Facts about you",
                "What you told Groot to remember, and what it learned from your own words.",
                str(settings.profile_path),
                "Until you forget them, one by one, in Notebook on the board.",
                count=await self._count("memory__list_memories", "facts"),
            ),
            Kept(
                "todos",
                "To-dos",
                "What you said you would do, and when it is due.",
                str(settings.todos_path),
                f"Until they are done, then {_days(settings.retention_days)}",
                count=await self._count("todos__list_todos", "todos"),
            ),
            Kept(
                "reminders",
                "Reminders",
                "What you asked to be reminded of, and when.",
                str(settings.reminders_path),
                f"Until they are delivered, then {_days(settings.retention_days)}",
                count=await self._count("reminders__list_reminders", "reminders"),
            ),
            Kept(
                "schedules",
                "Scheduled tasks",
                "What you asked Groot to do later, and when. Not what came of it.",
                str(settings.schedules_path),
                f"Until they are over, then {_days(settings.retention_days)}",
                count=await self._count(LIST_SCHEDULED, "scheduled"),
            ),
            Kept(
                "made_tools",
                "Tools Groot made",
                "Their scripts, what each is for in your words, and their timers.",
                str(settings.toolbox_path),
                "Until you delete them, in Tools on the board, then "
                + _days(settings.retention_days),
                count=await self._count("toolbox__made_tools", "tools"),
            ),
            Kept(
                "skills",
                "Skills",
                "How things are done for you, as you taught Groot or as it worked out.",
                str(settings.skills_path),
                "Until you delete them, in Tools on the board, then "
                + _days(settings.retention_days),
                count=await self._count(ALL_SKILLS, "skills"),
            ),
            await self._workspace_kept(),
            Kept(
                "board",
                "The board",
                "The cards Groot drew for you. A live one is kept as what it asks, never "
                "what came back.",
                str(settings.board_path),
                "Until you take them off. One you didn't keep goes when nothing changed it "
                f"for {_days(settings.retention_days)}",
                count=await self._count("whiteboard__look", "cards"),
            ),
            self._journal_kept(),
            self._trace_kept(),
            Kept(
                "tasks",
                "Finished tasks",
                "What you asked for and the notes Groot took while doing it.",
                str(settings.tasks_path),
                _days(settings.task_retention_days),
            ),
            Kept(
                "mail",
                "Mail alerts and proposed changes",
                "Which messages you were alerted to, and the changes Groot proposed.",
                str(settings.db_path),
                _days(settings.retention_days),
            ),
            Kept(
                "approvals",
                "What you always allow",
                "The changes that need no click, with whom or what each is limited to, and "
                "which ones ran.",
                str(settings.approvals_path),
                "Until you remove them in Settings → Approvals. What ran: "
                + _days(settings.retention_days),
                count=len(self._approvals.rules()) if self._approvals else 0,
            ),
            *self._of_several_devices(),
        ]

    async def delete(self, kind: Deletable) -> None:
        """Deletes all of one kind, for good."""
        if kind == "journal":
            if self._journal is not None:
                self._journal.clear()
                self._cleared("journal")
            # What the running conversation carries is part of what was remembered.
            self._forget_conversation()
            return
        if kind == "backups":
            if self._sync is not None:
                await asyncio.to_thread(self._sync.backups.delete)
            return
        if self._settings.trace_enabled:
            await self._clear(self._trace)
            return
        if self._sync is not None and self._sync.shares():
            # Emptied rather than removed, so that the other devices empty theirs.
            trace = TraceLog(self._settings.trace_db_path)
            try:
                await self._clear(trace)
            finally:
                await asyncio.to_thread(trace.close)
            return
        # Off, so nothing has it open: what an earlier time left goes with its file.
        for file in self._settings.data_dir.glob(f"{self._settings.trace_db_path.name}*"):
            file.unlink(missing_ok=True)

    async def bring_back(self) -> None:
        """Adds what was here before this device shared it with others, and isn't any more."""
        if self._sync is not None:
            await self._sync.bring_back()

    async def _clear(self, trace: Trace) -> None:
        if not await asyncio.to_thread(trace.clear):
            raise GrootError("the timeline could not be deleted; try again")
        self._cleared("trace")

    def _cleared(self, store: str) -> None:
        if self._sync is not None:
            self._sync.cleared(store)

    def _of_several_devices(self) -> list[Kept]:
        """What is only there once a device has joined others."""
        if self._sync is None:
            return []
        found = []
        if replaced := self._sync.kept():
            found.append(
                Kept(
                    "replaced",
                    "Replaced on another device",
                    "What you changed on two devices at once: the later change won, and this is "
                    "what it replaced. Put one back in Activity on the board.",
                    str(self._settings.sync_path),
                    _days(self._settings.retention_days),
                    count=len(replaced),
                )
            )
        if backups := self._sync.backups.all():
            found.append(
                Kept(
                    "backups",
                    "From before you had several devices",
                    "A copy of what was on this device before it shared anything with your others.",
                    str(backups[0].parent),
                    _days(self._settings.retention_days),
                    count=len(backups),
                    deleting="The copy goes. What the device shares now stays.",
                    bringing_back="What is in the copy and no longer here is added on all your "
                    "devices, including things you deleted since. Nothing here is changed.",
                )
            )
        return found

    def _still_on(self, store: str) -> tuple[str, ...]:
        return () if self._sync is None else tuple(self._sync.still_have(store))

    async def _count(self, tool: str, of: str) -> int | None:
        """How many a server of Groot's own keeps. None when it can't say, being turned
        off perhaps: what it kept is still in its file, so it stays in the listing."""
        try:
            return len((await self._hub.read_json(tool, {}))[of])
        except ToolError:
            return None

    async def _workspace_kept(self) -> Kept:
        try:
            spaces = await self._workspaces.listing()
        except ToolError:
            spaces = None
        return Kept(
            "workspace",
            "Documents in your workspaces",
            "Your notes and research, agents' reports, and copies of the files you added.",
            str(self._settings.workspace_path),
            "Until you delete them, in Notebook on the board.",
            count=None if spaces is None else sum(len(space["documents"]) for space in spaces),
        )

    def _journal_kept(self) -> Kept:
        settings = self._settings
        count, oldest = (0, None) if self._journal is None else self._journal.extent()
        # Its answers may repeat mail, so it never outlives the mail records.
        days = min(settings.journal_days, settings.retention_days)
        return Kept(
            "journal",
            "Past conversations",
            "Each question and answer in two short lines, with secrets taken out, so Groot "
            "knows what came before.",
            str(settings.journal_path),
            _days(days) if self._journal is not None else "Not kept: it is turned off.",
            count=count,
            oldest=_day(oldest, settings),
            deleting="Groot forgets every past conversation, and the one you are in. "
            "Facts about you stay."
            if count
            else "",
            still_on=self._still_on("journal"),
        )

    def _trace_kept(self) -> Kept:
        settings = self._settings
        count, oldest = trace_extent(settings.trace_db_path)
        if settings.trace_enabled:
            kept_for = _days(settings.trace_retention_days)
        elif count:
            kept_for = "Turned off, but these older ones stay until you delete them."
        else:
            kept_for = "Not kept: it is turned off."
        return Kept(
            "trace",
            "Timeline",
            "Your questions, the replies and each step, with secrets taken out, for Logs.",
            str(settings.trace_db_path),
            kept_for,
            count=count,
            oldest=_day(oldest, settings),
            deleting="The Logs window's timeline is emptied. Past conversations and facts "
            "about you stay."
            if count
            else "",
            still_on=self._still_on("trace"),
        )


def _days(days: int) -> str:
    return f"{days} day{'' if days == 1 else 's'}, then deleted."


def _day(at: float | None, settings: Settings) -> str | None:
    return None if at is None else datetime.fromtimestamp(at, settings.tz).date().isoformat()
