"""Every setting, described for a person: `groot settings` and the Mac helper's
Settings window are both drawn from this, so a new setting in `config.py`
shows up in both without any other change.

Changing a setting validates the whole configuration with the new value first,
then rewrites that one line of `.env`.
"""

import asyncio
import os
import sys
from collections.abc import Awaitable, Callable
from dataclasses import asdict
from functools import partial
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal, cast, get_args, get_origin
from zoneinfo import available_timezones

from annotated_types import Ge, Le
from pydantic import SecretStr
from pydantic.fields import FieldInfo

from groot import envfile
from groot.config import NOTIFY_CHANNELS, Settings, is_everywhere
from groot.core.quiet import preview
from groot.domain.signins import BORROWED
from groot.errors import ConfigError, GrootError
from groot.machine import on_android
from groot.shared_settings import change_shared, checked, env_name

if TYPE_CHECKING:
    from groot.llm.base import StructuredModel

Kind = Literal["bool", "int", "float", "text", "path", "choice", "multiselect", "list", "secret"]


def _engine_choices() -> dict[str, Callable[[], list[str]]]:
    """Settings whose choices are a registry's names."""
    from groot.llm.registry import AGENTS, PROVIDERS, SAME
    from groot.voice.models import MLX_ENGINES, MLX_RECOGNIZERS, mlx_supported
    from groot.voice.registry import MICROPHONES, SYNTHESIZERS, TRANSCRIBERS, WAKE_DETECTORS

    return {
        "llm_provider": lambda: sorted(PROVIDERS),
        "tool_writer": lambda: [SAME, *sorted(AGENTS), *sorted(PROVIDERS)],
        "voice_stt": lambda: sorted(
            TRANSCRIBERS if mlx_supported() else TRANSCRIBERS.keys() - MLX_RECOGNIZERS.keys()
        ),
        "voice_tts": lambda: sorted(
            SYNTHESIZERS if mlx_supported() else SYNTHESIZERS.keys() - MLX_ENGINES
        ),
        "voice_wake": lambda: sorted(WAKE_DETECTORS),
        "voice_mic": lambda: sorted(MICROPHONES),
    }


# What each provider is called where the user chooses one.
PROVIDER_LABELS = {
    "anthropic": "Anthropic API",
    "chatgpt": "ChatGPT plan",
    "openai": "OpenAI API",
    "openai_compatible": "Compatible server",
}
# Choices that work on one kind of machine only: never offered on the other.
MAC_ONLY = {
    "voice_stt": {"apple", "apple_dictation"},
    "voice_tts": {"say"},
    "voice_wake": {"apple"},
    "voice_mic": {"apple"},
    "voice_chimes": {"system"},
    "notify_channel": {"macos"},
}
LINUX_ONLY = {"notify_channel": {"linux"}}
ANDROID_ONLY = {"notify_channel": {"android"}}
# Settings for what only a computer does: act on its screen, run agents, code in the sandbox
# and models of its own. They are the same on all devices, so any computer changes them.
COMPUTER_ONLY = {
    "agent_root",
    "code_mode",
    "control_max_steps",
    "instant_commands",
    "local_text_model",
    "local_text_port",
    "make_tools",
    "reminders_aloud",
    "session_effort",
    "tool_writer",
    "tool_writer_effort",
    "tool_writer_model",
}
# Where the app keeps its own copies, which nobody can change there.
IN_THE_APP = {"fixtures_dir", "servers_file"}


def _choices(name: str) -> list[str]:
    """What a setting can be on this machine; empty when it isn't a choice."""
    engines = _engine_choices()
    if name in engines:
        every = engines[name]()
    elif name == "notify_channel":
        every = list(NOTIFY_CHANNELS)
    else:
        annotation = Settings.model_fields[name].annotation
        every = [str(c) for c in get_args(annotation)] if get_origin(annotation) is Literal else []
    if sys.platform == "darwin":
        elsewhere = (LINUX_ONLY, ANDROID_ONLY)
    elif on_android():
        elsewhere = (MAC_ONLY, LINUX_ONLY)
    else:
        elsewhere = (MAC_ONLY, ANDROID_ONLY)
    return [
        choice for choice in every if all(choice not in only.get(name, ()) for only in elsewhere)
    ]


def _is_for_this_machine(entry: dict[str, Any]) -> bool:
    """The app on a phone has Android's own voice, and says itself where things are and what
    a phone can't be: no page is to offer what has no effect there."""
    if not on_android():
        return True
    if entry["name"] in COMPUTER_ONLY | IN_THE_APP:
        return False
    return not (
        entry["scope"] == "client" or entry["group"] == "Voice" or entry["from_environment"]
    )


BACKUPS_LISTED = 15
# How long Settings waits on one provider or device list before going without it.
SUGGESTION_TIMEOUT = 8.0


