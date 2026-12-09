"""Speech to text with Whisper, running locally. The only module importing mlx_whisper."""

import os
from pathlib import Path
from typing import Protocol

from groot.errors import VoiceError
from groot.voice.recorder import Audio


class Transcriber(Protocol):
    def transcribe(self, audio: Audio) -> str: ...


class MlxWhisperTranscriber:
    """Whisper on Apple Silicon through MLX. The model downloads once into `cache_dir`."""

    def __init__(self, model: str, *, language: str, cache_dir: Path) -> None:
        self._model = model
        self._language = language or None
        self._cache_dir = cache_dir

    @property
    def downloaded(self) -> bool:
        return (self._cache_dir / f"models--{self._model.replace('/', '--')}").is_dir()

    def transcribe(self, audio: Audio) -> str:
        # Before the import: huggingface_hub reads these once, when it loads.
        # HF_HOME covers its other files (download cache, logs), so nothing
        # lands outside your data directory.
        self._cache_dir.mkdir(parents=True, exist_ok=True)
        os.environ["HF_HOME"] = str(self._cache_dir)
        os.environ["HF_HUB_CACHE"] = str(self._cache_dir)
        os.environ["HF_HUB_DISABLE_TELEMETRY"] = "1"
        if self.downloaded:
            # Fully offline from here on: no update check on every question.
            os.environ["HF_HUB_OFFLINE"] = "1"
            os.environ["HF_HUB_DISABLE_PROGRESS_BARS"] = "1"
        try:
            import mlx_whisper
        except ImportError:
            raise VoiceError(
                "voice needs the optional packages: run `uv sync --extra voice` (Apple Silicon)"
            ) from None
        try:
            result = mlx_whisper.transcribe(
                audio,
                path_or_hf_repo=self._model,
                language=self._language,
                verbose=None,
                condition_on_previous_text=False,
            )
        except (OSError, ValueError, RuntimeError) as exc:
            raise VoiceError(f"speech recognition failed: {exc}") from exc
        return str(result.get("text", "")).strip()
