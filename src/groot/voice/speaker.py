"""Speaking answers with macOS's built-in `say`, and the start/stop chimes."""

import re
import shutil
import subprocess

from groot.errors import VoiceError

START_SOUND = "/System/Library/Sounds/Tink.aiff"
STOP_SOUND = "/System/Library/Sounds/Pop.aiff"

_MARKUP = re.compile(r"[*_`#>]+")
_BULLET = re.compile(r"^\s*(?:[-•]|\d+[.)])\s+", re.MULTILINE)
_LINK_NOTE = re.compile(r"\[link removed\]")
_SPACES = re.compile(r"[ \t]{2,}")


def speakable(text: str) -> str:
    """The answer as a listener should hear it: no markdown, one line per pause."""
    text = _LINK_NOTE.sub("", text)
    text = _BULLET.sub("", text)
    text = _MARKUP.sub("", text)
    text = _SPACES.sub(" ", text)
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    return ". ".join(line.rstrip(".:;") for line in lines) + ("." if lines else "")


def speak(text: str, *, voice: str = "") -> None:
    if shutil.which("say") is None:
        raise VoiceError("speaking answers needs macOS (the `say` command)")
    args = ["say", *(["-v", voice] if voice else [])]
    # The text goes on stdin, so nothing in it can be read as a `say` option.
    result = subprocess.run(args, input=speakable(text), text=True, check=False)
    if result.returncode != 0:
        raise VoiceError(f"`say` failed; is the voice {voice!r} installed?")


def chime(sound: str) -> None:
    """A short system sound, so you know when Groot is listening. Best effort."""
    if shutil.which("afplay"):
        subprocess.run(["afplay", sound], check=False)
