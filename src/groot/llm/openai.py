"""OpenAI adapter. The only module that imports the OpenAI SDK.

Uses the Responses API. The conversation is kept server-side and chained with
`previous_response_id`, so each request sends only the new input items.
"""

from __future__ import annotations

import asyncio
import json
import os
from collections.abc import AsyncIterator, Iterator, Mapping, Sequence
from contextlib import contextmanager
from importlib import import_module
from typing import TYPE_CHECKING, Any

from groot.config import Effort, Settings
from groot.errors import ConfigError, LLMError, ModelUnavailable
from groot.llm.base import (
    NO_WORDS,
    BaseLLMProvider,
    ImageInput,
    LLMSession,
    ModelTurn,
    StopReason,
    StructuredResult,
    TextSink,
    ToolCall,
    ToolOutcome,
    ToolSpec,
    Usage,
    retries,
    status_error,
)

if TYPE_CHECKING:
    import openai
    from openai.types.responses import (
        FunctionToolParam,
        Response,
        ResponseFunctionCallOutputItemListParam,
        ResponseInputImageParam,
        ResponseInputItemParam,
        ResponseInputMessageContentListParam,
        ResponseInputParam,
        ResponsesServerEvent,
        ResponseStreamEvent,
        ResponseTextConfigParam,
    )
    from openai.types.shared_params import Reasoning

MAX_OUTPUT_TOKENS = 16_000
# What a stream that began can end with that says nothing about the request.
SERVICE_FAILED = frozenset({"server_error", "server_is_overloaded", "slow_down"})
LIMITED = frozenset({"rate_limit_exceeded", "insufficient_quota", "usage_limit_reached"})


_loaded = False


async def load_openai() -> None:
    """Import once off the event loop, including when a question arrives during startup."""
    global _loaded
    if not _loaded:
        await asyncio.to_thread(import_module, "openai")
        _loaded = True


def _client(settings: Settings) -> openai.AsyncOpenAI:
    import openai

    kept = settings.openai_api_key.get_secret_value()
    if not kept or "OPENAI_API_KEY" in os.environ:
        # The SDK reads it from there itself.
        return openai.AsyncOpenAI(max_retries=retries(settings))
    return openai.AsyncOpenAI(api_key=kept, max_retries=retries(settings))


class OpenAIProvider(BaseLLMProvider):
    name = "openai"
    warm_up = staticmethod(load_openai)
    model_setting = "openai_model"

    @classmethod
    async def list_models(cls, settings: Settings) -> list[str]:
        """Every model the API key can use, by name."""
        await cls.warm_up()
        import openai

        with mapped_errors("OpenAI", credentials_hint="check OPENAI_API_KEY"):
            try:
                client = _client(settings)
            except openai.OpenAIError as exc:
                raise ModelUnavailable(f"OpenAI client could not start: {exc}") from exc
            async with client:
                return sorted([model.id async for model in client.models.list()])

    def __init__(self, settings: Settings, client: openai.AsyncOpenAI | None = None) -> None:
        super().__init__(settings)
        if not settings.openai_model:
            raise ConfigError("set GROOT_OPENAI_MODEL to use the openai provider")
        self._client = client
        self._may_stream = True

    @property
    def model(self) -> str:
        return self.settings.openai_model

    def client(self) -> openai.AsyncOpenAI:
        """Built on first use, with OPENAI_API_KEY from the environment or the setting."""
        import openai

        if self._client is None:
            try:
                self._client = _client(self.settings)
            except openai.OpenAIError as exc:
                raise ModelUnavailable(f"OpenAI client could not start: {exc}") from exc
        return self._client

    def open_session(
        self, *, system: str, tools: Sequence[ToolSpec], effort: Effort | None = None
    ) -> LLMSession:
        return OpenAISession(
            self, system=system, tools=[to_tool_param(t) for t in tools], effort=effort
        )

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
        return StructuredResult(data=data, usage=response_usage(response))

    async def create(
        self,
        *,
        instructions: str,
        input: ResponseInputParam,
        tools: list[FunctionToolParam],
        previous_response_id: str | None,
        text: ResponseTextConfigParam | None = None,
        effort: Effort | None = None,
        on_text: TextSink | None = None,
    ) -> Response:
        """The finished response, streamed when `on_text` wants the answer's
        text as it arrives and the account may stream this model."""
        await self.warm_up()
        import openai
        from openai.types.responses import Response

        reasoning: Reasoning = {"effort": effort or self.settings.effort}

        async def ask(*, streaming: bool) -> Response:
            reply = await self.client().responses.create(
                model=self.model,
                instructions=instructions,
                input=input,
                tools=tools,
                previous_response_id=previous_response_id,
                max_output_tokens=MAX_OUTPUT_TOKENS,
                reasoning=reasoning,
                text=openai.omit if text is None else text,
                stream=streaming,
            )
            if isinstance(reply, Response):
                return reply
            return await read_stream(reply, "OpenAI", on_text)

        with mapped_errors("OpenAI", credentials_hint="check OPENAI_API_KEY"):
            if on_text is not None and self._may_stream:
                try:
                    return await ask(streaming=True)
                except openai.BadRequestError as exc:
                    # OpenAI streams some models only to verified organizations.
                    if exc.param != "stream":
                        raise
                    self._may_stream = False
            return await ask(streaming=False)