def _writer(settings: Settings) -> "type[StructuredModel] | None":
    """Who writes Groot's tools; None when `.env` names nobody Groot knows, which this
    page is there to put right."""
    from groot.llm.registry import writer_class

    try:
        return writer_class(settings)
    except ConfigError:
        return None


def _suggestions(settings: Settings) -> dict[str, list[str]]:
    """Values worth offering for a free-text setting, known without asking anything.

    Unlike choices these are hints: any other value is still accepted.
    """
    from groot.llm.registry import PROVIDERS
    from groot.voice.models import (
        INDIC_PARLER_VOICES,
        KOKORO_SUGGESTED,
        MAYA_VOICES,
        PIPER_SUGGESTED,
        SVARA_VOICES,
        VEENA_VOICES,
        VOSK_MODELS,
        WHISPER_MODELS,
    )

    found = {
        provider.model_setting: list(provider.known_models)
        for provider in PROVIDERS.values()
        if provider.known_models
    }
    if (writer := _writer(settings)) is not None:
        names = dict.fromkeys((writer.strongest, *writer.known_models))
        found["tool_writer_model"] = [name for name in names if name]
    found["backup_models"] = _backups(settings, found)
    calendars = [c.strip() for c in settings.google_calendar_id.split(",") if c.strip()]
    found |= {
        "timezone": sorted(zone for zone in available_timezones() if "/" in zone),
        "voice_whisper_model": list(WHISPER_MODELS),
        "voice_vosk_model": sorted(set(VOSK_MODELS.values())),
        "holds_calendar_id": list(dict.fromkeys(["primary", *calendars])),
    }
    tts_voices: dict[str, tuple[str, ...]] = {
        "kokoro": KOKORO_SUGGESTED,
        "maya": MAYA_VOICES,
        "svara": SVARA_VOICES,
        "veena": VEENA_VOICES,
        "indic_parler": INDIC_PARLER_VOICES,
        "piper": PIPER_SUGGESTED,
    }
    if settings.voice_tts in tts_voices:
        found["voice_tts_voice"] = list(tts_voices[settings.voice_tts])
    return found


def _backups(settings: Settings, models: dict[str, list[str]]) -> list[str]:
    """What can stand in for the model that answers: each provider with the model set for it,
    then the others it is known to have. `models` has those by the setting that names them."""
    from groot.llm.registry import PROVIDERS

    found = []
    for name, provider in PROVIDERS.items():
        own = str(getattr(settings, provider.model_setting))
        if name != settings.llm_provider:
            # Also without a model: its settings show once it is on the list.
            found.append(name)
        others = [model for model in models.get(provider.model_setting, []) if model != own]
        # Some services list a hundred: any of them can still be typed.
        if len(others) <= BACKUPS_LISTED:
            found += [f"{name}/{model}" for model in others]
    return found


def _backup_labels(settings: Settings, entries: list[str]) -> dict[str, str]:
    """Each as "ChatGPT plan · gpt-6.2-sol"."""
    from groot.llm.registry import named_models

    labels = {}
    for entry in entries:
        try:
            [(name, model)] = named_models(settings, entry)
        except (ConfigError, ValueError):
            continue
        labels[entry] = f"{PROVIDER_LABELS[name]} · {model or 'no model chosen'}"
    return labels


def _choice_labels() -> dict[str, dict[str, str]]:
    from groot.voice.models import MLX_STT_LABELS, TTS_LABELS

    return {
        "tool_writer": {
            "same": "The account that answers",
            "claude_code": "Claude Code",
            "codex": "Codex",
            **PROVIDER_LABELS,
        },
        "notify_channel": {
            "macos": "macOS",
            "linux": "Linux",
            "android": "Android",
        },
        "device_relay": {
            "public": "Through iroh's public relays",
            "own": "Through a relay of your own",
            "none": "Only on the same network",
        },
        "voice_tts": dict(TTS_LABELS),
        "voice_stt": {
            "apple": "Apple Speech (Mac)",
            "apple_dictation": "Apple Dictation (Mac)",
            **MLX_STT_LABELS,
            "whisper": "Whisper (CPU)",
            "vosk": "Vosk (Lightweight)",
        },
        "voice_wake": {
            "apple": "Apple Speech (Mac)",
            "phrase": "Phrase (Transcriber)",
            "vosk": "Vosk (Always-on light)",
        },
        "voice_mic": {
            "apple": "Apple (Echo-cancelling)",
            "portaudio": "PortAudio",
        },
        "voice_kokoro_model": {
            "fp32": "fp32 (Best quality, 326 MB)",
            "fp16": "fp16 (Balanced, 164 MB)",
            "int8": "int8 (Smallest/fastest, 114 MB)",
        },
    }


