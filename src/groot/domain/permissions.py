"""Permission levels and the policy the agent loop enforces before every tool call.

A tool's level is set in config/servers.toml when its server is registered,
never by the server itself, so a new tool cannot quietly gain power.
"""

from collections.abc import Sequence
from dataclasses import dataclass, field, replace
from enum import StrEnum

from groot.domain.addresses import Addresses


class PermissionLevel(StrEnum):
    READ = "read"
    # Changes only Groot's own data on this machine: nobody else sees it, it
    # reaches no outside system, and one call undoes it (a reminder). Runs
    # without asking, like a read.
    PRIVATE_WRITE = "private_write"
    # Typed by the client into the field the user had focused on their Mac.
    # Never submits, never presses a key, so the user sees it before sending.
    # Runs without asking, even after untrusted content (the user's decision).
    LOCAL_INPUT = "local_input"
    # Clicks, keys and typing on the user's Mac, done by the helper while they
    # watch a task they asked for, and only when the client says it can act.
    # Runs without asking, even after untrusted content: every screen is other
    # people's text. The helper is the guard: it refuses terminals, password
    # managers and password fields, asks before Send/Buy/Delete-style clicks,
    # and Esc stops the task.
    LOCAL_CONTROL = "local_control"
    REVERSIBLE_WRITE = "reversible_write"
    IRREVERSIBLE_WRITE = "irreversible_write"
    PHYSICAL = "physical"


class Decision(StrEnum):
    ALLOW = "allow"
    CONFIRM = "confirm"
    # Allowed if the user asked for it in their own words, else confirmed.
    IF_ASKED = "if_asked"
    # Allowed if the user's own words already ordered exactly this, else confirmed.
    IF_ORDERED = "if_ordered"


_NO_CONFIRMATION = frozenset(
    {
        PermissionLevel.READ,
        PermissionLevel.PRIVATE_WRITE,
        PermissionLevel.LOCAL_INPUT,
        PermissionLevel.LOCAL_CONTROL,
    }
)


# What the user may approve once and for all. Never a physical action.
MAY_BE_APPROVED = frozenset({PermissionLevel.REVERSIBLE_WRITE, PermissionLevel.IRREVERSIBLE_WRITE})


@dataclass
class RunState:
    """What the current run has been exposed to."""

    read_untrusted: bool = False
    # What the user said in this conversation, in their own words.
    said: list[str] = field(default_factory=list)
    # Where in `said` the request being answered starts.
    now_from: int = 0
    # Which of `said` never stand for a yes: an open microphone heard them, with Voice ID on.
    unsure: set[int] = field(default_factory=set)
    # What was known about the user when the conversation opened (profile.md).
    profile: str = ""
    # The web addresses others than the model have named in it.
    addresses: Addresses = field(default_factory=Addresses)
    # What ran in it without a click, each as one text: the same again needs one.
    done: set[str] = field(default_factory=set)

    def asks(self, text: str, *, sure: bool = True) -> None:
        """A new request. `sure`: it may stand for a yes to what it orders."""
        self.now_from = len(self.said)
        self.adds(text, sure=sure)

    def adds(self, text: str, *, sure: bool = True) -> None:
        """More about the request being answered."""
        if not sure:
            self.unsure.add(len(self.said))
        self.said.append(text)

    def takes_back(self) -> None:
        """The request wasn't one: nothing of it counts as the user's words."""
        del self.said[self.now_from :]
        self.unsure = {place for place in self.unsure if place < self.now_from}

    def orders(self) -> tuple[list[str], list[str]]:
        """The words that can stand for a yes: what was said before, and now. None of this
        request do once it holds some that can't: those may have been "but show me first"."""
        before = [text for n, text in enumerate(self.said[: self.now_from]) if n not in self.unsure]
        heard = any(n >= self.now_from for n in self.unsure)
        return before, [] if heard else self.said[self.now_from :]

    def copy(self) -> "RunState":
        """The same, for another conversation to go on from."""
        return replace(self, said=list(self.said), unsure=set(self.unsure), done=set(self.done))


def decide(
    level: PermissionLevel,
    run: RunState,
    *,
    asked_only: bool = False,
    confirm_after_untrusted: bool = False,
    opens: Sequence[str] = (),
    approved: bool = False,
    words_count: bool = False,
) -> Decision:
    """Decide whether a tool call may run now.

    `asked_only` marks servers whose changes must come from the user, never
    from what other people wrote, such as memory. Having read other people's
    text is no reason to refuse the user: it only means their own words, or
    their yes to the exact change, must be behind it.

    `confirm_after_untrusted` marks servers whose changes are too hard to judge
    from the user's words, such as a script Groot wrote: after other people's
    text, only a yes to the exact change will do.

    `opens` are the web addresses the call would open, now or later. After other people's
    text, one that nobody named could carry out what was read, so it needs a yes to exactly
    that.

    `approved` says that a rule the user made covers this call (docs/approvals.md). After
    other people's text the rule isn't enough by itself: the user must want it now.

    `words_count` says that an order in the user's own words is as good as a click. Only so
    for what can be undone; the rest needs a rule or a click.
    """
    if level not in _NO_CONFIRMATION:
        # Writes others can see, and every physical action.
        if approved and level in MAY_BE_APPROVED:
            return Decision.IF_ORDERED if run.read_untrusted else Decision.ALLOW
        if words_count and level is PermissionLevel.REVERSIBLE_WRITE:
            return Decision.IF_ORDERED
        return Decision.CONFIRM
    if not run.read_untrusted:
        return Decision.ALLOW
    if not all(run.addresses.knows(a, run.said) for a in opens):
        return Decision.CONFIRM
    if level is not PermissionLevel.READ:
        if confirm_after_untrusted:
            return Decision.CONFIRM
        if asked_only:
            return Decision.IF_ASKED
    return Decision.ALLOW