@contextmanager
def mapped_errors(service: str, *, credentials_hint: str) -> Iterator[None]:
    """Turn OpenAI SDK errors into LLMError. Shared with the OpenAI-compatible adapter."""
    import openai

    try:
        yield
    except openai.AuthenticationError as exc:
        told = f"{service} rejected the credentials; {credentials_hint}."
        raise ModelUnavailable(told) from exc
    except openai.APIStatusError as exc:
        limited = isinstance(exc, openai.RateLimitError)
        told = (
            f"{service} rate limit reached; try again shortly."
            if limited
            else f"{service} error {exc.status_code}: {exc.message}"
        )
        raise status_error(told, exc.status_code, exc.response.headers) from exc
    except openai.APIConnectionError as exc:
        again = not isinstance(exc, openai.APITimeoutError)
        raise ModelUnavailable(f"Could not reach {service}.", passing=True, again=again) from exc


def stream_error(message: str, code: str | None) -> LLMError:
    """The error for a reply that failed after it had begun."""
    if code in LIMITED:
        return ModelUnavailable(message)
    if not code or code in SERVICE_FAILED:
        return ModelUnavailable(message, passing=True, again=True)
    return LLMError(message)


class AnswerText:
    """Passes on the text of the model's answer as it is written.

    What it writes ahead of a tool call ("I'll open Safari.") comes first and
    looks the same, so only a message the service marks as the final answer is
    passed on. Without a mark nothing is: the caller has the whole reply at the end.
    """

    def __init__(self, on_text: TextSink | None) -> None:
        self._on_text = on_text
        self._answers: set[str] = set()

    def feed(self, event: ResponseStreamEvent | ResponsesServerEvent) -> None:
        if self._on_text is None:
            return
        if event.type == "response.output_item.added":
            if event.item.type == "message" and event.item.phase == "final_answer":
                self._answers.add(event.item.id)
        elif event.type == "response.output_text.delta" and event.item_id in self._answers:
            self._on_text(event.delta)


async def read_stream(
    stream: AsyncIterator[ResponseStreamEvent],
    service: str,
    on_text: TextSink | None,
    *,
    explained: Mapping[str, str] | None = None,
) -> Response:
    """The finished response of a stream, its answer passed on as it arrives.

    A response that stopped early (`response.incomplete`) is returned for the
    caller to map; a failed or broken stream is an LLMError, in the words
    `explained` has for its code. Shared with the ChatGPT-plan adapter.
    """
    answer = AnswerText(on_text)
    async for event in stream:
        answer.feed(event)
        if event.type in ("response.completed", "response.incomplete"):
            return event.response
        if event.type == "response.failed":
            error = event.response.error
            told = f"{service} failed: {error.message if error else 'unknown'}"
            raise stream_error(told, error.code if error else None)
        if event.type == "error":
            if known := (explained or {}).get(event.code or ""):
                raise ModelUnavailable(known)
            raise stream_error(f"{service} error: {event.message}", event.code)
    raise stream_error(f"The {service} reply was cut off; try again.", None)


