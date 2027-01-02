"""The voice runtime (`groot voice`): one microphone-to-speaker loop for every client.

It holds no client's logic. A client sends commands (hold to talk, arm, stop)
and gets events back (state, loudness, what was heard, the reply); the engines
are whatever the settings name. The Mac helper drives it over stdin and
stdout; on Linux (a Raspberry Pi, Ubuntu) it runs on its own and `groot voice-ctl`
drives it.

- **Hold:** `hold_start` opens the microphone; `hold_end` closes it and asks.
- **Talk:** `talk` asks one question without a key to hold: a pause ends it.
- **Armed:** `arm` listens for the wake phrase and drops everything else on the
  device. The wake phrase wakes it: it asks each thing said once you pause,
  and stays awake for follow-ups until `voice_awake_seconds` pass in silence,
  nothing has been meant for it for `ASIDE_SECONDS` or a sleep phrase is said;
  then it waits for the wake phrase again. Every
  question while armed is one conversation; `disarm` closes the microphone.
- The microphone is closed while Groot works out an answer, and while it
  speaks one to a held question, except in a conversation with a client that
  acts on the Mac: then it stays open while a task runs, for stopping,
  pausing or correcting it (`steer.py`); everything else said is dropped.
- The pause that ends a question follows the words (`domain/intent.py`):
  shorter for "stop" or a finished sentence, longer for "open the...".
- While an awake Groot speaks, the microphone stays open:
  Groot keeps speaking through noise and other speech, and stops to listen
  only at a stop phrase or the wake phrase (`barge.py`).
- Long work goes on in the background, so Groot is free for the next question.
  How it ended is shown at once and said when nobody is talking: never over the
  user or an answer.
- With the voice off (`voice_output`), nothing is said: the client shows the
  same words, and the microphone works as before.
"""

import contextlib
import queue
import threading
import time
import uuid
from collections import deque
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

from groot import client
from groot.config import Settings
from groot.domain.intent import Intent, answers, classify, pause_scale
from groot.domain.text import truncate
from groot.errors import GrootError, VoiceError
from groot.voice.audio import FRAME_SECONDS, FrameSource, loudness
from groot.voice.barge import after_interrupt, listen_over
from groot.voice.base import (
    Microphone,
    Speaker,
    Synthesizer,
    Transcriber,
    TranscriptStream,
    VoiceCheck,
    WakeDetector,
    WakeStream,
)
from groot.voice.chimes import Chimes, Cue
from groot.voice.endpoint import Endpointer
from groot.voice.phrases import after_wake, contains, is_only, only_wake, phrases
from groot.voice.steer import SteerListener

# Audio kept from while Groot spoke, so the stop phrase and what follows it
# reach the question: words are reported a second or two late, and a stop
# word counts only once the next word has settled it.
TALK_OVER_SECONDS = 5.0
READ_TIMEOUT = 0.2
FRAME_TIMEOUT = 3.0
WAKE_RETRY_DELAYS = (0.25, 1.0, 2.0)
JOIN_SECONDS = 5.0
# Between two tries to hear of finished work while the service is away.
RETRY_SECONDS = 3.0
# How long an awake Groot goes on listening to talk that isn't meant for it. A pause of
# `voice_awake_seconds` ends it sooner.
ASIDE_SECONDS = 30.0
# How long ago Groot's name can have been said, when its words come as they are spoken and
# when only a pause ends them.
NAME_SECONDS = 3.0
NAME_AND_PAUSE_SECONDS = 10.0
# The most an answer waits to hear whether another device gives it. It is mostly known
# before the user has finished speaking.
WHOSE_SECONDS = 1.5
# Said to Groot, but nothing that another device could answer in its place.
NO_QUESTION = (Intent.STOP, Intent.PAUSE, Intent.END, Intent.FILLER)
# How much of a question is said again before its answer.
ABOUT_LIMIT = 60

Emit = Callable[[dict[str, Any]], None]


Say = Callable[[str], None]


class Service(Protocol):
    """What the runtime needs from Groot: asking, starting a conversation afresh,
    saying that a question is on its way, and hearing how background work ended."""

    def ask(self, event: dict[str, object], say: Say | None = None) -> dict[str, Any]:
        """The whole result. `say`, when given, gets each sentence of a spoken
        reply as the model writes it, before the result comes."""
        ...

    def reset(self) -> None: ...

    def prepare(self, *, in_session: bool) -> None: ...

    def heard(
        self, how: str, *, level: float, within: float, checks: bool = False
    ) -> dict[str, Any]:
        """Says how loud the user was heard here, never what they said, since other
        devices may have heard them too (core/nearest.py). `answer`: whether it is this
        one that answers; `others`: whether there are any. `checks`: it says next whether
        the voice was `recognized` or `refused`."""
        ...

    def finished(self, after: str | None) -> dict[str, Any] | None:
        """The next work that ended in the background, waiting a while for one.
        `after` is the last one that was told."""
        ...


class HttpService:
    def __init__(self, settings: Settings) -> None:
        self._settings = settings

    def ask(self, event: dict[str, object], say: Say | None = None) -> dict[str, Any]:
        event = event | {"device": client.device_id(self._settings)}
        if say is None:
            return client.ask(self._settings, event)
        return client.ask_streaming(self._settings, event, say)

    def reset(self) -> None:
        client.request(self._settings, "POST", "/conversation/reset", timeout=3)

    def prepare(self, *, in_session: bool) -> None:
        client.request(
            self._settings, "POST", "/conversation/prepare", {"in_session": in_session}, timeout=3
        )

    def heard(
        self, how: str, *, level: float, within: float, checks: bool = False
    ) -> dict[str, Any]:
        told = {"how": how, "level": level, "within": within, "checks": checks}
        answer: dict[str, Any] = client.request(
            self._settings, "POST", "/voice/heard", told, timeout=5
        )
        return answer

    def finished(self, after: str | None) -> dict[str, Any] | None:
        return client.next_finished(self._settings, after)


