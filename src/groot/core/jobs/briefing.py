"""The morning briefing: today's calendar and the mail that matters, sent to your phone.

The run reads untrusted mail and then sends a message, so the model gets no
tools at all here: code gathers the data, the model only writes text, and code
sends that text, stripped of links, to the one recipient you configured.
"""

import json
from datetime import datetime, timedelta
from pathlib import Path

from groot.agent.prompt import BRIEFING_INSTRUCTIONS, time_context, with_profile
from groot.agent.triage import triage
from groot.core.jobs.base import JobResult, local_iso
from groot.llm.base import BaseLLMProvider
from groot.memory.profile import load_profile
from groot.notify.base import Notifier
from groot.storage.proactive import BriefingRecord, ProactiveLog
from groot.tools.hub import ToolHub

SCHEDULE_TOOL = "rules__schedule"
MAIL_SCAN_TOOL = "rules__mail_scan"
MAX_MAIL_LOOKBACK = timedelta(days=13)


class BriefingJob:
    def __init__(
        self,
        *,
        hub: ToolHub,
        provider: BaseLLMProvider,
        notifier: Notifier,
        log: ProactiveLog,
        profile_path: Path,
    ) -> None:
        self._hub = hub
        self._provider = provider
        self._notifier = notifier
        self._log = log
        self._profile_path = profile_path

    async def run(self, now: datetime) -> JobResult:
        result = JobResult(summary="")
        profile = load_profile(self._profile_path)

        day_start = now.replace(hour=0, minute=0, second=0, microsecond=0)
        calendar = await self._hub.read_json(
            SCHEDULE_TOOL,
            {"start": local_iso(day_start), "end": local_iso(day_start + timedelta(days=1))},
        )
        result.tools_called.append(SCHEDULE_TOOL)
        events = calendar.get("events", [])

        mail: list[dict[str, object]] = []
        rulebook_surfaced = judged_surfaced = 0
        if self._hub.lookup(MAIL_SCAN_TOOL) is not None:
            since = max(
                self._log.last_briefing_at() or now - timedelta(days=1), now - MAX_MAIL_LOOKBACK
            )
            scan = await self._hub.read_json(
                MAIL_SCAN_TOOL, {"since": local_iso(since.astimezone(now.tzinfo))}
            )
            result.tools_called.append(MAIL_SCAN_TOOL)
            triaged = await triage(self._provider, scan.get("messages", []), profile=profile)
            result.usage += triaged.usage
            for decision in triaged.surfaced:
                visible = {k: v for k, v in decision.item.items() if k not in ("rule", "id")}
                mail.append({**visible, "why": decision.reason})
                if decision.by_rule:
                    rulebook_surfaced += 1
                else:
                    judged_surfaced += 1

        session = self._provider.open_session(
            system=with_profile(BRIEFING_INSTRUCTIONS, profile), tools=[]
        )
        session.add_user_text(
            f"<context>\n{time_context(now)}\n</context>\n\n"
            + json.dumps({"events_today": events, "mail_that_matters": mail}, ensure_ascii=False)
        )
        turn = await session.complete()
        result.usage += turn.usage

        sent = self._notifier.enabled
        if sent:
            await self._notifier.send(f"Briefing, {now:%a %d %b}", turn.text)
        self._log.record_briefing(
            BriefingRecord(
                created_at=now,
                local_date=now.date(),
                events=len(events),
                rulebook_surfaced=rulebook_surfaced,
                judged_surfaced=judged_surfaced,
                sent=sent,
            )
        )
        result.summary = turn.text if not sent else f"Briefing sent:\n{turn.text}"
        return result
