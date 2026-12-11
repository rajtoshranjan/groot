"""Deletes mail-derived rows and the write log after the retention period (30 days by default)."""

from datetime import datetime, timedelta

from groot.core.jobs.base import JobResult
from groot.storage.actions import ActionStore
from groot.storage.proactive import ProactiveLog
from groot.storage.writes import WriteLog


class PurgeJob:
    def __init__(
        self, *, log: ProactiveLog, actions: ActionStore, writes: WriteLog, retention: timedelta
    ) -> None:
        self._log = log
        self._actions = actions
        self._writes = writes
        self._retention = retention

    async def run(self, now: datetime) -> JobResult:
        cutoff = now - self._retention
        alerts = self._log.purge_mail_derived(cutoff)
        # Proposed actions can carry text taken from mail (a hold's title).
        actions = self._actions.purge(cutoff)
        writes = self._writes.purge(cutoff)
        return JobResult(
            summary=f"Purged {alerts} alert record(s), {actions} action(s) "
            f"and {writes} history entr{'y' if writes == 1 else 'ies'}."
        )
