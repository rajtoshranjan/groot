# The part of mlx_whisper that groot.voice uses. The package ships no types.
from typing import Any

import numpy as np
from numpy.typing import NDArray

def transcribe(
    audio: str | NDArray[np.float32],
    *,
    path_or_hf_repo: str = ...,
    language: str | None = ...,
    verbose: bool | None = ...,
    condition_on_previous_text: bool = ...,
) -> dict[str, Any]: ...
