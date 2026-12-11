from pathlib import Path

import pytest

from groot.config import Settings
from groot.core.bakeoff import load_questions, render_report, run_bakeoff
from groot.tools.hub import ToolHub
from tests.conftest import ScriptedProvider, rules_server, shipped_spec, text_turn

pytestmark = pytest.mark.anyio


def test_questions_skip_blanks_and_comments(tmp_path: Path) -> None:
    # Arrange
    path = tmp_path / "q.txt"
    path.write_text("# mine\nWhat's tomorrow?\n\n  Am I free Friday?  \n")

    # Act
    questions = load_questions(path)

    # Assert
    assert questions == ["What's tomorrow?", "Am I free Friday?"]


async def test_every_question_goes_to_every_model(settings: Settings) -> None:
    # Arrange
    first = ScriptedProvider(settings, [text_turn("A1"), text_turn("A2")])
    second = ScriptedProvider(settings, [text_turn("B1"), text_turn("B2")])

    # Act
    async with ToolHub([(shipped_spec("rules"), rules_server())]) as hub:
        answers = await run_bakeoff(settings, hub, [first, second], ["q1", "q2"])
    report = render_report(answers)

    # Assert
    assert [(a.question, a.text) for a in answers] == [
        ("q1", "A1"),
        ("q1", "B1"),
        ("q2", "A2"),
        ("q2", "B2"),
    ]
    assert report.count("## q") == 2
    assert report.count("Grade: ") == 4
    # Comparison runs are not real use: nothing goes to the request log.
    assert not settings.db_path.exists()
