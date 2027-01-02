"""The one way a made tool reaches a website or a folder.

The sandbox a script runs in has no network and no files. What it is given
instead are `fetch`, `list_files` and `read_file`, which end up here, with what
the user approved for that tool looked up on every call. Reading only: a GET
to an approved website, or a text file in an approved folder.
"""

import json
import os
from collections.abc import Mapping, Sequence
from html.parser import HTMLParser
from pathlib import Path
from typing import Any

import httpx2

from groot.domain.made import Scalar
from groot.errors import ToolError
from groot.servers.files import KEY_FILES, read_inside
from groot.servers.outbound import Resolve, Web, decoded, https_only, resolve

FETCH_BYTES = 1_000_000
FILE_BYTES = 1_000_000
MAX_LISTED = 500
TEXT_FILES = frozenset(
    {".txt", ".md", ".csv", ".tsv", ".json", ".toml", ".yaml", ".yml", ".xml", ".log"}
)
_TEXT_TYPES = ("text/", "application/json", "application/xml", "application/x-ndjson")
_TEXT_ENDINGS = ("+json", "+xml")


class Gate:
    def __init__(
        self,
        *,
        data_dir: Path,
        home: Path | None = None,
        transport: httpx2.AsyncBaseTransport | None = None,
        resolve: Resolve = resolve,
    ) -> None:
        self._data_dir = data_dir
        self._home = home or Path.home()
        self._web = Web(transport=transport, resolve=resolve)

    # Websites

    async def fetch(
        self, sites: Sequence[str], url: str, params: Mapping[str, Scalar]
    ) -> dict[str, Any]:
        """GET a page of an approved website. Raises ToolError for anything else."""
        try:
            target = httpx2.URL(url)
            if params:
                target = target.copy_merge_params(dict(params))
        except (httpx2.InvalidURL, TypeError, ValueError) as exc:
            raise ToolError("that is not a web address") from exc
        answer = await self._web.ask(
            target,
            check=lambda url: _checked(url, sites),
            limit=_text_only,
            headers={"Accept": "application/json, text/*;q=0.9, */*;q=0.5"},
        )
        if answer.cut:
            raise ToolError(f"it is over {FETCH_BYTES // 1_000_000} MB")
        text = decoded(answer.body, answer.charset)
        return {
            "status": answer.status,
            "url": str(answer.url),
            **_contents(answer.kind, text),
        }

    # Folders

    def folder(self, folder: str) -> Path:
        """The folder as it is on disk, if it may be shared at all. Raises ToolError."""
        path = self._path(folder)
        if not path.is_absolute():
            raise ToolError(f"{folder!r} is not a full path")
        try:
            real = path.resolve(strict=True)
            inside = {_identity(p) for p in (real, *real.parents)}
        except OSError as exc:
            raise ToolError(f"there is no folder {folder!r}") from exc
        if not real.is_dir():
            raise ToolError(f"{folder!r} is not a folder")
        # Compared as the disk knows them: "library" is Library on a Mac.
        private = [p for p in (self._home / "Library", self._data_dir) if p.exists()]
        within = {_identity(p) for p in private}
        around = {
            _identity(p)
            for base in (self._home, *(p.resolve() for p in private))
            for p in (base, *base.parents)
        }
        hidden = any(part.startswith(".") for part in real.parts)
        if hidden or inside & within or _identity(real) in around:
            raise ToolError(f"{folder!r} can't be shared: choose a folder of documents")
        return real

    def list_files(self, folders: Sequence[str], folder: str) -> dict[str, Any]:
        """The text files in an approved folder and the folders in it."""
        root, inner = self._approved(folders, folder)
        files: list[dict[str, Any]] = []
        for directory, inside, names in os.walk(root / inner, followlinks=False):
            inside[:] = sorted(name for name in inside if not name.startswith("."))
            for name in sorted(names):
                path = Path(directory) / name
                if name.startswith(".") or path.suffix.lower() not in TEXT_FILES:
                    continue
                if path.is_symlink():
                    continue
                if len(files) == MAX_LISTED:
                    return {"files": files, "more": True}
                info = path.stat()
                files.append({"path": str(path), "bytes": info.st_size, "changed": info.st_mtime})
        return {"files": files, "more": False}

    def read_file(self, folders: Sequence[str], path: str) -> dict[str, Any]:
        """A text file in an approved folder."""
        wanted = self._path(path)
        if wanted.suffix.lower() not in TEXT_FILES - KEY_FILES:
            raise ToolError(f"only text files can be read: {', '.join(sorted(TEXT_FILES))}")
        root, inner = self._approved(folders, str(wanted))
        try:
            raw = read_inside(root, inner, FILE_BYTES)
        except OSError as exc:
            raise ToolError(f"{wanted.name!r} could not be read") from exc
        if len(raw) > FILE_BYTES:
            raise ToolError(f"{wanted.name!r} is over {FILE_BYTES // 1_000_000} MB")
        return {"path": str(root / inner), "text": raw.decode("utf-8-sig", "replace")}

    def _path(self, path: str) -> Path:
        return self._home / path[2:] if path.startswith("~/") else Path(path)

    def _approved(self, folders: Sequence[str], path: str) -> tuple[Path, Path]:
        """The approved folder `path` is in, and where in it."""
        wanted = self._path(path)
        for approved in folders:
            for base in (approved, os.path.realpath(approved)):
                if wanted.is_relative_to(base) and ".." not in wanted.parts:
                    inner = wanted.relative_to(base)
                    if any(part.startswith(".") for part in inner.parts):
                        break
                    return self.folder(approved), inner
        raise ToolError(f"{path!r} is not in a folder this tool may read")


