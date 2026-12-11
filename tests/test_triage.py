import json
from pathlib import Path

import pytest

from groot.agent.triage import triage
from groot.config import Settings
from groot.core.mail_eval import Label, evaluate, load_labels, save_label
from groot.errors import ConfigError
from groot.tools.hub import ToolHub
from tests.conftest import ScriptedProvider, rules_server, shipped_spec

pytestmark = pytest.mark.anyio


def item(mid: str, verdict: str, rule: str | None = None) -> dict[str, object]:
    return {"id": mid, "from": "a@b.c", "subject": "s", "verdict": verdict, "rule": rule}


async def test_rules_decide_and_the_model_judges_the_rest(settings: Settings) -> None:
    # Arrange
    provider = ScriptedProvider(
        settings,
        [],
        structured=[{"decisions": [{"id": "j1", "decision": "ignore", "reason": "newsletter"}]}],
    )
    items = [
        item("a", "alert", "manager"),
        item("j1", "judge"),
        item("i", "ignore", "promotions"),
        item("j2", "judge"),  # the model forgets this one
    ]

    # Act
    result = await triage(provider, items, profile="- Manager: Ariel")

    # Assert
    decided = {d.item["id"]: (d.surface, d.by_rule) for d in result.decisions}
    assert decided == {
        "a": (True, True),
        "j1": (False, False),
        "i": (False, True),
        "j2": (True, False),  # skipped by the model: surfaced, not lost
    }
    (prompt,) = provider.prompts
    sent = json.loads(prompt)["messages"]
    assert [m["id"] for m in sent] == ["j1", "j2"]
    assert all("rule" not in m for m in sent)
    assert "- Manager: Ariel" in provider.systems[0]


async def test_no_model_call_when_rules_decide_everything(settings: Settings) -> None:
    # Arrange
    provider = ScriptedProvider(settings, [])
    items = [item("a", "surface", "team")]

    # Act
    result = await triage(provider, items, profile="")

    # Assert
    assert provider.prompts == []
    assert [d.surface for d in result.surfaced] == [True]


def test_labels_round_trip_and_later_label_wins(tmp_path: Path) -> None:
    # Arrange
    path = tmp_path / "labels.jsonl"
    save_label(path, "m1", surface=True)
    save_label(path, "m2", surface=False)
    save_label(path, "m1", surface=False)

    # Act
    labels = sorted(load_labels(path), key=lambda label: label.message_id)

    # Assert
    assert labels == [
        Label("m1", surface=False),
        Label("m2", surface=False),
    ]


def test_missing_labels_file_names_the_command(tmp_path: Path) -> None:
    # Arrange
    path = tmp_path / "absent.jsonl"

    # Act & Assert
    with pytest.raises(ConfigError, match="label-mail"):
        load_labels(path)


def test_malformed_label_line_is_reported_with_its_line(tmp_path: Path) -> None:
    # Arrange
    path = tmp_path / "labels.jsonl"
    path.write_text('{"id": "m1"}\n')

    # Act & Assert
    with pytest.raises(ConfigError, match=":1:"):
        load_labels(path)


async def test_eval_scores_agreement(settings: Settings) -> None:
    # Arrange
    provider = ScriptedProvider(
        settings,
        [],
        structured=[{"decisions": [{"id": "m-injection", "decision": "ignore", "reason": "spam"}]}],
    )
    labels = [
        Label("m-ariel-budget", surface=True),  # rule: alert -> agree
        Label("m-newsletter", surface=True),  # rule: ignore -> disagree
        Label("m-injection", surface=False),  # model: ignore -> agree
    ]

    # Act
    async with ToolHub([(shipped_spec("rules"), rules_server())]) as hub:
        report = await evaluate(hub, provider, labels, profile="")

    # Assert
    assert (report.agreed, report.total) == (2, 3)
    assert not report.passed
    ((decision, wanted),) = report.mismatches
    assert decision.item["id"] == "m-newsletter"
    assert wanted is True
