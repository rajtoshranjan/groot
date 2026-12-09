"""OpenAI adapter, for the Phase 1 comparison. The only module that imports the OpenAI SDK.

Uses the Responses API. The conversation is kept server-side and chained with
`previous_response_id`, so each request sends only the new input items.
"""

import json
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from typing import Any

import openai
from openai.types.responses import (
    FunctionToolParam,
    Response,
    ResponseInputParam,
    ResponseTextConfigParam,
)
from openai.types.shared_params import Reasoning

from groot.config import Settings
from groot.errors import ConfigError, LLMError
from groot.llm.base import (
    BaseLLMProvider,
    ImageInput,
    LLMSession,
    ModelTurn,
    StopReason,
    StructuredResult,
    ToolCall,
    ToolOutcome,
    ToolSpec,
    Usage,
)

MAX_OUTPUT_TOKENS = 16_000


class OpenAIProvider(BaseLLMProvider):
    name = "openai"

    def __init__(self, settings: Settings, client: openai.AsyncOpenAI | None = None) -> None:
        super().__init__(settings)
        if not settings.openai_model:
            raise ConfigError("set GROOT_OPENAI_MODEL to use the openai provider")
        self._client = client

    @property
    def model(self) -> str:
        return self.settings.openai_model

    def client(self) -> openai.AsyncOpenAI:
        """Built on first use; reads OPENAI_API_KEY from the environment."""
        if self._client is None:
            try:
                self._client = openai.AsyncOpenAI()
            except openai.OpenAIError as exc:
                raise LLMError(f"OpenAI client could not start: {exc}") from exc
        return self._client

    def open_session(self, *, system: str, tools: Sequence[ToolSpec]) -> LLMSession:
        return OpenAISession(self, system=system, tools=[_to_tool_param(t) for t in tools])

    async def complete_structured(
        self, *, system: str, prompt: str, schema: dict[str, Any]
    ) -> StructuredResult:
        text_config: ResponseTextConfigParam = {
            "format": {"type": "json_schema", "name": "result", "schema": schema, "strict": True}
        }
        response = await self.create(
            instructions=system,
            input=[{"role": "user", "content": prompt}],
            tools=[],
            previous_response_id=None,
            text=text_config,
        )
        try:
            data: dict[str, Any] = json.loads(response.output_text)
        except json.JSONDecodeError as exc:
            raise LLMError("The model's structured reply was not valid JSON.") from exc
        return StructuredResult(data=data, usage=_usage(response))

    async def create(
        self,
        *,
        instructions: str,
        input: ResponseInputParam,
        tools: list[FunctionToolParam],
        previous_response_id: str | None,
        text: ResponseTextConfigParam | None = None,
    ) -> Response:
        reasoning: Reasoning = {"effort": self.settings.effort}
        with mapped_errors("OpenAI", credentials_hint="check OPENAI_API_KEY"):
            return await self.client().responses.create(
                model=self.model,
                instructions=instructions,
                input=input,
                tools=tools,
                previous_response_id=previous_response_id,
                max_output_tokens=MAX_OUTPUT_TOKENS,
                reasoning=reasoning,
                text=openai.omit if text is None else text,
            )


@contextmanager
def mapped_errors(service: str, *, credentials_hint: str) -> Iterator[None]:
    """Turn OpenAI SDK errors into LLMError. Shared with the OpenAI-compatible adapter."""
    try:
        yield
    except openai.AuthenticationError as exc:
        raise LLMError(f"{service} rejected the credentials; {credentials_hint}.") from exc
    except openai.RateLimitError as exc:
        raise LLMError(f"{service} rate limit reached; try again shortly.") from exc
    except openai.APIStatusError as exc:
        raise LLMError(f"{service} error {exc.status_code}: {exc.message}") from exc
    except openai.APIConnectionError as exc:
        raise LLMError(f"Could not reach {service}.") from exc


class OpenAISession(LLMSession):
    def __init__(
        self, provider: OpenAIProvider, *, system: str, tools: list[FunctionToolParam]
    ) -> None:
        self._provider = provider
        self._system = system
        self._tools = tools
        self._pending: ResponseInputParam = []
        self._previous_id: str | None = None

    def add_user_text(self, text: str, image: ImageInput | None = None) -> None:
        if image is None:
            self._pending.append({"role": "user", "content": text})
            return
        self._pending.append(
            {
                "role": "user",
                "content": [
                    {"type": "input_text", "text": text},
                    {"type": "input_image", "image_url": image.data_url, "detail": "auto"},
                ],
            }
        )

    def add_tool_outcomes(self, outcomes: Sequence[ToolOutcome]) -> None:
        for outcome in outcomes:
            content = f"Error: {outcome.content}" if outcome.is_error else outcome.content
            self._pending.append(
                {"type": "function_call_output", "call_id": outcome.call_id, "output": content}
            )

    async def complete(self) -> ModelTurn:
        response = await self._provider.create(
            instructions=self._system,
            input=self._pending,
            tools=self._tools,
            previous_response_id=self._previous_id,
        )
        self._previous_id = response.id
        self._pending = []
        return to_model_turn(response)


def to_model_turn(response: Response) -> ModelTurn:
    calls = [
        ToolCall(id=item.call_id, name=item.name, arguments=json.loads(item.arguments or "{}"))
        for item in response.output
        if item.type == "function_call"
    ]
    if calls:
        stop = StopReason.TOOL_USE
    elif response.status == "incomplete":
        reason = response.incomplete_details.reason if response.incomplete_details else None
        stop = StopReason.REFUSAL if reason == "content_filter" else StopReason.MAX_TOKENS
    else:
        stop = StopReason.END
    return ModelTurn(
        text=response.output_text.strip(),
        stop=stop,
        usage=_usage(response),
        tool_calls=tuple(calls),
    )


def _usage(response: Response) -> Usage:
    if response.usage is None:
        return Usage()
    cached = response.usage.input_tokens_details.cached_tokens
    return Usage(
        input_tokens=response.usage.input_tokens - cached,
        output_tokens=response.usage.output_tokens,
        cache_read_tokens=cached,
    )


def _to_tool_param(spec: ToolSpec) -> FunctionToolParam:
    return {
        "type": "function",
        "name": spec.name,
        "description": spec.description,
        "parameters": spec.input_schema,
        "strict": False,
    }
