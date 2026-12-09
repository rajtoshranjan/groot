"""Rule-triggered alerts: you hear about mail only when one of your "alert" rules fires.

No model is involved: the text is the sender and subject, stripped of links.
Each message alerts at most once.
"""

from datetime import datetime, timedelta

from groot.core.jobs.base import JobResult, local_iso
from groot.domain.mail import Verdict
from groot.notify.base import Notifier
from groot.storage.proactive import ProactiveLog
from groot.tools.hub import ToolHub

MAIL_SCAN_TOOL = "rules__mail_scan"
LOOKBACK = timedelta(days=1)


class MailAlertJob:
    def __init__(self, *, hub: ToolHub, notifier: Notifier, log: ProactiveLog) -> None:
        self._hub = hub
        self._notifier = notifier
        self._log = log

    async def run(self, now: datetime) -> JobResult:
        result = JobResult(summary="", tools_called=[MAIL_SCAN_TOOL])
        if not self._notifier.enabled:
            result.summary = "No notification channel configured."
            return result
        scan = await self._hub.read_json(MAIL_SCAN_TOOL, {"since": local_iso(now - LOOKBACK)})
        alerts = [m for m in scan.get("messages", []) if m["verdict"] == Verdict.ALERT.value]
        done = self._log.already_alerted([m["id"] for m in alerts])
        sent = 0
        for message in alerts:
            if message["id"] in done:
                continue
            await self._notifier.send(f"Mail from {message['from']}", message["subject"])
            self._log.mark_alerted(message["id"], now)
            sent += 1
        result.summary = f"{sent} alert(s) sent."
        return result
