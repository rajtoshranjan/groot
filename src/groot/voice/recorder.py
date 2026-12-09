"""Recording from the microphone until you stop talking."""

from dataclasses import dataclass, field

import numpy as np
from numpy.typing import NDArray

from groot.errors import VoiceError

SAMPLE_RATE = 16_000  # what Whisper expects
CHUNK_SECONDS = 0.1
# Durations add up in steps of 0.1 s, which floats can't hold exactly.
_EPSILON = 1e-6

type Audio = NDArray[np.float32]


@dataclass
class Endpointer:
    """Decides when a spoken question has ended, from loudness alone.

    The first moments set the room's noise floor. Speech is anything clearly
    louder; the question ends after `silence_seconds` of quiet following speech,
    or at `max_seconds`, or after `no_speech_seconds` if you never spoke.
    """

    silence_seconds: float
    max_seconds: float
    no_speech_seconds: float = 6.0
    calibration_seconds: float = 0.3
    min_threshold: float = 0.01
    heard: bool = False
    _elapsed: float = 0.0
    _quiet: float = 0.0
    _loud_run: int = 0
    _floor: list[float] = field(default_factory=list)

    def feed(self, chunk: Audio, seconds: float) -> bool:
        """Take the next chunk; True once the question is over."""
        level = float(np.sqrt(np.mean(np.square(chunk)))) if chunk.size else 0.0
        self._elapsed += seconds
        if self._elapsed <= self.calibration_seconds + _EPSILON:
            self._floor.append(level)
            return False

        threshold = max(self.min_threshold, 3 * float(np.median(self._floor or [0.0])))
        if level > threshold:
            self._loud_run += 1
            self._quiet = 0.0
            if self._loud_run >= 2:  # two loud chunks in a row: not a click
                self.heard = True
        else:
            self._loud_run = 0
            self._quiet += seconds

        if self._elapsed >= self.max_seconds - _EPSILON:
            return True
        if self.heard:
            return self._quiet >= self.silence_seconds - _EPSILON
        return self._elapsed >= self.no_speech_seconds - _EPSILON


def record_question(*, silence_seconds: float, max_seconds: float) -> tuple[Audio, bool]:
    """Record until the question ends. Returns the audio and whether speech was heard."""
    import sounddevice as sd

    endpointer = Endpointer(silence_seconds=silence_seconds, max_seconds=max_seconds)
    frames = int(SAMPLE_RATE * CHUNK_SECONDS)
    chunks: list[Audio] = []
    try:
        with sd.InputStream(samplerate=SAMPLE_RATE, channels=1, dtype="float32") as stream:
            done = False
            while not done:
                data, _overflowed = stream.read(frames)
                chunk = np.ascontiguousarray(data[:, 0], dtype=np.float32)
                chunks.append(chunk)
                done = endpointer.feed(chunk, CHUNK_SECONDS)
    except sd.PortAudioError as exc:
        raise VoiceError(f"could not use the microphone: {exc}") from exc
    audio = np.concatenate(chunks) if chunks else np.zeros(0, dtype=np.float32)
    return audio, endpointer.heard
