"""The conversation the user can follow up on.

A question asked within `window` of the last answer continues that
conversation; anything later, or a question starting "new question", starts
fresh. A question asked in a conversation session (the helper's ⌥⇧/, which
keeps listening until it is pressed again) continues it however long the pause
was. There is one user, so there is one conversation, whichever client asks and on
whichever of their devices (`core/talks.py`): each hands it to the others after every
answer. Two questions at once are answered side by side; the one asked last is gone on
with, and is told of the other.
It lives in memory only: a restart forgets it. What was asked and answered stays
in the journal, which the next conversation starts from (`core/recap.py`).
"""

import hashlib
import html
import json
import re
import uuid
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any, NamedTuple

from pydantic import BaseModel, ConfigDict

from groot.agent.loop import Conversation
from groot.agent.routing import Scope
from groot.config import Effort
from groot.domain.addresses import Addresses
from groot.domain.redact import redact_text
from groot.domain.talk import NOTE_LIMIT, Note
from groot.domain.text import truncate
from groot.errors import ConfigError

# Ordinary follow-ups start fresh at this limit. Explicit sessions end on reset.
MAX_QUESTIONS = 10

_FRESH_START = re.compile(r"^\s*new (?:question|topic|conversation)\b[\s,.:;!?-]*", re.IGNORECASE)


def fresh_start(text: str) -> tuple[bool, str]:
    """Whether `text` asks to start fresh ("New question: ..."), and the question without it."""
    match = _FRESH_START.match(text)
    if match is None:
        return False, text
    return True, text[match.end() :]


# Notes kept for the next question: enough for a run of quick commands.
MAX_NOTES = 10
# How much a conversation remembers of what it holds, to compare with another device's.
MAX_PAST = 30
# A yes to a web address is gone on with at once: never too old, also without follow-ups.
AT_ONCE = timedelta(minutes=1)
# A longer transcript stays where it is, and the others go on from the last exchanges.
# In characters of JSON; a message between devices holds a little more (integrations/iroh).
TRANSCRIPT_LIMIT = 3_000_000
# Of a question and its answer, as other conversations are told of them.
QUESTION_CHARS, ANSWER_CHARS = 240, 400
_TICK = timedelta(milliseconds=1)
_NEVER = datetime(1970, 1, 1, tzinfo=UTC)


class Mark(NamedTuple):
    """The question a conversation was left at. The one asked last is gone on with."""

    at: datetime
    question: str = ""
    # Counts up when work in the background brings it further.
    turn: int = 0


class Carried(BaseModel):
    """A conversation on its way to another of the user's devices. Never on a disk."""

    model_config = ConfigDict(frozen=True)

    # Whose transcript it is: another model can't read it.
    model: str
    transcript: list[dict[str, Any]] | None
    scope: Scope
    effort: Effort | None
    questions: int
    tokens: int
    # What it was exposed to goes along, so it is no less careful there.
    read_untrusted: bool
    said: tuple[str, ...]
    now_from: int
    # None, from a device that doesn't say: then none of them stands for a yes.
    unsure: tuple[int, ...] | None = None
    done: tuple[str, ...] = ()
    addresses: Addresses = Addresses()
    notes: tuple[str, ...]
    past: tuple[Note, ...]
    on: str


class Talk(BaseModel):
    """How the conversation stands on one device, as it tells the others."""

    model_config = ConfigDict(frozen=True)

    version: str
    # When the user last started fresh: nothing from before counts.
    began: datetime
    notes: tuple[Note, ...]
    mark: Mark | None
    answered_at: datetime
    # Left out for a device that has it.
    conversation: Carried | None


@dataclass
class _Kept:
    conversation: Conversation | Carried
    last_answer: datetime
    mark: Mark


def _elsewhere(carried: Carried) -> Conversation:
    raise ConfigError("this Groot has no other device to take a conversation up from")


