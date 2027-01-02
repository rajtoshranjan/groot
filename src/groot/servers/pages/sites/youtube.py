"""YouTube: what is said in a video, from its captions.

The page holds only a player. Which captions a video has is asked for the way YouTube's own
app does, with nothing but the video's id.
"""

import json
import re
from typing import Any

import httpx2

from groot.domain.text import truncate, visible
from groot.errors import ToolError
from groot.servers.outbound import Web, decoded, https_only
from groot.servers.pages.reader import Page, Site

LIMIT = 5_000_000
DESCRIPTION_CHARS = 1_500
# How much is said between two times of the transcript.
SAID_CHARS = 600
PLAYER = httpx2.URL("https://www.youtube.com/youtubei/v1/player")
# The web page's own player is given captions only after it ran a script.
CLIENT = {"clientName": "ANDROID", "clientVersion": "20.10.38", "hl": "en"}
_HOSTS = frozenset({"youtube.com", "www.youtube.com", "m.youtube.com", "music.youtube.com"})
_SHORT_HOST = "youtu.be"
_IN_PATH = re.compile(r"/(?:embed|shorts|live|v)/([\w-]{11})(?:/|$)")
_ID = re.compile(r"[\w-]{11}")


class YouTube(Site):
    def handles(self, url: httpx2.URL) -> bool:
        return bool(video_id(url))

    async def read(self, web: Web, url: httpx2.URL) -> Page | None:
        video = video_id(url)
        player = await _json(web, PLAYER, {"context": {"client": CLIENT}, "videoId": video})
        about = player.get("videoDetails") or {}
        if not about:
            why = (player.get("playabilityStatus") or {}).get("reason") or "there is no such video"
            raise ToolError(f"YouTube doesn't show that video: {truncate(visible(why), 200)}")
        tracks = ((player.get("captions") or {}).get("playerCaptionsTracklistRenderer") or {}).get(
            "captionTracks"
        )
        said, note = "", "It has no captions, so what is said in it can't be read"
        if track := _best(tracks or []):
            said = await _transcript(web, track)
            made = ", made by YouTube and not always right" if track.get("kind") == "asr" else ""
            note = f"Transcript ({track.get('languageCode', 'unknown')}{made})" if said else note
        description = truncate(visible(about.get("shortDescription", "")), DESCRIPTION_CHARS)
        parts = [f"# Description\n\n{description}" if description else "", said]
        text = "\n\n".join(part for part in parts if part)
        return Page(
            title=visible(about.get("title", "")),
            url=f"https://www.youtube.com/watch?v={video}",
            text=text,
            linked=text,
            about=(
                f"By {visible(about.get('author', 'unknown'))}, "
                f"{_time(int(about.get('lengthSeconds') or 0))} long",
                note,
            ),
        )


def video_id(url: httpx2.URL) -> str:
    """The video an address leads to, or nothing."""
    if url.host in _HOSTS:
        if url.path == "/watch":
            found = _ID.fullmatch(url.params.get("v", ""))
            return found[0] if found else ""
        in_path = _IN_PATH.match(url.path)
        return in_path[1] if in_path else ""
    if url.host == _SHORT_HOST:
        found = _ID.fullmatch(url.path.strip("/"))
        return found[0] if found else ""
    return ""


def _best(tracks: list[dict[str, Any]]) -> dict[str, Any] | None:
    """Captions somebody wrote before those YouTube heard, and English before others."""
    return min(
        tracks,
        key=lambda track: (
            track.get("kind") == "asr",
            not str(track.get("languageCode", "")).startswith("en"),
        ),
        default=None,
    )


async def _transcript(web: Web, track: dict[str, Any]) -> str:
    """What is said, in pieces that begin with their time: "[3:45] …"."""
    url = httpx2.URL(str(track.get("baseUrl", ""))).copy_set_param("fmt", "json3")
    if url.host not in _HOSTS:
        return ""
    events = (await _json(web, url)).get("events") or []
    pieces: list[str] = []
    words: list[str] = []
    started = 0
    for event in events:
        text = "".join(str(seg.get("utf8", "")) for seg in event.get("segs") or [])
        if not text.strip():
            continue
        if not words:
            started = int(event.get("tStartMs", 0)) // 1000
        words.append(text)
        if sum(map(len, words)) >= SAID_CHARS:
            pieces.append(_piece(started, words))
            words = []
    if words:
        pieces.append(_piece(started, words))
    return "# Transcript\n\n" + "\n\n".join(pieces) if pieces else ""


def _piece(started: int, words: list[str]) -> str:
    return f"[{_time(started)}] {' '.join(visible(' '.join(words)).split())}"


def _time(seconds: int) -> str:
    hours, minutes, left = seconds // 3600, seconds // 60 % 60, seconds % 60
    return f"{hours}:{minutes:02}:{left:02}" if hours else f"{minutes}:{left:02}"


async def _json(
    web: Web, url: httpx2.URL, question: dict[str, Any] | None = None
) -> dict[str, Any]:
    answer = await web.ask(url, check=https_only, limit=lambda _: LIMIT, question=question)
    try:
        found = json.loads(decoded(answer.body, answer.charset))
    except ValueError:
        found = None
    if answer.status != 200 or not isinstance(found, dict):
        raise ToolError(f"YouTube didn't give what is said in that video ({answer.status})")
    return found
