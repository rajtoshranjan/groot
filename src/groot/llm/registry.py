"""Provider registry. A new model vendor is a new adapter plus one line here."""

from groot.config import Settings
from groot.errors import ConfigError
from groot.llm.anthropic import AnthropicProvider
from groot.llm.base import BaseLLMProvider
from groot.llm.openai import OpenAIProvider
from groot.llm.openai_compatible import OpenAICompatibleProvider

PROVIDERS: dict[str, type[BaseLLMProvider]] = {
    AnthropicProvider.name: AnthropicProvider,
    OpenAIProvider.name: OpenAIProvider,
    OpenAICompatibleProvider.name: OpenAICompatibleProvider,
}


def build_provider(settings: Settings, name: str | None = None) -> BaseLLMProvider:
    chosen = name or settings.llm_provider
    try:
        provider_class = PROVIDERS[chosen]
    except KeyError:
        known = ", ".join(sorted(PROVIDERS))
        raise ConfigError(f"unknown llm provider {chosen!r}; known: {known}") from None
    return provider_class(settings)
