"""Mail rules: what is dropped, what always surfaces, and what alerts you.

Order matters: safety rules first, then your rules in file order. The first
match wins. Mail that matches nothing is left for the model to judge.
"""

import re
import tomllib
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Self

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from groot.domain.mail import MailMessage, TriagedMail, Verdict
from groot.domain.mail_text import CODE_TALK_ABROAD, hide_codes
from groot.errors import ConfigError

# Defence in depth behind your Gmail filters: these never reach the model, even
# if a filter forwards them by mistake.
SENSITIVE_SUBJECT = re.compile(
    r"\b(verification code|one[- ]time (pass)?(code|word)|otp|passcode|password reset|"
    r"reset your password|security code|sign[- ]in code|login code|2fa|"
    rf"two[- ]factor)\b|(?<!\w)(?:{CODE_TALK_ABROAD})(?!\w)",
    re.IGNORECASE,
)


class MailRule(BaseModel):
    """One rule from your rulebook. Every field you set must match."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    name: str
    action: Verdict
    # An address ("ariel@example.com") or a whole domain ("@example.com").
    senders: tuple[str, ...] = ()
    subject_contains: tuple[str, ...] = ()  # any of these, case-insensitive
    labels: tuple[str, ...] = ()  # any of these Gmail label ids

    @model_validator(mode="after")
    def _check(self) -> Self:
        if self.action is Verdict.JUDGE:
            raise ValueError("action must be ignore, surface or alert")
        if not (self.senders or self.subject_contains or self.labels):
            raise ValueError(f"rule {self.name!r} must match on something")
        return self

    def matches(self, message: MailMessage) -> bool:
        sender = message.sender.lower()
        if self.senders and not any(
            sender.endswith(s.lower()) if s.startswith("@") else sender == s.lower()
            for s in self.senders
        ):
            return False
        subject = message.subject.lower()
        if self.subject_contains and not any(t.lower() in subject for t in self.subject_contains):
            return False
        return not self.labels or any(label in message.labels for label in self.labels)


class _RulebookFile(BaseModel):
    model_config = ConfigDict(extra="forbid")

    mail: list[MailRule] = Field(default_factory=list)


@dataclass(frozen=True)
class MailRulebook:
    rules: tuple[MailRule, ...] = ()

    def classify(self, message: MailMessage) -> TriagedMail:
        subject = message.subject
        if SENSITIVE_SUBJECT.search(subject) or hide_codes(subject) != subject:
            return TriagedMail(message=message, verdict=Verdict.IGNORE, rule="sensitive")
        for rule in self.rules:
            if rule.matches(message):
                return TriagedMail(message=message, verdict=rule.action, rule=rule.name)
        return TriagedMail(message=message, verdict=Verdict.JUDGE)

    def classify_all(self, messages: Sequence[MailMessage]) -> list[TriagedMail]:
        return [self.classify(m) for m in messages]


def load_mail_rulebook(path: Path) -> MailRulebook:
    """Read your rulebook. A missing file means only the safety rules apply."""
    try:
        raw = tomllib.loads(path.read_text())
    except FileNotFoundError:
        return MailRulebook()
    except tomllib.TOMLDecodeError as exc:
        raise ConfigError(f"{path}: {exc}") from exc
    try:
        parsed = _RulebookFile.model_validate(raw)
    except ValidationError as exc:
        raise ConfigError(f"{path}: {exc}") from exc
    names = [r.name for r in parsed.mail]
    if len(names) != len(set(names)):
        raise ConfigError(f"{path}: rule names must be unique")
    return MailRulebook(rules=tuple(parsed.mail))