class Conversations:
    def __init__(
        self,
        window: timedelta,
        *,
        device: str = "",
        model: str = "",
        take_up: Callable[[Carried], Conversation] = _elsewhere,
    ) -> None:
        """`device` is the name of this one among several, `model` whose transcripts are
        read here and `take_up` opens a conversation that came from another device."""
        self._window = window
        self.device = device
        self._model = model
        self._take_up = take_up
        # Called when there is something the other devices don't know.
        self.changed: Callable[[], None] = lambda: None
        self._kept: _Kept | None = None
        self._notes: list[Note] = []
        # The question asked last, on any device, and whether that was here.
        self._asked = Mark(_NEVER)
        self._here = True
        self._began = _NEVER
        # The one a question is being asked in: it is in no slot then.
        self._running: Conversation | None = None

    def asks(self, question: str, now: datetime) -> None:
        """The user asked something here, by the id of the question."""
        self._asked, self._here = Mark(self._next(now), question), True

    def is_latest(self, question: str) -> bool:
        return self._asked.question == question

    def note(
        self,
        text: str,
        now: datetime,
        *,
        tainted: bool = False,
        opens: Iterable[str] = (),
        done: Iterable[str] = (),
    ) -> None:
        """Something done that the model's transcript doesn't show ("open
        YouTube", done without the model): told to it with the next question.
        `tainted`: it may hold what other people wrote. `opens`: web addresses the
        user said yes to, `done`: changes they did, which were made."""
        note = self._new(text, now, tainted=tainted, opens=tuple(opens), done=tuple(done))
        if self._running is not None:
            # It may be about to make the same change, for a yes they typed as well.
            self._running.state.done.update(note.done)
        self._hear([note])
        self.changed()

    def add(self, conversation: Conversation, question: str, answer: str, now: datetime) -> None:
        """An exchange that `conversation` holds now."""
        said = (
            f"Asked: {html.escape(redact_text(question, QUESTION_CHARS))} "
            f"Answered: {html.escape(redact_text(answer, ANSWER_CHARS))}"
        )
        note = self._new(said, now, tainted=conversation.state.read_untrusted, exchange=True)
        conversation.past = [*conversation.past, note][-MAX_PAST:]

    def tell(self, conversation: Conversation, now: datetime, *, in_session: bool = False) -> None:
        """Tells `conversation`, which the next question goes to, what it doesn't know.
        Outside a session, only what is as recent as a follow-up would be."""
        notes, self._notes = self._notes, []
        for note in notes:
            window = max(self._window, AT_ONCE) if note.opens else self._window
            if in_session or now - note.at <= window:
                conversation.notes.append(self._as_told(note))
                conversation.past = [*conversation.past, note][-MAX_PAST:]
                state = conversation.state
                state.read_untrusted = state.read_untrusted or note.tainted
                state.addresses = state.addresses.opening(note.opens)
                state.done.update(note.done)
        self._running = conversation

    def take(self, now: datetime, *, in_session: bool = False) -> Conversation | None:
        """The conversation to continue, if one is still open.

        An explicit session continues across pauses and question counts.
        Taking it empties the slot, so a second question asked before the first
        is answered starts its own conversation instead of sharing a transcript.
        """
        conversation = self.current(now, in_session=in_session)
        self._kept = None
        return conversation

    def current(self, now: datetime, *, in_session: bool = False) -> Conversation | None:
        """The conversation a question asked now would continue, left in its slot."""
        kept = self._kept
        if kept is None:
            return None
        if not in_session and (
            now - kept.last_answer > self._window or kept.conversation.questions >= MAX_QUESTIONS
        ):
            return None
        if isinstance(kept.conversation, Carried):
            kept.conversation = self._take_up(kept.conversation)
        return kept.conversation

    def finish(
        self,
        conversation: Conversation,
        question: str,
        now: datetime,
        *,
        in_session: bool = False,
    ) -> None:
        """`question` has been answered in `conversation`, which the user can follow up on
        unless they asked something else meanwhile: a late reply never replaces their
        current conversation. If that is on another device, it is told of this one."""
        if self.is_latest(question):
            self.keep(conversation, now, in_session=in_session)
        elif not self._here:
            self._hear(conversation.past)
            self.changed()

    def keep(self, conversation: Conversation, now: datetime, *, in_session: bool = False) -> None:
        """Keep a conversation whose last question was answered, for follow-ups.

        A session keeps it even with follow-ups turned off: that is what it is for.
        """
        if in_session or self._window > timedelta(0):
            self._kept = _Kept(conversation, now, self._asked)
            self.changed()

    def replace(self, kept: Conversation, by: Conversation, now: datetime) -> bool:
        """Continue `by` instead of `kept`, if that is still the one kept."""
        if self._kept is None or self._kept.conversation is not kept:
            return False
        mark = self._kept.mark
        self._asked = mark._replace(turn=mark.turn + 1)
        self._kept = _Kept(by, now, self._asked)
        self.changed()
        return True

    def forget(self, now: datetime) -> None:
        """The next question starts fresh, on whichever device it is asked."""
        self.asks("", now)
        self._start_fresh(self._asked.at)
        self.changed()

    # What the user's devices tell each other

    def version(self, now: datetime) -> str:
        """Tells one state of the conversation from another. Empty when there is nothing
        that a follow-up asked now would know of."""
        kept = self._kept if self._kept and self._recent(self._kept.last_answer, now) else None
        notes = [note.id for note in self._notes if self._recent(note.at, now)]
        if kept is None and not notes and not self._recent(self._began, now):
            return ""
        # The same moment is written differently on two devices.
        mark = (kept.mark.at.timestamp(), kept.mark.question, kept.mark.turn) if kept else None
        state = repr((self._began.timestamp(), mark, notes))
        return hashlib.sha256(state.encode()).hexdigest()[:16]

    def talk(self, now: datetime) -> Talk | None:
        """How it stands here, for another device. None when there is nothing to tell."""
        if not (version := self.version(now)):
            return None
        kept = self._kept if self._kept and self._recent(self._kept.last_answer, now) else None
        return Talk(
            version=version,
            began=self._began,
            notes=tuple(note for note in self._notes if self._recent(note.at, now)),
            mark=kept.mark if kept else None,
            answered_at=kept.last_answer if kept else now,
            conversation=self._carried(kept.conversation) if kept else None,
        )

    def hear(self, talk: Talk) -> bool:
        """Takes in how it stands on another device: the question asked last wins, and
        what the winner doesn't know of the other is told with the next question. Hearing
        something twice changes nothing. False when the conversation itself is missing."""
        if talk.began > self._began:
            self._start_fresh(talk.began)
            if self._asked.at <= talk.began:
                self._asked, self._here = Mark(talk.began), False
        told = list(talk.notes)
        if talk.mark is not None and talk.mark > self._asked:
            if talk.conversation is None:
                self._hear(told)
                return False
            told += self._past()
            self._asked, self._here = talk.mark, False
            self._kept = _Kept(talk.conversation, talk.answered_at, talk.mark)
        elif talk.conversation is not None:
            told += talk.conversation.past
        self._hear(told)
        return True

    # Below

    def _next(self, now: datetime) -> datetime:
        """After every question known of, also when another device's clock is ahead."""
        return max(now, self._asked.at + _TICK)

    def _recent(self, at: datetime, now: datetime) -> bool:
        return now - at <= self._window

    def _start_fresh(self, at: datetime) -> None:
        self._began = at
        self._notes = [note for note in self._notes if note.at > at]
        if self._kept is not None and self._kept.mark.at <= at:
            self._kept = None

    def _past(self) -> Sequence[Note]:
        """What the conversation gone on with holds."""
        if self._kept is not None:
            return self._kept.conversation.past
        return self._running.past if self._running else ()

    def _hear(self, notes: Iterable[Note]) -> None:
        """Keeps what the next question is to be told, each thing once."""
        known = {note.id for note in self._past()}
        found = {note.id: note for note in (*notes, *self._notes)}
        new = [note for note in found.values() if note.id not in known and note.at > self._began]
        self._notes = sorted(new, key=lambda note: note.at)[-MAX_NOTES:]

    def _new(
        self,
        text: str,
        now: datetime,
        *,
        tainted: bool,
        exchange: bool = False,
        opens: tuple[str, ...] = (),
        done: tuple[str, ...] = (),
    ) -> Note:
        return Note(
            id=uuid.uuid4().hex,
            at=max(now, self._began + _TICK),
            text=truncate(text, NOTE_LIMIT),
            tainted=tainted,
            exchange=exchange,
            opens=opens,
            done=done,
            device=self.device,
        )

    def _as_told(self, note: Note) -> str:
        text = note.text
        if note.exchange:
            text = f"Meanwhile they asked you something else. {text}"
        if note.device == self.device:
            return text
        return f"On their device “{html.escape(note.device)}”: {text}"

    def _carried(self, conversation: Conversation | Carried) -> Carried:
        if isinstance(conversation, Carried):
            return conversation
        transcript = conversation.session.transcript()
        if transcript is not None and len(json.dumps(transcript)) > TRANSCRIPT_LIMIT:
            transcript = None
        return Carried(
            model=self._model,
            transcript=transcript,
            scope=conversation.scope,
            effort=conversation.effort,
            questions=conversation.questions,
            tokens=conversation.tokens,
            read_untrusted=conversation.state.read_untrusted,
            said=tuple(conversation.state.said),
            now_from=conversation.state.now_from,
            unsure=tuple(sorted(conversation.state.unsure)),
            done=tuple(sorted(conversation.state.done)),
            addresses=conversation.state.addresses,
            notes=tuple(conversation.notes),
            past=tuple(conversation.past),
            on=conversation.on,
        )
