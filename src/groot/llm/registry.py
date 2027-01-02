"""Provider registry. A new model vendor is a new adapter plus one line here."""

import logging

from groot.config import Settings
from groot.errors import ConfigError
from groot.llm.agent_cli import AgentCLI, ClaudeCode, Codex
from groot.llm.anthropic import AnthropicProvider
from groot.llm.backup import StructuredWithBackups, WithBackups
from groot.llm.base import BaseLLMProvider, StructuredModel
from groot.llm.chatgpt import ChatGPTProvider
from groot.llm.openai import OpenAIProvider
from groot.llm.openai_compatible import OpenAICompatibleProvider

log = logging.getLogger(__name__)

PROVIDERS: dict[str, type[BaseLLMProvider]] = {
    AnthropicProvider.name: AnthropicProvider,
    ChatGPTProvider.name: ChatGPTProvider,
    OpenAIProvider.name: OpenAIProvider,
    OpenAICompatibleProvider.name: OpenAICompatibleProvider,
}
# Coding agents on this machine, which can write Groot's tools but not answer questions.
AGENTS: dict[str, type[AgentCLI]] = {ClaudeCode.name: ClaudeCode, Codex.name: Codex}
# Written by the provider that answers.
SAME = "same"


def build_provider(settings: Settings, name: str | None = None) -> BaseLLMProvider:
    return _provider_class(name or settings.llm_provider)(settings)


def named_models(settings: Settings, models: str) -> list[tuple[str, str]]:
    """The provider and model of each in a list like "anthropic, chatgpt/gpt-6.2-sol".
    Without a model it is the one set for that provider. Raises ConfigError."""
    found = []
    for entry in filter(None, (part.strip() for part in models.split(","))):
        name, _, model = entry.partition("/")
        provider = _provider_class(name.strip())
        found.append((provider.name, model.strip() or getattr(settings, provider.model_setting)))
    return list(dict.fromkeys(found))


def providers_used(settings: Settings) -> set[str]:
    """Those that answer: the chosen one and the backups."""
    try:
        backups = named_models(settings, settings.backup_models)
    except ConfigError:
        backups = []
    return {settings.llm_provider, *(name for name, _ in backups)}


def build_answering(settings: Settings) -> BaseLLMProvider:
    """The model that answers, with the user's backups behind it. One of those that isn't set
    up is left out: it is no reason not to start."""
    main = build_provider(settings)
    if not settings.backup_models:
        return main
    models = [main]
    for entry in settings.backup_models.split(","):
        try:
            for name, model in named_models(settings, entry):
                if all((known.name, known.model) != (name, model) for known in models):
                    models.append(_backup(settings, models, name, model))
        except ConfigError as exc:
            log.warning("a backup model is left out: %s", exc)
    return WithBackups(models)


def _backup(
    settings: Settings, models: list[BaseLLMProvider], name: str, model: str
) -> BaseLLMProvider:
    provider = _provider_class(name)
    chosen = settings.model_copy(update={provider.model_setting: model})
    # One client and sign-in for each provider, however many of its models are named.
    known = next((known for known in models if known.name == name), None)
    return known.with_settings(chosen) if known else provider(chosen)


def writer_class(settings: Settings) -> type[StructuredModel]:
    """Who writes the tools Groot makes for itself (`tool_writer`)."""
    chosen = settings.tool_writer
    if chosen in AGENTS:
        return AGENTS[chosen]
    return _provider_class(settings.llm_provider if chosen == SAME else chosen)


def writer_model(settings: Settings) -> str:
    """The model they are written with: the one named, else the strongest there is."""
    writer = writer_class(settings)
    named = settings.tool_writer_model or writer.strongest
    if not named and issubclass(writer, BaseLLMProvider):
        named = str(getattr(settings, writer.model_setting))
    return named


def build_writer(settings: Settings, answering: BaseLLMProvider) -> StructuredModel:
    """The model that writes Groot's tools, with an effort of its own. `answering` is
    used again when it is the same provider: its connection and sign-in are shared."""
    writes = _writer(settings, answering.main)
    if not answering.backups:
        return writes
    models: list[StructuredModel] = [writes]
    for model in (answering.main, *answering.backups):
        if (model.name, model.model) != (writes.name, writes.model):
            effort = {"effort": settings.tool_writer_effort}
            models.append(model.with_settings(model.settings.model_copy(update=effort)))
    return StructuredWithBackups(models)


def _writer(settings: Settings, answering: BaseLLMProvider) -> StructuredModel:
    writer = writer_class(settings)
    if not issubclass(writer, BaseLLMProvider):
        return AGENTS[settings.tool_writer](settings)
    chosen = settings.model_copy(
        update={
            writer.model_setting: writer_model(settings),
            "effort": settings.tool_writer_effort,
        }
    )
    if answering.name == writer.name:
        return answering.with_settings(chosen)
    return writer(chosen)


def _provider_class(name: str) -> type[BaseLLMProvider]:
    try:
        return PROVIDERS[name]
    except KeyError:
        known = ", ".join(sorted(PROVIDERS))
        raise ConfigError(f"unknown llm provider {name!r}; known: {known}") from None