class OpenAISession(LLMSession):
    def __init__(
        self,
        provider: OpenAIProvider,
        *,
        system: str,
        tools: list[FunctionToolParam],
        effort: Effort | None = None,
    ) -> None:
        self._provider = provider
        self._effort = effort
        self._system = system
        self._tools = tools
        self._pending: ResponseInputParam = []
        self._previous_id: str | None = None

    def add_user_text(
        self, text: str, image: ImageInput | None = None, files: Sequence[ImageInput] = ()
    ) -> None:
        shown = [*files, *([image] if image else [])]
        if not shown:
            self._pending.append({"role": "user", "content": text})
            return
        self._pending.append({"role": "user", "content": user_parts(text, shown)})

    def add_tool_outcomes(self, outcomes: Sequence[ToolOutcome]) -> None:
        # The transcript lives on OpenAI's side (previous_response_id), so a
        # step's screenshot stays in it: older ones cannot be dropped here.
        for outcome in outcomes:
            content = f"Error: {outcome.content}" if outcome.is_error else outcome.content
            output: str | ResponseFunctionCallOutputItemListParam = content
            if outcome.image is not None:
                output = [
                    {"type": "input_image", "image_url": outcome.image.data_url, "detail": "auto"},
                    {"type": "input_text", "text": content},
                ]
            self._pending.append(
                {"type": "function_call_output", "call_id": outcome.call_id, "output": output}
            )

    async def complete(self, on_text: TextSink | None = None) -> ModelTurn:
        response = await self._provider.create(
            instructions=self._system,
            input=self._pending,
            tools=self._tools,
            previous_response_id=self._previous_id,
            effort=self._effort,
            on_text=on_text,
        )
        self._previous_id = response.id
        self._pending = []
        return to_model_turn(response)

    def adopt(self, turn: ModelTurn) -> None:
        self._pending.extend(adopted(turn))


def user_parts(text: str, images: Sequence[ImageInput]) -> ResponseInputMessageContentListParam:
    """What the user says with pictures. Shared with the ChatGPT-plan adapter."""
    return [
        {"type": "input_text", "text": text},
        *(_picture(image) for image in images),
    ]


def _picture(image: ImageInput) -> ResponseInputImageParam:
    return {"type": "input_image", "image_url": image.data_url, "detail": "auto"}


def adopted(turn: ModelTurn) -> list[ResponseInputItemParam]:
    """A reply another model gave, as input. Shared with the ChatGPT-plan adapter."""
    said: list[ResponseInputItemParam] = []
    if turn.text or not turn.tool_calls:
        said.append({"role": "assistant", "content": turn.text or NO_WORDS})
    for call in turn.tool_calls:
        said.append(
            {
                "type": "function_call",
                "call_id": call.id,
                "name": call.name,
                "arguments": json.dumps(call.arguments),
            }
        )
    return said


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
        usage=response_usage(response),
        tool_calls=tuple(calls),
    )


def response_usage(response: Response) -> Usage:
    if response.usage is None:
        return Usage()
    cached = response.usage.input_tokens_details.cached_tokens
    return Usage(
        input_tokens=response.usage.input_tokens - cached,
        output_tokens=response.usage.output_tokens,
        cache_read_tokens=cached,
    )


def to_tool_param(spec: ToolSpec) -> FunctionToolParam:
    return {
        "type": "function",
        "name": spec.name,
        "description": spec.description,
        "parameters": spec.input_schema,
        "strict": False,
    }
