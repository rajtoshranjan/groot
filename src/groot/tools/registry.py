"""The server registry: which MCP servers the agent may use, and with what power.

Adding a capability means adding an entry to config/servers.toml. The agent
loop never changes.
"""

import re
import sys
import tomllib
from pathlib import Path
from typing import Self

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from groot.domain.permissions import PermissionLevel
from groot.errors import ConfigError

SERVER_NAME = re.compile(r"^[a-z][a-z0-9_]{0,23}$")


class ServerSpec(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    name: str
    # Exactly one way to reach the server.
    module: str | None = None  # a first-party server, run as `python -m <module>`
    command: str | None = None  # any stdio server
    args: tuple[str, ...] = ()
    url: str | None = None  # a Streamable HTTP server

    env: dict[str, str] = Field(default_factory=dict)
    permission: PermissionLevel = PermissionLevel.READ
    tool_permissions: dict[str, PermissionLevel] = Field(default_factory=dict)
    # True when results can carry text written by other people (mail, invites).
    untrusted_content: bool = False
    # Tools refused outright once a run has read untrusted content.
    clean_run_only: bool = False
    # Tools Groot's own jobs may call but the model is never offered.
    internal_tools: tuple[str, ...] = ()

    @model_validator(mode="after")
    def _check(self) -> Self:
        if not SERVER_NAME.match(self.name):
            raise ValueError(
                f"server name {self.name!r} must be lowercase letters, digits or _, max 24 chars"
            )
        targets = [t for t in (self.module, self.command, self.url) if t]
        if len(targets) != 1:
            raise ValueError(f"server {self.name!r} needs exactly one of module, command or url")
        if self.args and not self.command:
            raise ValueError(f"server {self.name!r}: args only apply to command")
        return self

    def permission_for(self, tool_name: str) -> PermissionLevel:
        return self.tool_permissions.get(tool_name, self.permission)

    def stdio_command(self) -> tuple[str, list[str]] | None:
        if self.module:
            return sys.executable, ["-m", self.module]
        if self.command:
            return self.command, list(self.args)
        return None


def load_servers(path: Path) -> list[ServerSpec]:
    try:
        raw = tomllib.loads(path.read_text())
    except FileNotFoundError:
        raise ConfigError(f"server registry not found: {path}") from None
    except tomllib.TOMLDecodeError as exc:
        raise ConfigError(f"{path}: {exc}") from exc

    specs: list[ServerSpec] = []
    for name, entry in raw.get("servers", {}).items():
        try:
            specs.append(ServerSpec(name=name, **entry))
        except ValidationError as exc:
            raise ConfigError(f"{path}: server {name!r}: {exc}") from exc
    return specs