def _notes(settings: Settings) -> dict[str, str]:
    return _writer_note(settings) | _voice_note(settings)


def _writer_note(settings: Settings) -> dict[str, str]:
    """Which model writes Groot's tools now, or that the agent for it isn't here."""
    from groot.llm.agent_cli import find
    from groot.llm.registry import AGENTS, writer_model

    if _writer(settings) is None:
        return {}
    agent = AGENTS.get(settings.tool_writer)
    if agent is not None and find(agent.agent) is None:
        return {"tool_writer": f"{agent.label} isn't installed on this machine."}
    model = writer_model(settings)
    return {"tool_writer": f"Written with {model}." if model else "Choose a model for it below."}


def _voice_note(settings: Settings) -> dict[str, str]:
    from groot.voice.models import KOKORO_SIZES, TTS_APPROX_SIZE, tts_model_ready

    engine = settings.voice_tts
    if engine in ("say", "espeak"):
        return {}
    size = (
        KOKORO_SIZES[settings.voice_kokoro_model]
        if engine == "kokoro"
        else TTS_APPROX_SIZE.get(engine, "")
    )
    if tts_model_ready(settings, engine):
        return {"voice_tts": "Downloaded and ready."}
    if size:
        return {"voice_tts": f"Downloads when voice restarts ({size})."}
    return {}


async def live_suggestions(settings: Settings) -> dict[str, list[str]]:
    """Values that take asking to know: the models each provider lists, this
    Mac's voices, microphones and speakers. Whatever can't be had in time is left out."""
    from groot.llm.base import BaseLLMProvider
    from groot.llm.registry import PROVIDERS
    from groot.voice.audio import device_names
    from groot.voice.tts.say import voices

    asks: dict[str, Callable[[], Awaitable[list[str]]]] = {
        provider.model_setting: partial(provider.list_models, settings)
        for provider in PROVIDERS.values()
    }
    asks["voice_input_device"] = partial(asyncio.to_thread, device_names, "in")
    asks["voice_output_device"] = partial(asyncio.to_thread, device_names, "out")
    if settings.voice_tts == "say":
        asks["voice_tts_voice"] = partial(asyncio.to_thread, voices)

    async def ask(fetch: Callable[[], Awaitable[list[str]]]) -> list[str]:
        try:
            return await asyncio.wait_for(fetch(), SUGGESTION_TIMEOUT)
        except (GrootError, TimeoutError, OSError):
            return []

    names = list(asks)
    results = await asyncio.gather(*(ask(asks[name]) for name in names))
    found = {name: values for name, values in zip(names, results, strict=True) if values}
    writer = _writer(settings)
    if writer and issubclass(writer, BaseLLMProvider) and writer.model_setting in found:
        found["tool_writer_model"] = found[writer.model_setting]
    found["backup_models"] = _backups(settings, _suggestions(settings) | found)
    return found


def env_file() -> Path:
    return Path(cast(str, Settings.model_config.get("env_file")))


def _kind(field: FieldInfo, choices: list[str]) -> Kind:
    annotation = field.annotation
    if isinstance(field.json_schema_extra, dict) and field.json_schema_extra.get("kind") == "list":
        return "list"
    if choices or get_origin(annotation) is Literal:
        return "choice"
    kinds: dict[object, Kind] = {
        bool: "bool",
        int: "int",
        float: "float",
        SecretStr: "secret",
        Path: "path",
    }
    return kinds.get(annotation, "text")


def _shown(value: object) -> object:
    """A value as the catalog shows it: secrets only as whether they are set."""
    if isinstance(value, SecretStr):
        return bool(value.get_secret_value())
    if isinstance(value, Path):
        return str(value)
    return value


def _range(field: FieldInfo) -> str:
    """The numbers a setting takes, in words; empty when any will do."""
    low = next((rule.ge for rule in field.metadata if isinstance(rule, Ge)), None)
    high = next((rule.le for rule in field.metadata if isinstance(rule, Le)), None)
    if low is not None and high is not None:
        return f"{low} to {high}"
    return "" if low is None else f"{low} or more"


# What a change restarts, by who reads the setting.
RESTARTS = {
    "service": "Restarts Groot's service",
    "client": "Restarts voice",
    "both": "Restarts Groot's service and voice",
}


def _restarts(name: str, scope: str) -> str:
    # Where the service runs decides whether this machine starts one.
    return RESTARTS["both" if name == "service_url" else scope]


