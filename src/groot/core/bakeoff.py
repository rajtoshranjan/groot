"""The model comparison: your questions, asked of each model, side by side.

Runs outside the request log (it isn't real use) and writes a markdown report
you grade by hand.
"""

import time
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from groot.agent.loop import AgentLoop
from groot.config import Settings
from groot.errors import GrootError
from groot.llm.base import BaseLLMProvider, Usage
from groot.memory.profile import load_profile
from groot.storage.actions import ActionStore
from groot.storage.database import connect
from groot.storage.writes import WriteLog
from groot.tools.hub import ToolHub


@dataclass(frozen=True)
class Answer:
    provider: str
    model: str
    question: str
    text: str
    usage: Usage
    latency_ms: int
    tools_called: list[str]


def load_questions(path: Path) -> list[str]:
    lines = [line.strip() for line in path.read_text().splitlines()]
    return [line for line in lines if line and not line.startswith("#")]


async def run_bakeoff(
    settings: Settings,
    hub: ToolHub,
    providers: list[BaseLLMProvider],
    questions: list[str],
) -> list[Answer]:
    # Proposals and the write log during the comparison go to a throwaway database.
    scratch = connect(None)
    actions, writes = ActionStore(scratch), WriteLog(scratch)
    profile = load_profile(settings.profile_path)
    answers: list[Answer] = []
    for question in questions:
        for provider in providers:
            loop = AgentLoop(
                provider, hub, actions, writes=writes, max_rounds=settings.max_tool_rounds
            )
            started = time.monotonic()
            try:
                run = await loop.run(
                    question,
                    loop.start(profile),
                    now=datetime.now(settings.tz),
                    request_id="bakeoff",
                )
                text, usage, tools = run.answer, run.usage, run.tools_called
            except GrootError as exc:
                text, usage, tools = f"ERROR: {exc}", Usage(), []
            answers.append(
                Answer(
                    provider=provider.name,
                    model=provider.model,
                    question=question,
                    text=text,
                    usage=usage,
                    latency_ms=round((time.monotonic() - started) * 1000),
                    tools_called=tools,
                )
            )
    return answers


def render_report(answers: list[Answer]) -> str:
    lines = ["# Model comparison", "", "Grade each answer: correct, partly, wrong.", ""]
    for question in dict.fromkeys(a.question for a in answers):
        lines += [f"## {question}", ""]
        for a in (x for x in answers if x.question == question):
            stats = (
                f"{a.latency_ms} ms, {a.usage.input_tokens}+{a.usage.cache_read_tokens} in "
                f"/ {a.usage.output_tokens} out, tools: {', '.join(a.tools_called) or 'none'}"
            )
            lines += [f"**{a.provider} ({a.model})**: {stats}", "", a.text, "", "Grade: ", ""]
    return "\n".join(lines)