class _Call:
    """Whether what was said is this device's to answer, once the service knows."""

    def __init__(self) -> None:
        self.known = threading.Event()
        self.answer = True
        self.others = False
        # Whether another device wants to know if the voice was the user's.
        self.verdict_due = False


class Spoken:
    """A reply being said: the sentences the service streams while the model
    writes them, then whatever the whole result leaves to say."""

    def __init__(self, *, whole: bool = False) -> None:
        self.turn = uuid.uuid4().hex
        # Nothing is said as it comes, so it is ready only once it has ended.
        self._whole = whole
        self.cancelled = threading.Event()
        self._lines: queue.Queue[str | None] = queue.Queue()
        self._said: list[str] = []
        # Something to say has come, or the reply has ended.
        self.ready = threading.Event()
        # The service has finished the run: there is nothing left to stop there.
        self.ended = False

    @property
    def text(self) -> str:
        """Everything to say that has come so far."""
        return " ".join(self._said)

    def add(self, text: str) -> None:
        if not self.cancelled.is_set() and text.strip():
            self._said.append(text)
            self._lines.put(text)
            if not self._whole:
                self.ready.set()

    def end(self) -> None:
        self.ended = True
        self._lines.put(None)
        self.ready.set()

    def pieces(self, stopped: Callable[[], bool]) -> Iterator[str]:
        """What to say next: everything that has come since the last piece,
        waiting for more until the reply ends or `stopped()`."""
        while not stopped():
            try:
                line = self._lines.get(timeout=READ_TIMEOUT)
            except queue.Empty:
                continue
            batch = [line]
            while batch[-1] is not None and not self._lines.empty():
                batch.append(self._lines.get_nowait())
            words = [text for text in batch if text is not None]
            if words:
                yield " ".join(words)
            if batch[-1] is None:
                return


@dataclass
class Engines:
    transcriber: Transcriber
    synthesizer: Synthesizer
    wake: WakeDetector
    microphone: Microphone
    chimes: Chimes

    def prepare(self) -> None:
        self.transcriber.prepare()
        self.synthesizer.prepare()
        self.wake.prepare()
        self.microphone.prepare()


@dataclass(frozen=True)
class ClientAbilities:
    """What the client driving the runtime can do with an answer."""

    name: str = "voice"
    can_fill: bool = False
    can_control: bool = False


class _Stopped(VoiceError):
    """The current activity was ended: disarmed, or replaced by a new question."""


class _News(Exception):
    """Nobody is talking, and there is something to tell the user."""


