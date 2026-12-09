from dataclasses import dataclass, field
from datetime import datetime
from typing import Protocol

from groot.llm.base import Usage


def local_iso(moment: datetime) -> str:
    """The no-offset local form the rules server expects."""
    return moment.strftime("%Y-%m-%dT%H:%M:%S")


@dataclass
class JobResult:
    summary: str
    usage: Usage = field(default_factory=Usage)
    tools_called: list[str] = field(default_factory=list)
    # A run that found nothing to do and used no model: not worth a log row.
    quiet: bool = False


class Job(Protocol):
    async def run(self, now: datetime) -> JobResult: ...
