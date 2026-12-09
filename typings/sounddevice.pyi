# The part of sounddevice that groot.voice uses. The package ships no types.
from types import TracebackType
from typing import Self

import numpy as np
from numpy.typing import NDArray

class PortAudioError(Exception): ...

class InputStream:
    def __init__(self, *, samplerate: float, channels: int, dtype: str) -> None: ...
    def __enter__(self) -> Self: ...
    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None: ...
    def read(self, frames: int) -> tuple[NDArray[np.float32], bool]: ...
