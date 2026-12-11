"""Mail triage: the rulebook's verdicts, plus the model's judgement where no rule matched.

Used by the morning briefing and by the labelling eval (`groot eval-mail`), so both are
measured against the same decision.
"""

import json
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from groot.agent.prompt import TRIAGE_INSTRUCTIONS, with_profile
from groot.domain.mail import Verdict
from groot.llm.base import BaseLLMProvider, Usage

_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "decisions": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "id": {"type": "string"},
                    "decision": {"type": "string", "enum": ["surface", "ignore"]},
                    "reason": {"type": "string"},
                },
                "required": ["id", "decision", "reason"],
                "additionalProperties": False,
            },
        }
    },
    "required": ["decisions"],
    "additionalProperties": False,
}


@dataclass(frozen=True)
class Decision:
    item: dict[str, Any]  # the message as the rules server returned it
    surface: bool
    by_rule: bool  # decided by the rulebook rather than the model
    reason: str


@dataclass(frozen=True)
class TriageResult:
    decisions: list[Decision]
    usage: Usage

    @property
    def surfaced(self) -> list[Decision]:
        return [d for d in self.decisions if d.surface]


async def triage(
    provider: BaseLLMProvider, items: Sequence[dict[str, Any]], *, profile: str
) -> TriageResult:
    """Decide surface or ignore for every message from `rules__mail_scan`/`mail_lookup`."""
    decisions: dict[str, Decision] = {}
    to_judge: list[dict[str, Any]] = []
    for item in items:
        verdict = Verdict(item["verdict"])
        if verdict is Verdict.JUDGE:
            to_judge.append(item)
        else:
            surface = verdict is not Verdict.IGNORE
            decisions[item["id"]] = Decision(
                item=item, surface=surface, by_rule=True, reason=f"rule: {item.get('rule')}"
            )

    usage = Usage()
    if to_judge:
        visible = [{k: v for k, v in i.items() if k != "rule"} for i in to_judge]
        result = await provider.complete_structured(
            system=with_profile(TRIAGE_INSTRUCTIONS, profile),
            prompt=json.dumps({"messages": visible}, ensure_ascii=False),
            schema=_SCHEMA,
        )
        usage = result.usage
        judged = {d["id"]: d for d in result.data.get("decisions", [])}
        for item in to_judge:
            judgement = judged.get(item["id"])
            decisions[item["id"]] = Decision(
                item=item,
                # A message the model skipped is surfaced, not silently lost.
                surface=judgement is None or judgement["decision"] == "surface",
                by_rule=False,
                reason=judgement["reason"] if judgement else "not judged",
            )

    return TriageResult(decisions=[decisions[i["id"]] for i in items], usage=usage)