def _checked(url: httpx2.URL, sites: Sequence[str]) -> httpx2.URL:
    host = https_only(url).raw_host.decode("ascii").lower()
    if host not in sites:
        raise ToolError(
            f"this tool may not read {host}: it may read {', '.join(sites) or 'no website'}"
        )
    return url


def _text_only(kind: str) -> int:
    if not (kind.startswith(_TEXT_TYPES) or kind.endswith(_TEXT_ENDINGS)):
        raise ToolError(f"it is not text but {kind or 'something unnamed'}")
    return FETCH_BYTES


def _identity(path: Path) -> tuple[int, int]:
    info = path.stat()
    return info.st_dev, info.st_ino


def _contents(kind: str, text: str) -> dict[str, Any]:
    """The page by what it is: parsed JSON, a web page's words and source, or text."""
    if kind == "application/json" or kind.endswith("+json"):
        try:
            return {"json": json.loads(text)}
        except (ValueError, RecursionError):
            return {"text": text}
    if kind in ("text/html", "application/xhtml+xml"):
        reader = _Words()
        reader.feed(text)
        reader.close()
        return {"text": reader.words(), "html": text}
    return {"text": text}


class _Words(HTMLParser):
    """The words of a web page, a line for each block."""

    _LEFT_OUT = frozenset({"script", "style", "noscript", "template", "svg"})
    _BLOCKS = frozenset(
        {"address", "article", "aside", "blockquote", "br", "dd", "div", "dl", "dt", "footer"}
        | {"h1", "h2", "h3", "h4", "h5", "h6", "header", "hr", "li", "main", "nav", "ol", "p"}
        | {"pre", "section", "table", "td", "th", "title", "tr", "ul"}
    )

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self._parts: list[str] = []
        self._skipping = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in self._LEFT_OUT:
            self._skipping += 1
        elif tag in self._BLOCKS:
            self._parts.append("\n")

    def handle_endtag(self, tag: str) -> None:
        if tag in self._LEFT_OUT:
            self._skipping = max(0, self._skipping - 1)
        elif tag in self._BLOCKS:
            self._parts.append("\n")

    def handle_data(self, data: str) -> None:
        if not self._skipping:
            self._parts.append(data)

    def words(self) -> str:
        lines = (" ".join(line.split()) for line in "".join(self._parts).splitlines())
        return "\n".join(line for line in lines if line)