def catalog(settings: Settings, path: Path) -> dict[str, Any]:
    from groot.core.signins import borrows_chatgpt
    from groot.llm.chatgpt_auth import is_signed_in, sign_in_path
    from groot.llm.registry import providers_used

    suggested = _suggestions(settings)
    labels_by_name = _choice_labels()
    backups = [entry.strip() for entry in settings.backup_models.split(",") if entry.strip()]
    labels_by_name["backup_models"] = _backup_labels(
        settings, [*suggested["backup_models"], *backups]
    )
    notes = _notes(settings)
    shared_path = settings.shared_settings_path
    shared = shared_path.exists()
    entries = []
    for name, field in Settings.model_fields.items():
        extra = field.json_schema_extra if isinstance(field.json_schema_extra, dict) else {}
        choices = _choices(name)
        scope = str(extra.get("scope", "service"))
        default = None if field.is_required() else field.get_default(call_default_factory=True)
        entries.append(
            {
                "name": name,
                "env": env_name(name),
                "group": extra.get("group", "Other"),
                "section": extra.get("section"),
                "when": extra.get("when"),
                "scope": scope,
                # A model provider's own setting: shown only while it is used.
                "provider": extra.get("provider"),
                "help": field.description or "",
                "note": notes.get(name, ""),
                "kind": "multiselect" if name == "notify_channel" else _kind(field, choices),
                "choices": choices,
                "labels": labels_by_name.get(name, {}),
                "suggestions": suggested.get(name, []),
                "range": _range(field),
                "examples": extra.get("examples", []),
                "restarts": _restarts(name, scope),
                "default": None if default is None else _shown(default),
                "value": _shown(getattr(settings, name)),
                "in_env_file": envfile.has(path, env_name(name))
                or (shared and is_everywhere(name) and envfile.has(shared_path, env_name(name))),
                # The same on all of the user's devices, unless this one has its own.
                "everywhere": is_everywhere(name),
                "only_here": shared and is_everywhere(name) and envfile.has(path, env_name(name)),
                # Set in the process environment, which wins over .env: not editable here.
                "from_environment": env_name(name) in os.environ,
            }
        )
    return {
        "env_file": str(path),
        "shared": shared,
        "service_here": not settings.service_url,
        # The one that answers and the backups: their own settings are shown.
        "providers": sorted(providers_used(settings)),
        "chatgpt_signed_in": is_signed_in(sign_in_path(settings)),
        # Why it may stop working here, as a sentence, when other devices renew it.
        "chatgpt_borrowed": BORROWED if borrows_chatgpt(settings) else "",
        "quiet_hours": asdict(preview(settings)),
        "settings": [entry for entry in entries if _is_for_this_machine(entry)],
    }


def banners() -> str:
    """The `notify_channel` that shows notifications on this machine."""
    return next(choice for choice in _choices("notify_channel") if choice != "none")


def _check_backups(path: Path, value: str) -> None:
    from groot.llm.registry import named_models

    named_models(checked(path), value)


def change(path: Path, name: str, value: str | None, *, here: bool = False) -> Path:
    """Sets one setting (None removes it, back to its default or to what the other devices
    have), after checking the whole configuration is still valid with it. It is written to
    `.env`, or for all of the user's devices when they share it; `here`: for this one only.
    Returns the file it was written to."""
    if name not in Settings.model_fields:
        raise ConfigError(f"no setting {name!r}; see `groot settings`")
    known = _choices(name)
    # Several notification channels can be named at once; `none` is not a box to tick.
    given = value.split(",") if value and name == "notify_channel" else [value]
    chosen = {part.strip() for part in given if part is not None} - {"none"}
    if known and not chosen.issubset(known):
        raise ConfigError(f"{name} must be one of: {', '.join(known)}")
    if name == "backup_models" and value:
        _check_backups(path, value)
    key = env_name(name)
    if key in os.environ:
        raise ConfigError(f"{key} is set in the environment, which overrides .env")
    shared = checked(path).shared_settings_path
    # One this device already has to itself stays so until it is removed here.
    everywhere = shared.exists() and is_everywhere(name) and not here and not envfile.has(path, key)

    def validate(candidate: Path) -> None:
        try:
            updated = checked(path, shared=candidate) if everywhere else checked(candidate)
        except ConfigError as exc:
            raise ConfigError(f"{name} not changed: {exc}") from None
        current = getattr(updated, name)
        if isinstance(current, SecretStr):
            current = current.get_secret_value()
        if value is not None and isinstance(current, str) and "$" in value and current != value:
            raise ConfigError(f"{name} would be changed by .env expansion or validation")

    def write(key: str, value: str | None) -> None:
        if everywhere:
            change_shared(shared, key, value, validate)
        else:
            envfile.change(path, key, value, validate)

    try:
        write(key, value)
        if name == "tool_writer":
            # A model belongs to who offers it: the next one starts with its strongest.
            write(env_name("tool_writer_model"), None)
    except OSError as exc:
        raise ConfigError(f"Could not save {name}: {exc.strerror}") from None
    return shared if everywhere else path
