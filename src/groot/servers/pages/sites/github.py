"""GitHub: a repository's README and a file's own text, which its pages keep in scripts."""

import re

import httpx2

from groot.domain.text import visible
from groot.errors import ToolError
from groot.servers.outbound import Web, decoded, https_only
from groot.servers.pages.reader import Page, Site

LIMIT = 1_000_000
_NAME = r"[\w.-]+"
_REPOSITORY = re.compile(rf"/({_NAME})/({_NAME}?)(?:\.git)?/?")
_FILE = re.compile(rf"/({_NAME})/({_NAME})/(?:blob|raw)/(.+)")
# What is under a name where a user's would be.
_NOT_USERS = frozenset({"features", "marketplace", "orgs", "settings", "sponsors", "topics"})


class GitHub(Site):
    def handles(self, url: httpx2.URL) -> bool:
        return url.host in ("github.com", "www.github.com") and not url.query

    async def read(self, web: Web, url: httpx2.URL) -> Page | None:
        # As it was written: a folder may be called C#, and a # alone ends the path.
        if file := _FILE.fullmatch(url.raw_path.decode("ascii")):
            owner, repository, path = file.groups()
            raw = httpx2.URL(f"https://raw.githubusercontent.com/{owner}/{repository}/{path}")
            return await self._text(web, raw, url, url.path.rpartition("/")[2])
        found = _REPOSITORY.fullmatch(url.path)
        if not found or found[1] in _NOT_USERS:
            return None
        owner, repository = found.groups()
        readme = httpx2.URL(f"https://api.github.com/repos/{owner}/{repository}/readme")
        return await self._text(web, readme, url, f"{owner}/{repository}: README")

    async def _text(self, web: Web, source: httpx2.URL, url: httpx2.URL, title: str) -> Page | None:
        """What is at `source`, as the page `url`. Its page says more when there is none."""
        try:
            answer = await web.ask(
                source,
                check=https_only,
                limit=lambda _: LIMIT,
                headers={"Accept": "application/vnd.github.raw+json"},
            )
        except ToolError:
            return None
        if answer.status != 200 or answer.cut or b"\x00" in answer.body:
            return None
        text = visible(decoded(answer.body, answer.charset)).strip()
        return Page(title, str(url), text, text) if text else None