class VoiceRuntime:
    def __init__(
        self,
        settings: Settings,
        engines: Engines,
        service: Service,
        emit: Emit,
        abilities: ClientAbilities = ClientAbilities(),
    ) -> None:
        self._settings = settings
        self._engines = engines
        self._service = service
        self._emit = emit
        self._abilities = abilities
        self._wake_phrases = phrases(settings.voice_wake_phrases)
        self._sleep_phrases = phrases(settings.voice_sleep_phrases)
        self._stop_phrases = phrases(settings.voice_interrupt_phrases) + self._wake_phrases
        self._lock = threading.Lock()
        self._activity: threading.Thread | None = None
        # Owned by the activity thread, including while the speaker is playing.
        self._inflight: Spoken | None = None
        self._cancel = threading.Event()
        self._stop_answer = threading.Event()
        self._hold_end = threading.Event()
        self._hold_cancelled = False
        self._hold_screen: str | None = None
        self._hear_stop = threading.Event()
        self._speech = threading.Lock()
        # The user turned spoken responses off: they are shown, never said.
        self._muted = False
        # Set while the synthesizer may be saying something.
        self._sounding = threading.Event()
        # Set while the helper needs the microphone or the speaker (a
        # confirmation card): a task's steer listener lets go of it meanwhile.
        self._yield_mic = threading.Event()
        # What the helper's card on screen asks, to tell an answer from other talk.
        self._card = ""
        # What was heard was meant for someone else: say nothing, and keep listening.
        self._overheard = False
        # Seconds listened since the last thing that was meant for Groot.
        self._aside = 0.0
        # Whose what is being said is to answer, and how loud the last thing said was.
        self._call = _Call()
        self._loudest = 0.0
        # The session ended from a steer ("that's all"): sleep after the answer.
        self._ended = False
        # A new command said while a task ran: asked as soon as that task stops.
        self._switch_to: str | None = None
        # What ended in the background and is still to be said aloud.
        self._news: deque[str] = deque()
        self._closed = threading.Event()
        # The activity was ended for a new question: what the last one asked for goes on.
        self._replaced = False
        self._paused = False
        self._needs_reset = False
        # What hearing the latest question took, in ms, sent with it for `groot perf`.
        self._timings: dict[str, int] = {}
        self._turn = 0
        self._accepted = threading.Event()
        self._can_fill = False
        self.armed = False
        self.state = "idle"
        self._speaker: Speaker | None = None
        self._voice_error = ""
        self._check_voice: VoiceCheck | None = None
        self._validate_at = 0.0
        self._last_notice = float("-inf")
        self._seen_mics: set[str] = set()
        self._learning = False
        self._deliberate = False
        self._load_voice_id(settings.voice_id)

    def _load_voice_id(self, enabled: bool) -> None:
        if self._speaker:
            self._speaker.close()
        self._speaker = None
        self._voice_error = ""
        self._settings.voice_id = enabled
        if enabled:
            try:
                from groot.voice.registry import build_speaker

                self._speaker = build_speaker(self._settings)
            except (ImportError, OSError, GrootError) as exc:
                self._voice_error = (
                    str(exc)
                    if isinstance(exc, GrootError)
                    else "Install the voice-id extra and run groot voice-id learn."
                )

    def _identity(self) -> dict[str, object]:
        return {"voice_id": self._settings.voice_id, "voice_id_error": self._voice_error}

    def _valid(self) -> bool:
        if self._speaker:
            try:
                self._speaker.validate()
            except VoiceError as exc:
                self._voice_error = str(exc)
        return not self._voice_error

    def _reject(self, named: bool) -> None:
        now = time.monotonic()
        notify = named and now - self._last_notice >= 60
        if notify:
            self._last_notice = now
            if not self._abilities.can_control:
                self._engines.chimes.play(Cue.ERROR)
        self._emit({"event": "unrecognized", "notify": notify})

    def _recognize(self, check: VoiceCheck | None) -> bool:
        if not self._valid():
            return False
        if check is None:
            return not self._settings.voice_id
        try:
            return check.finish()
        except VoiceError as exc:
            self._voice_error = str(exc)
            return False

    def _recognized(self, check: VoiceCheck | None) -> bool:
        """The same for a question. Another device that heard it too may be waiting to hear."""
        known = self._recognize(check)
        if self._call.verdict_due:
            self._call.verdict_due = False
            self._background(self._tell_verdict, known)
        return known

    def _new_input(self, source: FrameSource) -> None:
        name = source.device_name
        if self._speaker and name and name not in self._seen_mics:
            self._seen_mics.add(name)
            if not self._speaker.known(name):
                self._emit(
                    {
                        "event": "notice",
                        "message": f"Voice ID can learn {name} in Voice settings.",
                    }
                )

    def ready(self) -> None:
        """Only start listening once we own the control socket."""
        self._emit({"event": "ready", "armed": False, **self._identity()})
        self._background(self._hear_of_finished)
        if self._settings.voice_arm_at_start:
            self.handle({"command": "arm"})

    def handle(self, command: dict[str, Any]) -> dict[str, Any]:
        """The socket and stdin can issue commands concurrently."""
        with self._lock:
            self._command(command)
            status: dict[str, Any] = {"state": self.state, "armed": self.armed}
            if self._settings.voice_id:
                status.update(self._identity())
            return status

    def _command(self, command: dict[str, Any]) -> None:
        if self._learning and command.get("command") in (
            "hold_start",
            "talk",
            "arm",
            "toggle",
            "pause",
            "resume",
            "voice_id_begin",
        ):
            raise VoiceError("Wait for Voice ID setup to finish.")
        match command.get("command"):
            case "voice_id_begin":
                if (
                    self._paused
                    or self._deliberate
                    or self._yield_mic.is_set()
                    or self.state in ("working", "thinking", "speaking")
                ):
                    raise VoiceError("Finish the current request before setting up Voice ID.")
                self._command({"command": "pause"})
                self._learning = True
            case "voice_id_end":
                if not self._learning:
                    raise VoiceError("Voice ID setup state changed.")
                from groot.settings_catalog import env_file

                self._learning = False
                try:
                    enabled = Settings(_env_file=env_file()).voice_id
                except ValueError:
                    enabled = True
                self._load_voice_id(enabled)
                self._emit({"event": "voice_id", **self._identity()})
                if self._voice_error:
                    self.armed = False
                self._command({"command": "resume"})
            case "hold_start":
                self._one(self._hold)
            case "hold_end":
                screen = command.get("screen")
                if screen:
                    path = Path(str(screen))
                    if (
                        path.parent.resolve() != (self._settings.data_dir / "tmp").resolve()
                        or not path.match("screen-*.json")
                        or path.is_symlink()
                    ):
                        self._hold_cancelled = True
                        self._hold_end.set()
                        raise VoiceError("invalid helper capture path")
                    self._hold_screen = str(path)
                    if not self._deliberate or not self._activity or not self._activity.is_alive():
                        _discard(self._hold_screen)
                self._hold_end.set()
            case "hold_cancel":
                self._hold_cancelled = True
                self._hold_end.set()
            case "talk":
                if self._paused:
                    raise VoiceError("wait for the typed request to finish before talking")
                self._one(self._talk)
            case "arm" | "disarm" | "toggle" as action:
                arm = not self.armed if action == "toggle" else action == "arm"
                if arm and self._paused:
                    raise VoiceError("wait for the typed request to finish before arming")
                if arm and not self.armed and not self._valid():
                    self._load_voice_id(True)
                    self._emit({"event": "voice_id", **self._identity()})
                    if self._voice_error:
                        self._emit({"event": "error", "message": self._voice_error})
                        return
                if arm and not self.armed:
                    self._start(self._armed, armed=True)
                elif not arm and self.armed:
                    self._end_activity()
                    self._engines.chimes.play(Cue.DISARMED)
                    self._set("idle")
                    self._reset()
            case "pause":
                # A typed Mac request temporarily owns the control endpoint.
                armed = self.armed
                self._end_activity(replaced=True)
                self.armed = armed
                self._paused = True
                self._set("paused")
            case "resume":
                if self._paused and self.armed:
                    self._start(self._listen_armed, armed=True)
                else:
                    self._set("idle")
                self._paused = False
            case "stop":
                self._stop_answer.set()
                self._hear_stop.set()
                self._engines.synthesizer.stop()
            case "voice_output":
                self._muted = command.get("on") is False
                if self._muted:
                    self._background(self._hush)
            case "proceed":
                # Only the helper can acknowledge the focused field and open
                # its guarded control endpoint for this particular question.
                if command.get("turn") == self._turn:
                    self._can_fill = command.get("can_fill") is True
                    self._accepted.set()
            case "say":
                self._yield_mic.set()
                self._card = str(command.get("text", ""))
                self._background(self._say, self._card, command.get("id"))
            case "hear_one":
                self._yield_mic.set()
                self._hear_stop.set()
                self._hear_stop = threading.Event()
                self._background(self._hear_one, self._hear_stop, command.get("id"))
            case "hear_stop":
                self._hear_stop.set()
                self._yield_mic.clear()
            case "status":
                if not self._valid() and self.armed and not self._deliberate and not self._paused:
                    self._end_activity()
                    self._block()
            case _:
                raise VoiceError("unknown voice command")

    def close(self) -> None:
        self._closed.set()
        with (
            self._lock,
            contextlib.closing(self._engines.synthesizer),
            contextlib.closing(self._engines.transcriber),
        ):
            self._end_activity()
            if self._speaker:
                self._speaker.close()

    def closed(self, *, within: float) -> bool:
        """Whether it has closed, waiting this many seconds for it."""
        return self._closed.wait(within)

    @property
    def quiet(self) -> bool:
        """Whether nothing goes on, but for listening for its name."""
        with self._lock:
            busy = self._activity is not None and self._activity.is_alive()
            waiting = self.armed and self.state == "armed"
            return not (self._paused or self._news or self._sounding.is_set()) and (
                waiting or not busy
            )

    def _one(self, ask: Callable[[], None]) -> None:
        """Borrow an armed microphone without resetting the conversation."""

        def run() -> None:
            try:
                ask()
            finally:
                self._deliberate = False
            if self.armed and not self._cancel.is_set():
                self._listen_armed()

        self._start(run, armed=self.armed, deliberate=True)

    def _start(
        self, activity: Callable[[], None], *, armed: bool, deliberate: bool = False
    ) -> None:
        self._end_activity(replaced=True)
        self._cancel.clear()
        self._stop_answer.clear()
        self._hold_end.clear()
        self._hold_cancelled = False
        self._hold_screen = None
        self.armed = armed
        self._deliberate = deliberate
        self._activity = threading.Thread(target=self._run, args=(activity,), daemon=True)
        self.state = "armed" if armed else "listening"
        self._activity.start()

    def _end_activity(self, *, replaced: bool = False) -> None:
        self._replaced = replaced
        self._cancel.set()
        self._stop_answer.set()
        self._hold_end.set()
        self._hear_stop.set()
        self._engines.synthesizer.stop()
        self.armed = False
        if self._activity is not None:
            self._activity.join(JOIN_SECONDS)
            if self._activity.is_alive():
                raise VoiceError("the previous voice request is still stopping")
        self._activity = None
        self._check_voice = None
        self._replaced = False
        _discard(self._hold_screen)
        self._hold_screen = None

    def _run(self, activity: Callable[[], None]) -> None:
        try:
            activity()
        except _Stopped:
            pass
        except GrootError as exc:
            self.armed = False
            if not self._cancel.is_set():
                self._fail(str(exc))
        finally:
            self._abandon()
            _discard(self._hold_screen)

    def _background(self, work: Callable[..., object], *args: object) -> None:
        def run() -> None:
            try:
                work(*args)
            except GrootError as exc:
                self._emit({"event": "error", "message": str(exc)})

        threading.Thread(target=run, daemon=True).start()

    # Work that went on in the background

    def _hear_of_finished(self) -> None:
        """Hears how work in the background ended, for as long as the runtime runs. The
        client shows it; what was asked aloud here is also said."""
        told: str | None = None
        while not self._closed.is_set():
            try:
                work = self._service.finished(told)
            except GrootError:
                # The service is away or starting: asking a question says so.
                self._closed.wait(RETRY_SECONDS)
                continue
            if work is None:
                continue
            told, reply = work["id"], work["result"]
            self._emit({"event": "finished", "text": work["question"], "reply": reply})
            spoken = None if self._muted else client.spoken_reply(reply)
            if spoken and work["client"] in ("", self._abilities.name):
                # It comes out of the blue: say what it is about, unless it does so itself.
                about = f"About “{truncate(work['question'], ABOUT_LIMIT)}”: "
                self._news.append(spoken if reply["outcome"] == "error" else about + spoken)
                self._background(self._tell_when_quiet)

    def _tell_when_quiet(self) -> None:
        """Has the news said once nothing else is. While armed, the listening loop says
        it itself (`_News`)."""
        while self._news and not self._closed.is_set():
            with self._lock:
                busy = self._activity is not None and self._activity.is_alive()
                if not (busy or self.armed or self._paused):
                    self._start(self._tell_news, armed=False)
                    return
            self._closed.wait(READ_TIMEOUT)

    def _tell_news(self) -> None:
        news = self._take_news()
        self._speaking()
        self._speak_reply(news)
        self._set("idle")

    def _take_news(self) -> Spoken:
        spoken = Spoken()
        while self._news:
            spoken.add(self._news.popleft())
        spoken.end()
        return spoken

    def _question_coming(self, *, in_session: bool) -> None:
        """The user has started speaking: the service gets the model ready
        meanwhile. It is told only that, never what was said."""

        def tell() -> None:
            # Only a head start: if the service is down, asking will say so.
            with contextlib.suppress(GrootError):
                self._service.prepare(in_session=in_session)

        self._background(tell)

    def _ask_whose(self, how: str, level: float, within: float) -> None:
        """Other devices may have heard it too: the service finds out which of them is the
        nearest, while the user goes on speaking."""
        call = self._call = _Call()
        checks = how == "called" and self._speaker is not None

        def ask() -> None:
            # Without the service nobody else can know better.
            with contextlib.suppress(GrootError):
                told = self._service.heard(how, level=level, within=within, checks=checks)
                call.answer, call.others = told["answer"], told["others"]
                call.verdict_due = checks and call.others
            call.known.set()

        self._background(ask)

    def _is_ours(self) -> bool:
        self._call.known.wait(WHOSE_SECONDS)
        return self._call.answer

    def _still_ours(self, within: float) -> bool:
        """The same for what is said without the name, in the conversation: the user may
        have called another device meanwhile."""
        if self._is_ours() and self._call.others:
            self._ask_whose("spoken", self._loudest, within)
        return self._is_ours()

    def _stands_in(self, said: str) -> bool:
        """Whether a question that a nearer device was to answer is this one's after all:
        that one doesn't know the user's voice, and this one does."""
        question = after_wake(said, self._wake_phrases)
        if not (self._speaker and question) or classify(question) in NO_QUESTION:
            return False
        check, self._check_voice = self._check_voice, None
        self._call.verdict_due = False
        return self._tell_verdict(self._recognize(check))

    def _tell_verdict(self, known: bool) -> bool:
        """Says whether the voice is the user's, and nothing else of it. Whether this device
        answers."""
        how = "recognized" if known else "refused"
        try:
            told = self._service.heard(how, level=self._loudest, within=0)
        except GrootError:
            return False
        return known and told["answer"] is True

    # Hold to talk

    def _hold(self) -> None:
        self._question_coming(in_session=self.armed)
        self._engines.chimes.play(Cue.LISTEN)
        self._set("listening")
        with self._microphone() as source:
            stream = self._engines.transcriber.open()
            try:
                while not self._hold_end.is_set():
                    frame = source.read(READ_TIMEOUT)
                    if frame is not None:
                        stream.feed(frame)
                        self._emit({"event": "level", "level": loudness(frame)})
            except BaseException:
                stream.cancel()
                raise
        if self._cancel.is_set() or self._hold_cancelled:
            stream.cancel()
            self._set("idle")
            return
        self._thinking()
        question = self._transcribed(stream, pause=0.0)
        self._check()
        self._reply_to(question, screen=self._hold_screen)

    def _talk(self) -> None:
        self._engines.chimes.play(Cue.LISTEN)
        self._set("listening")
        with self._microphone() as source:
            question = self._hear(source, [], in_session=self.armed)
        if question is None:
            self._engines.chimes.play(Cue.ASLEEP)
            self._set("idle")
            return
        self._thinking()
        self._reply_to(question, screen=None)

    def _reply_to(self, question: str, *, screen: str | None) -> None:
        """Answers one question asked on its own, outside a conversation."""
        if not question:
            unheard = "I didn't catch that."
            if self._muted:
                self._emit({"event": "notice", "message": unheard})
            self._speak(unheard)
        else:
            spoken = self._answer(question, screen=screen, in_session=self.armed)
            if spoken is not None:
                self._speaking()
                self._speak_reply(spoken)
        self._abandon()
        self._set("idle")

    def _armed(self) -> None:
        self._reset()
        self._listen_armed(announce=True)

    def _listen_armed(self, *, announce: bool = False) -> None:
        failures = 0
        while True:
            self._check()
            if not self._valid():
                self._block()
                return
            self._check_voice = None
            self._switch_to = None
            self._ended = False
            self._aside = 0
            self._set("armed")
            started = time.monotonic()
            try:
                # Keep the same microphone open across wake-up so a question
                # started in the same breath loses no frames.
                with self._microphone() as source:
                    if announce:
                        self._engines.chimes.play(Cue.ARMED)
                        announce = False
                    said = self._wait_for_wake(source)
                    knows = False
                    if said is not None and not self._is_ours():
                        knows = self._stands_in(said)
                        if not knows:
                            # The device that is nearer to the user answers.
                            continue
                    question = after_wake(said, self._wake_phrases) if said is not None else None
                    if question == "":
                        # Only the name was heard, and the request may already be
                        # under way: go on listening on the same microphone.
                        question = self._hear(source, [])
            except VoiceError:
                self._check()
                # Reopen both ends after a device change or a speech helper
                # exit. Never retry a question or reset the conversation.
                if self.state != "armed":
                    raise
                if time.monotonic() - started > 30:
                    failures = 0
                if failures >= len(WAKE_RETRY_DELAYS):
                    raise
                self._cancel.wait(WAKE_RETRY_DELAYS[failures])
                failures += 1
                continue
            except _News:
                # Said as part of being awake, so the user can answer it.
                question, knows = "", False
            failures = 0
            if question is not None:
                self._awake(question, recognized=knows)
            self._engines.chimes.play(Cue.ASLEEP)

    def _block(self) -> None:
        self.armed = False
        self._emit({"event": "voice_id", **self._identity()})
        self._emit({"event": "error", "message": self._voice_error})
        self._set("idle")

    def _wait_for_wake(self, source: FrameSource) -> str | None:
        recent: deque[bytes] = deque(
            maxlen=round(self._engines.wake.preroll_seconds / FRAME_SECONDS)
        )
        wake = self._engines.wake.open()
        if self._speaker:
            self._check_voice = self._speaker.begin(source)
        missed = 0
        try:
            while True:
                if self._news:
                    raise _News
                frame = self._read(source)
                if frame is None:
                    # Even a silent room supplies PCM. A dead callback can
                    # leave the device open without supplying another frame.
                    missed += 1
                    if missed * READ_TIMEOUT >= FRAME_TIMEOUT:
                        raise VoiceError("the microphone stopped delivering audio")
                    continue
                missed = 0
                recent.append(frame)
                if self._speaker and self._check_voice:
                    self._new_input(source)
                    self._check_voice.feed(frame, loudness(frame), waiting=True)
                generation = wake.generation
                if wake.feed(frame):
                    within = NAME_SECONDS if wake.utterance is None else NAME_AND_PAUSE_SECONDS
                    self._ask_whose("called", max(map(loudness, recent)), within)
                    self._engines.chimes.play(Cue.LISTEN)
                    self._set("listening")
                    if self._engines.wake.transcriber is not self._engines.transcriber:
                        return self._replay_wake(source, list(recent), wake)
                    if wake.utterance is not None:
                        return wake.utterance
                    return self._hear(source, list(recent), wake.take_stream(), waking=True)
                if self._speaker and generation != wake.generation:
                    self._check_voice = self._speaker.begin(source)
                    recent.clear()
        finally:
            wake.close()

    def _replay_wake(
        self, source: FrameSource, recent: list[bytes], wake: WakeStream
    ) -> str | None:
        """Prefer the question recognizer. If it drops the name, use the wake
        recognizer's own words so after_wake can still verify the boundary."""
        if wake.utterance is not None:
            stream = self._engines.transcriber.open()
            try:
                for frame in recent:
                    stream.feed(frame)
                # The wake recognizer ended the utterance after the usual pause.
                said = self._transcribed(stream, pause=self._settings.voice_pause_seconds)
            except BaseException:
                stream.cancel()
                raise
            return said if after_wake(said, self._wake_phrases) else wake.utterance

        fallback = wake.take_stream()
        try:
            heard = self._hear(source, recent, fallback=fallback, waking=True)
            if (
                fallback is not None
                and heard is not None
                and not after_wake(heard, self._wake_phrases)
            ):
                verified = fallback.finish()
                fallback = None
                return verified
            return heard
        finally:
            if fallback is not None:
                fallback.cancel()

    def _awake(self, said: str | None, *, recognized: bool = False) -> None:
        """`recognized`: the voice of what was said first is known to be the user's."""
        asked: Spoken | None = None
        # The first thing asked follows Groot's name; later ones may not.
        named = True
        over: list[bytes] = []
        while said is not None:
            self._check()
            if is_only(said, self._sleep_phrases) or (
                self._speaker and classify(said) is Intent.END
            ):
                return
            if only_wake(said, self._wake_phrases):
                # Called by name, with the request still to come.
                self._engines.chimes.play(Cue.LISTEN)
                said, named = "", True
            if (
                said
                and classify(said) is Intent.FILLER
                and not (asked is not None and asked.text.endswith("?"))
            ):
                # "Okay", "thanks", "um": nothing to answer, keep listening.
                said = ""
            check, self._check_voice = self._check_voice, None
            if said and self._settings.voice_id and not self._valid():
                self._block()
                raise _Stopped
            if said and self._speaker and not recognized:
                start = time.monotonic()
                if classify(said) in (Intent.STOP, Intent.PAUSE):
                    said = classify(said).value
                elif not self._recognized(check):
                    if not self._valid():
                        self._block()
                        raise _Stopped
                    self._reject(not over and (named or contains(said, self._wake_phrases)))
                    if self._aside >= ASIDE_SECONDS:
                        return
                    said, named = "", False
                self._timings["speaker"] = round((time.monotonic() - start) * 1000)
            recognized = False
            spoken = None
            if said:
                self._thinking(quietly=True)
                self._ended = False
                self._switch_to = None
                overhearing = not (named or contains(said, self._wake_phrases))
                spoken = self._answer(
                    said, screen=None, in_session=True, listen=True, overhearing=overhearing
                )
                asked = spoken
                named = False
                if not (overhearing and self._overheard):
                    self._aside = 0.0
                elif self._aside >= ASIDE_SECONDS and self._switch_to is None:
                    return
            self._check()
            if self._switch_to is not None:
                # Said while the last task ran: that task is stopped, do this now.
                recognized = True
                said, self._switch_to = self._switch_to, None
                continue
            if self._ended:
                if spoken is not None:
                    self._speak_reply(spoken)
                self._abandon()
                return
            with self._microphone() as source:
                over = self._speak_over(source, spoken) if spoken is not None else []
                # Esc or talking over the answer can end playback before the
                # service finishes. Stop that turn before hearing another.
                self._abandon()
                while True:
                    if over:
                        self._engines.chimes.play(Cue.LISTEN)
                    self._set("listening")
                    try:
                        started = time.monotonic()
                        said = self._hear(source, over, awake=True)
                        if said and not self._still_ours(time.monotonic() - started):
                            return
                        break
                    except _News:
                        # It came out of the blue: what is said next may be to anyone.
                        asked = spoken = self._take_news()
                        named = False
                        over = self._speak_over(source, spoken)
            if said and over and spoken is not None:
                said = after_interrupt(said, spoken.text, self._stop_phrases, self._sleep_phrases)

    # Listening

    @contextlib.contextmanager
    def _microphone(self) -> Iterator[FrameSource]:
        with self._speech:
            self._check()
            source = self._engines.microphone.open()
            try:
                yield source
            finally:
                source.close()

    def _read(self, source: FrameSource) -> bytes | None:
        self._check()
        if self._speaker and not self._deliberate and time.monotonic() >= self._validate_at:
            self._validate_at = time.monotonic() + 1
            if not self._valid():
                self._block()
                raise _Stopped
        return source.read(READ_TIMEOUT)

    def _check(self) -> None:
        if self._cancel.is_set():
            raise _Stopped

    def _hear(
        self,
        source: FrameSource,
        preroll: list[bytes],
        live: TranscriptStream | None = None,
        *,
        fallback: TranscriptStream | None = None,
        waking: bool = False,
        in_session: bool = True,
        awake: bool = False,
    ) -> str | None:
        """One thing said, ended by a pause; None after the configured time without words.
        `awake`: Groot listens without its name being said."""
        if self._speaker and not self._deliberate and not waking:
            self._check_voice = self._speaker.begin(source)
        check = self._check_voice if not self._deliberate else None
        stream = live or self._engines.transcriber.open()
        endpointer = Endpointer(self._settings.voice_pause_seconds)
        at = 0.0
        coming = False
        self._loudest = 0.0
        try:
            for frame in preroll:
                at += FRAME_SECONDS
                level = loudness(frame)
                self._loudest = max(self._loudest, level)
                endpointer.sounded(at, level)
                if check and not waking:
                    check.feed(frame, level, replay=True)
                if live is None and stream.feed(frame):
                    endpointer.heard(at)
            if live is not None or fallback is not None:
                # The wake stream has already consumed the preroll. Keep its
                # transcript and time the pause from the detected wake word.
                endpointer.heard(at)
            while True:
                if self._news and in_session and not self._deliberate and not endpointer.started:
                    raise _News
                if endpointer.started and not coming:
                    coming = True
                    self._question_coming(in_session=in_session)
                    if awake:
                        self._ask_whose("speaking", self._loudest, at)
                fresh = self._read(source)
                if fresh is None:
                    continue
                if fallback is not None:
                    fallback.feed(fresh)
                at += FRAME_SECONDS
                level = loudness(fresh)
                if check:
                    self._new_input(source)
                    check.feed(fresh, level)
                self._emit({"event": "level", "level": level})
                self._loudest = max(self._loudest, level)
                endpointer.sounded(at, level)
                if stream.feed(fresh):
                    endpointer.heard(at)
                endpointer.adjust(pause_scale(stream.so_far()))
                if endpointer.finished(at):
                    self._aside += at
                    return self._transcribed(stream, pause=endpointer.pause_used)
                if not endpointer.started and at >= self._settings.voice_awake_seconds:
                    stream.cancel()
                    return None
        except BaseException:
            stream.cancel()
            raise

    def _transcribed(self, stream: TranscriptStream, *, pause: float) -> str:
        """The final text, timing the pause that ended it and the transcriber."""
        started = time.monotonic()
        text = stream.finish()
        self._timings = {
            "pause": round(pause * 1000),
            "transcribe": round((time.monotonic() - started) * 1000),
        }
        return text

    def _hear_one(self, stop: threading.Event, identifier: object) -> None:
        """The helper may ask a spoken question while the main mic is closed.
        The steer listener keeps away until the helper's `hear_stop`: the
        helper listens again after each try, and a "yes" said in between
        must not be clipped."""
        self._hear_one_locked(stop, identifier)

    def _hear_one_locked(self, stop: threading.Event, identifier: object) -> None:
        with self._speech:
            if stop.is_set():
                return
            with contextlib.closing(self._engines.microphone.open()) as source:
                stream = self._engines.transcriber.open()
                endpointer = Endpointer(self._settings.voice_pause_seconds)
                check = self._speaker.begin(source) if self._speaker else None
                at = 0.0
                try:
                    while not stop.is_set():
                        frame = source.read(READ_TIMEOUT)
                        if frame is None:
                            continue
                        at += FRAME_SECONDS
                        endpointer.sounded(at, loudness(frame))
                        if check:
                            check.feed(frame, loudness(frame))
                        if stream.feed(frame):
                            endpointer.heard(at)
                        if endpointer.finished(at):
                            text = stream.finish()
                            identity = {}
                            if self._settings.voice_id or check:
                                identity = {"voice_id": True, "recognized": self._recognize(check)}
                            if not stop.is_set():
                                self._emit(
                                    {
                                        "event": "heard_one",
                                        **identity,
                                        "text": text,
                                        "id": identifier,
                                        # More than a yes or no counts only when it is
                                        # said to the card, not to someone in the room.
                                        "addressed": contains(text, self._wake_phrases)
                                        or answers(text, self._card),
                                    }
                                )
                            return
                finally:
                    if stop.is_set():
                        stream.cancel()

    def _thinking(self, *, quietly: bool = False) -> None:
        """Groot is on it. In a conversation, quietly: no chime and no thinking
        animation, since the microphone stays open and Groot acts as you speak
        ("working"); a held question gets both."""
        self._stop_answer.clear()
        self._check()
        if quietly:
            self._set("working")
            return
        self._engines.chimes.play(Cue.HEARD)
        self._set("thinking")

    @property
    def _asks_only(self) -> bool:
        """An open microphone never gives a yes with Voice ID on, whoever it takes it for."""
        return self._settings.voice_id and not self._deliberate

    def _answer(
        self,
        question: str,
        *,
        screen: str | None,
        in_session: bool,
        listen: bool = False,
        overhearing: bool = False,
    ) -> Spoken | None:
        """Asks Groot; returns what to say aloud as soon as its first sentence
        has come (the rest follows while it is said), or None when nothing is."""
        self._check()
        self._overheard = False
        self._turn += 1
        self._accepted.clear()
        self._can_fill = self._abilities.can_fill
        self._emit(
            {
                "event": "heard",
                "held": self._deliberate,
                "text": question,
                "turn": self._turn,
                "overhearing": overhearing,
            }
        )
        timings, self._timings = self._timings, {}
        waited = time.monotonic()
        if self._abilities.can_control or self._abilities.can_fill:
            for _ in range(round(JOIN_SECONDS / READ_TIMEOUT)):
                if self._accepted.wait(READ_TIMEOUT) or self._stop_answer.is_set():
                    break
            else:
                raise VoiceError("the Mac helper did not acknowledge the question")
            timings["helper"] = round((time.monotonic() - waited) * 1000)
        self._check()
        if self._stop_answer.is_set():
            self._set("stopped")
            return None
        event: dict[str, object] = {
            "text": question,
            "client": self._abilities.name,
            "can_fill": self._abilities.can_fill and self._can_fill,
            "can_control": self._abilities.can_control,
            "in_session": in_session,
            "overhearing": overhearing,
            "asks_only": self._asks_only,
            "timings": timings,
        }
        if self._needs_reset:
            event["new_conversation"] = True
        if screen:
            event["screen"] = client.take_screen(Path(screen))
        spoken = Spoken(whole=self._muted)
        self._inflight = spoken
        event["voice_turn"] = spoken.turn
        listener = (
            self._steer_listener(question, spoken.turn)
            if listen and self._abilities.can_control
            else None
        )
        failure: list[GrootError] = []

        def ask() -> None:
            try:
                reply = self._service.ask(event, spoken.add)
            except GrootError as exc:
                failure.append(exc)
                if spoken.text and not spoken.cancelled.is_set():
                    # Part of the reply is being said: say what went wrong too.
                    self._emit({"event": "error", "message": f"Groot could not answer. {exc}"})
            else:
                spoken.ended = True
                if self._inflight is spoken and not self._stop_answer.is_set():
                    self._needs_reset = False
                    self._overheard = reply.get("outcome") == "overheard"
                    self._emit({"event": "reply", "reply": reply})
                    # Decided with the whole reply in hand, so a quiet one
                    # never starts speaking.
                    spoken.add(client.spoken_reply(reply) or "")
            finally:
                spoken.end()

        if not self._until_ready(ask, spoken.ready, listener):
            self._abandon()
            self._set("stopped")
            return None
        if failure and not spoken.text:
            self._fail(f"Groot could not answer. {failure[0]}")
            return None
        return spoken if spoken.text else None

    def _abandon(self) -> None:
        """Tells the service to stop the run this device stopped waiting for
        (Esc, disarm), or only to make way for the user's next question. Nothing
        happens if it had already finished."""
        spoken, self._inflight = self._inflight, None
        if spoken is None or spoken.ended:
            return
        spoken.cancelled.set()
        event: dict[str, object] = {
            "text": "stop",
            "voice_turn": spoken.turn,
            "client": self._abilities.name,
            "steer": True,
            "make_way": self._replaced,
            "can_control": self._abilities.can_control,
            "in_session": True,
        }

        def send() -> None:
            self._service.ask(event)

        self._background(send)

    def _steer_listener(self, asked: str, turn: str) -> SteerListener:
        def event(text: str) -> dict[str, object]:
            return {
                "text": text,
                "voice_turn": turn,
                "client": self._abilities.name,
                "steer": True,
                "can_control": self._abilities.can_control,
                "in_session": True,
            }

        def steer(text: str, intent: Intent, named: bool) -> None:
            if intent is Intent.END:
                self._ended = True
            said = event(text) | {"overhearing": not named, "asks_only": self._settings.voice_id}

            def send() -> None:
                self._service.ask(said)

            self._background(send)

        def switch(text: str, make_way: bool) -> None:
            # Sent before the next task starts (this thread starts it), so the
            # stop can only land on the task it is meant for. A steer returns
            # at once.
            self._switch_to = text
            try:
                self._service.ask(event("stop") | {"make_way": make_way})
            except GrootError as exc:
                self._emit({"event": "error", "message": str(exc)})

        self._yield_mic.clear()
        return SteerListener(
            microphone=self._engines.microphone,
            transcriber=self._engines.transcriber,
            speech=self._speech,
            yield_mic=self._yield_mic,
            pause=self._settings.voice_pause_seconds,
            wake=self._wake_phrases,
            steer=steer,
            emit=self._emit,
            switch=switch if self.armed else None,
            asked=asked,
            speaker=self._speaker,
            reject=self._reject,
        )

    def _until_ready(
        self,
        work: Callable[[], None],
        ready: threading.Event,
        listener: SteerListener | None = None,
    ) -> bool:
        """Runs `work` on its own thread until `ready`: False when the answer
        is stopped first. With a `listener`, the microphone stays open
        meanwhile for what the user says to the task; it closes once the reply
        begins, so Groot's own voice is never taken as said to it."""
        threading.Thread(target=work, daemon=True).start()
        try:
            while not ready.is_set():
                if listener is not None:
                    listener.step()
                else:
                    ready.wait(READ_TIMEOUT)
                if self._stop_answer.is_set():
                    self._check()
                    return False
        finally:
            if listener is not None:
                listener.close()
        self._check()
        return not self._stop_answer.is_set()

    # Speaking and feedback

    def _say_aloud(self, text: str) -> None:
        """The one way anything is said, so the voice being off holds for all of it."""
        self._sounding.set()
        try:
            if not self._muted:
                self._engines.synthesizer.speak(text)
        finally:
            self._sounding.clear()

    def _hush(self) -> None:
        """Ends what is being said when the voice is turned off. A stop can land
        before the synthesizer starts, so it is repeated until it ends."""
        while self._muted and self._sounding.is_set():
            self._engines.synthesizer.stop()
            self._closed.wait(READ_TIMEOUT)

    def _speaking(self) -> None:
        if not self._muted:
            self._set("speaking")

    def _speak(self, text: str) -> None:
        with self._speech:
            if not self._stop_answer.is_set():
                self._say_aloud(text)

    def _speak_reply(self, spoken: Spoken) -> None:
        # Also with the voice off, to its end: leaving early would stop the run.
        with self._speech:
            for piece in spoken.pieces(self._stop_answer.is_set):
                self._say_aloud(piece)

    def _speak_over(self, source: FrameSource, spoken: Spoken) -> list[bytes]:
        """Says the text with the microphone open. When someone stops it, it
        stops and returns the audio heard while it spoke, for `_hear` to start
        the question from; otherwise nothing."""
        if self._stop_answer.is_set():
            return []
        self._speaking()
        recent: deque[bytes] = deque(maxlen=round(TALK_OVER_SECONDS / FRAME_SECONDS))
        done = threading.Event()
        halt = threading.Event()
        failure: list[GrootError] = []

        def speak() -> None:
            try:
                for piece in spoken.pieces(lambda: halt.is_set() or self._stop_answer.is_set()):
                    self._say_aloud(piece)
            except GrootError as exc:
                failure.append(exc)
            finally:
                done.set()

        over = listen_over(
            lambda: spoken.text, self._engines.transcriber, self._engines.wake, self._stop_phrases
        )
        threading.Thread(target=speak, daemon=True).start()
        try:
            while not done.is_set() and not self._stop_answer.is_set():
                frame = self._read(source)
                if frame is None:
                    continue
                recent.append(frame)
                if over.feed(frame):
                    return list(recent)
        finally:
            halt.set()
            # A stop can land before the synthesizer starts, so repeat it until it ends.
            while not done.is_set():
                self._engines.synthesizer.stop()
                done.wait(READ_TIMEOUT)
            over.close()
        if failure:
            raise failure[0]
        return []

    def _say(self, text: str, identifier: object) -> None:
        # The microphone stays yielded: the helper's `hear_one` follows at once.
        with self._speech:
            self._say_aloud(text)
        self._emit({"event": "said", "id": identifier})

    def _reset(self) -> None:
        try:
            self._service.reset()
            self._needs_reset = False
        except GrootError:
            # The service may still be starting. The first question asks for a new
            # conversation instead, and says so if the service is down.
            self._needs_reset = True

    def _set(self, state: str) -> None:
        self.state = state
        self._emit({"event": "state", "state": state, "armed": self.armed})

    def _fail(self, message: str) -> None:
        self._engines.chimes.play(Cue.ERROR)
        self._set("error")
        self._emit({"event": "error", "message": message})
        with contextlib.suppress(GrootError), self._speech:
            self._say_aloud(message)
        self._set("armed" if self.armed else "idle")


def _discard(screen: str | None) -> None:
    if screen:
        Path(screen).unlink(missing_ok=True)
