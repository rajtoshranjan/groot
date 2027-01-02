"""A skill: how something is done for this user, kept so that it needn't be worked out again.

One may be a procedure, a format they want, or what went wrong the last time and how to get
round it. It is text, in three parts: its title, when it applies, and how it goes. It gives
Groot no power: every step it describes is one the model takes, through the same checks.

In and out it is a SKILL.md, the format other assistants keep theirs in.
"""

import json
import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Any, Self, TypeVar

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator, model_validator

from groot.domain.redact import spells_out_secret
from groot.domain.text import truncate
from groot.domain.words import topic_words
from groot.errors import ToolError

# The server that keeps them.
SKILLS = "skills"
TITLE_CHARS = 80
WHEN_CHARS = 240
HOW_CHARS = 12_000
# One longer than this is read only when the model asks for it.
GIVEN_CHARS = 4_000
# What a word of a question found in each part of a skill says for it.
_WEIGHTS = {"title": 3, "when": 2, "how": 1}

_SLUG = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")
_KEY = re.compile(r"([A-Za-z][\w-]*):(?:\s+(.*))?$")
_BLOCK = re.compile(r"[|>][+-]?\d?")


class Skill(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    title: str = Field(min_length=1)
    when: str = Field(min_length=1)
    how: str = Field(min_length=1)

    @field_validator("title")
    @classmethod
    def _short_title(cls, value: str) -> str:
        return truncate(one_line(value), TITLE_CHARS)

    @field_validator("when")
    @classmethod
    def _short_when(cls, value: str) -> str:
        return truncate(one_line(value), WHEN_CHARS)

    @field_validator("how")
    @classmethod
    def _whole(cls, value: str) -> str:
        value = value.strip()
        if len(value) > HOW_CHARS:
            # Whoever wrote it needs to know how much has to go.
            raise ValueError(f"it is {len(value):,} characters long; {HOW_CHARS:,} is the most")
        return value

    @model_validator(mode="after")
    def _check(self) -> Self:
        for part in ("title", "when", "how"):
            if not getattr(self, part):
                raise ValueError(f"{part}: it must not be empty")
        if any(spells_out_secret(text) for text in (self.title, self.when, self.how)):
            raise ValueError(
                "it holds what looks like a password, key or card number, which a skill "
                "never keeps: say where to find it instead"
            )
        return self

    def line(self) -> str:
        """How it is listed for the model."""
        return f"- {self.title}: {self.when}"


def one_line(text: str) -> str:
    # It goes into the instructions, where it must not look like part of them.
    return re.sub(r"[<>\s]+", " ", text).strip()


def skill_from(fields: Mapping[str, Any]) -> Skill:
    """Raises ToolError with what is wrong."""
    try:
        return Skill.model_validate(fields)
    except ValidationError as exc:
        lines = []
        for error in exc.errors(include_url=False, include_input=False):
            where = ".".join(str(part) for part in error["loc"])
            said = error["msg"].removeprefix("Value error, ")
            lines.append(f"{where}: {said}" if where else said)
        raise ToolError("; ".join(lines)) from exc


# Finding one


_Found = TypeVar("_Found")


def fitting(question: str, skills: Iterable[tuple[Skill, _Found]]) -> _Found | None:
    """The one skill `question` plainly asks for by its title: every word of it that says
    something, or all but one of three and more. None when two fit as well."""
    asked = _stems(question)
    best: list[tuple[float, _Found]] = []
    for skill, found in skills:
        if len(skill.how) > GIVEN_CHARS:
            continue
        title = _stems(skill.title)
        common = len(title & asked)
        if common < 2 or len(title) - common > (1 if len(title) > 2 else 0):
            continue
        best.append((common / len(title) + common / 100, found))
    best.sort(key=lambda one: one[0], reverse=True)
    if not best or (len(best) > 1 and best[0][0] == best[1][0]):
        return None
    return best[0][1]


def closest(words: str, skills: Iterable[tuple[Skill, _Found]]) -> list[_Found]:
    """Those that have a word of `words`, best first."""
    asked = _stems(words)
    scored = []
    for skill, found in skills:
        score = sum(
            weight * len(asked & _stems(getattr(skill, part))) for part, weight in _WEIGHTS.items()
        )
        if score:
            scored.append((score, found))
    scored.sort(key=lambda one: one[0], reverse=True)
    return [found for _, found in scored]


def _stems(text: str) -> set[str]:
    """Its words, one and many of a thing alike."""
    return {
        word[:-1] if len(word) > 3 and word.endswith("s") and not word.endswith("ss") else word
        for word in topic_words(text)
    }


# What a skill is learned from


@dataclass(frozen=True)
class Step:
    """One thing Groot did for a request, as far as a skill needs to know it."""

    tool: str
    arguments: object
    result: str
    failed: bool


# As a file


def as_markdown(skill: Skill) -> str:
    """The skill as a SKILL.md."""
    return (
        f"---\nname: {_quoted(skill.title)}\ndescription: {_quoted(skill.when)}\n---\n\n"
        f"{skill.how}\n"
    )


def from_markdown(text: str) -> Skill:
    """A skill from a SKILL.md, or from notes under a heading. Raises ToolError."""
    text = text.replace("\r\n", "\n").lstrip("\ufeff").strip()
    fields, how = _front(text)
    title, when = fields.get("name", ""), fields.get("description", "")
    if _SLUG.fullmatch(title):
        title = title.replace("-", " ").capitalize()
    if not title:
        heading, _, rest = how.partition("\n")
        if not heading.startswith("# "):
            raise ToolError("it has no name: start it with a heading, such as # Weekly report")
        title, how = heading.removeprefix("# "), rest
    if not when:
        when = next((line for line in how.splitlines() if line.strip("# \t")), "").strip("# \t")
    return skill_from({"title": title, "when": when, "how": how})


def _front(text: str) -> tuple[dict[str, str], str]:
    """The plain values at the top of a SKILL.md, and what comes after them."""
    if not text.startswith("---\n"):
        return {}, text
    top, closed, rest = text[4:].partition("\n---")
    if not closed:
        return {}, text
    fields: dict[str, str] = {}
    name = ""
    for line in top.splitlines():
        if (found := _KEY.match(line)) is not None:
            name, value = found.group(1).lower(), (found.group(2) or "").strip()
            fields[name] = "" if _BLOCK.fullmatch(value) else value
        elif name and line.startswith((" ", "\t")):
            # A value goes on over the lines set in under its name.
            fields[name] = f"{fields[name]} {line.strip()}".strip()
    return {key: _unquoted(value) for key, value in fields.items()}, rest.lstrip("-").strip()


def _quoted(value: str) -> str:
    """As YAML takes it, whatever it holds."""
    return json.dumps(value, ensure_ascii=False)


def _unquoted(value: str) -> str:
    if len(value) > 1 and value[0] == value[-1] == '"':
        try:
            return str(json.loads(value))
        except json.JSONDecodeError:
            return value[1:-1]
    if len(value) > 1 and value[0] == value[-1] == "'":
        return value[1:-1].replace("''", "'")
    return value
