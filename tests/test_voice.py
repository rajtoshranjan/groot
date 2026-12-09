from pathlib import Path

import numpy as np
import pytest

from groot.voice.recorder import CHUNK_SECONDS, SAMPLE_RATE, Audio, Endpointer
from groot.voice.speaker import speakable
from groot.voice.transcriber import MlxWhisperTranscriber

FRAMES = int(SAMPLE_RATE * CHUNK_SECONDS)


def tone(level: float) -> Audio:
    return np.full(FRAMES, level, dtype=np.float32)


def run(endpointer: Endpointer, levels: list[float]) -> int:
    """Feed chunks until done; returns how many chunks were needed."""
    for count, level in enumerate(levels, start=1):
        if endpointer.feed(tone(level), CHUNK_SECONDS):
            return count
    raise AssertionError("never finished")


def test_stops_after_quiet_following_speech() -> None:
    endpointer = Endpointer(silence_seconds=1.0, max_seconds=15)
    room, voice = 0.002, 0.2
    levels = [room] * 3 + [voice] * 10 + [room] * 20
    # 3 calibration + 10 speech + 10 quiet chunks (1.0 s)
    assert run(endpointer, levels) == 23
    assert endpointer.heard


def test_pauses_shorter_than_the_silence_window_keep_listening() -> None:
    endpointer = Endpointer(silence_seconds=1.0, max_seconds=15)
    levels = [0.002] * 3 + [0.2] * 5 + [0.002] * 5 + [0.2] * 5 + [0.002] * 30
    assert run(endpointer, levels) == 3 + 5 + 5 + 5 + 10


def test_a_click_is_not_speech() -> None:
    endpointer = Endpointer(silence_seconds=1.0, max_seconds=15, no_speech_seconds=2.0)
    levels = [0.002] * 3 + [0.5] + [0.002] * 40
    assert run(endpointer, levels) == 20  # gave up at 2 s
    assert not endpointer.heard


def test_noisy_room_raises_the_bar() -> None:
    endpointer = Endpointer(silence_seconds=1.0, max_seconds=15, no_speech_seconds=2.0)
    fan = 0.05
    run(endpointer, [fan] * 30)
    assert not endpointer.heard


def test_never_records_past_the_limit() -> None:
    endpointer = Endpointer(silence_seconds=1.0, max_seconds=3)
    assert run(endpointer, [0.002] * 3 + [0.2] * 100) == 30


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
    assert speakable(answer) == spoken


def test_model_counts_as_downloaded_only_when_cached(tmp_path: Path) -> None:
    transcriber = MlxWhisperTranscriber(
        "mlx-community/whisper-large-v3-turbo", language="", cache_dir=tmp_path
    )
    assert not transcriber.downloaded
    (tmp_path / "models--mlx-community--whisper-large-v3-turbo").mkdir()
    assert transcriber.downloaded
