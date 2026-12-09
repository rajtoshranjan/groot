"""Permission levels and the policy the agent loop enforces before every tool call.

A tool's level is set in config/servers.toml when its server is registered,
never by the server itself, so a new tool cannot quietly gain power.
"""

from dataclasses import dataclass
from enum import StrEnum


class PermissionLevel(StrEnum):
    READ = "read"
    REVERSIBLE_WRITE = "reversible_write"
    IRREVERSIBLE_WRITE = "irreversible_write"
    PHYSICAL = "physical"


class Decision(StrEnum):
    ALLOW = "allow"
    CONFIRM = "confirm"
    DENY = "deny"


@dataclass
class RunState:
    """What the current run has been exposed to."""

    read_untrusted: bool = False


def decide(level: PermissionLevel, run: RunState, *, clean_run_only: bool = False) -> Decision:
    """Decide whether a tool call may run now.

    `clean_run_only` marks tools that must never act on what other people
    wrote, such as writing to memory. Physical tools always behave this way.
    """
    if run.read_untrusted and (clean_run_only or level is PermissionLevel.PHYSICAL):
        return Decision.DENY
    if level is PermissionLevel.READ:
        return Decision.ALLOW
    # Every write and every physical action needs the user's confirmation.
    return Decision.CONFIRM
