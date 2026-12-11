from datetime import datetime
from pathlib import Path

import pytest

from groot.domain.mail import MailMessage, Verdict
from groot.errors import ConfigError
from groot.servers.rules.rulebook.mail import load_mail_rulebook
from tests.conftest import IST, RULEBOOK_EXAMPLE


def mail(sender: str, subject: str = "Hello", labels: list[str] | None = None) -> MailMessage:
    return MailMessage(
        id="m1",
        sender=sender,
        subject=subject,
        received_at=datetime(2026, 12, 9, 9, tzinfo=IST),
        labels=labels or ["INBOX"],
    )


def write(tmp_path: Path, body: str) -> Path:
    path = tmp_path / "rulebook.toml"
    path.write_text(body)
    return path


@pytest.mark.parametrize(
    ("message", "verdict", "rule"),
    [
        (mail("ariel@example.com"), Verdict.ALERT, "manager"),
        (mail("Sam@Example.com"), Verdict.SURFACE, "team"),  # domain match, any case
        (mail("x@news.example", labels=["CATEGORY_PROMOTIONS"]), Verdict.IGNORE, "promotions"),
        (mail("x@elsewhere.example"), Verdict.JUDGE, None),
        # Safety rules run before yours, even for your manager.
        (mail("ariel@example.com", "Your verification code"), Verdict.IGNORE, "sensitive"),
        (mail("a@b.example", "Reset your password"), Verdict.IGNORE, "sensitive"),
    ],
)
def test_example_rulebook(message: MailMessage, verdict: Verdict, rule: str | None) -> None:
    # Arrange
    rulebook = load_mail_rulebook(RULEBOOK_EXAMPLE)

    # Act
    triaged = rulebook.classify(message)

    # Assert
    assert (triaged.verdict, triaged.rule) == (verdict, rule)


def test_domain_rule_does_not_match_lookalike_domain() -> None:
    # Arrange
    rulebook = load_mail_rulebook(RULEBOOK_EXAMPLE)

    # Act
    triaged = rulebook.classify(mail("eve@notexample.com"))

    # Assert
    assert triaged.verdict is Verdict.JUDGE


def test_every_field_set_must_match(tmp_path: Path) -> None:
    # Arrange
    rulebook = load_mail_rulebook(
        write(
            tmp_path,
            """
            [[mail]]
            name = "invoices"
            action = "surface"
            senders = ["@vendor.example"]
            subject_contains = ["invoice"]
            """,
        )
    )

    # Act
    matching = rulebook.classify(mail("a@vendor.example", "Invoice 12"))
    partial = rulebook.classify(mail("a@vendor.example", "Lunch?"))

    # Assert
    assert matching.verdict is Verdict.SURFACE
    assert partial.verdict is Verdict.JUDGE


def test_missing_rulebook_means_only_safety_rules(tmp_path: Path) -> None:
    # Arrange
    absent = tmp_path / "absent.toml"

    # Act
    rulebook = load_mail_rulebook(absent)
    triaged = rulebook.classify(mail("a@b.example", "OTP 1234"))

    # Assert
    assert rulebook.rules == ()
    assert triaged.verdict is Verdict.IGNORE


@pytest.mark.parametrize(
    "body",
    [
        '[[mail]]\nname = "x"\naction = "judge"\nsenders = ["a@b.c"]',
        '[[mail]]\nname = "x"\naction = "surface"',
        '[[mail]]\nname = "x"\naction = "surface"\nsenders = ["a@b.c"]\nbody = "secret"',
        '[[mail]]\nname = "x"\naction = "alert"\nsenders = ["a@b.c"]\n'
        '[[mail]]\nname = "x"\naction = "ignore"\nsenders = ["d@e.f"]',
        "[[mail]\n",
    ],
    ids=["judge-action", "matches-nothing", "unknown-field", "duplicate-name", "bad-toml"],
)
def test_invalid_rulebook_is_a_config_error(tmp_path: Path, body: str) -> None:
    # Arrange
    path = write(tmp_path, body)

    # Act & Assert
    with pytest.raises(ConfigError):
        load_mail_rulebook(path)
