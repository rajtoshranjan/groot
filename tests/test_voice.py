import pytest

from groot.voice.speaker import speakable


@pytest.mark.parametrize(
    ("answer", "spoken"),
    [
        (
            "You have two things tomorrow:\n- 15:00: **Design review**\n- 23:30: Call",
            "You have two things tomorrow. 15:00: Design review. 23:30: Call.",
        ),
        ("See [link removed] for `details`.", "See for details."),
        ("", ""),
    ],
)
def test_answers_are_read_without_markup(answer: str, spoken: str) -> None:
    # Act
    result = speakable(answer)

    # Assert
    assert result == spoken
