"""Adapter for any OpenAI-compatible Chat Completions server.

Built for OCP, which serves a Claude Pro/Max subscription through Claude Code
(docs/ocp.md), and works the same for other such servers. Chat Completions is
stateless, so the session keeps the whole transcript and sends it every turn,
replaying assistant turns (tool calls included) unchanged.
"""

import json
from collections.abc import Sequence
from typing import Any

import openai
from openai.types.chat import (
    ChatCompletion,
    ChatCompletionAssistantMessageParam,
    ChatCompletionFunctionToolParam,
    ChatCompletionMessage,
    ChatCompletionMessageFunctionToolCallParam,
    ChatCompletionMessageParam,
)
from openai.types.shared_params import ResponseFormatJSONSchema

from groot.config import Settings
from groot.errors import LLMError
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
from groot.llm.openai import mapped_errors

SERVICE = "the OpenAI-compatible server"
CREDENTIALS_HINT = "check GROOT_COMPAT_API_KEY"
# The SDK insists on a key; local servers such as OCP on loopback ignore it.
NO_KEY = "not-needed"


class OpenAICompatibleProvider(BaseLLMProvider):
    name = "openai_compatible"

    def __init__(self, settings: Settings, client: openai.AsyncOpenAI | None = None) -> None:
        super().__init__(settings)
        self._client = client

    @property
    def model(self) -> str:
        return self.settings.compat_model

    def client(self) -> openai.AsyncOpenAI:
        if self._client is None:
            key = self.settings.compat_api_key.get_secret_value() or NO_KEY
            self._client = openai.AsyncOpenAI(base_url=self.settings.compat_base_url, api_key=key)
        return self._client

    def open_session(self, *, system: str, tools: Sequence[ToolSpec]) -> LLMSession:
        return OpenAICompatibleSession(
            self, system=system, tools=[_to_tool_param(t) for t in tools]
        )

    async def complete_structured(
        self, *, system: str, prompt: str, schema: dict[str, Any]
    ) -> StructuredResult:
        response_format: ResponseFormatJSONSchema = {
            "type": "json_schema",
            "json_schema": {"name": "result", "schema": schema, "strict": True},
        }
        completion = await self.create(
            messages=[
                {"role": "system", "content": system},
                {"role": "user", "content": prompt},
            ],
            tools=[],
            response_format=response_format,
        )
        message = completion.choices[0].message
        if message.refusal:
            raise LLMError("The model did not produce a valid structured reply.")
        try:
            data: dict[str, Any] = json.loads(message.content or "")
        except json.JSONDecodeError as exc:
            raise LLMError("The model's structured reply was not valid JSON.") from exc
        return StructuredResult(data=data, usage=_usage(completion))

    async def create(
        self,
        *,
        messages: list[ChatCompletionMessageParam],
        tools: list[ChatCompletionFunctionToolParam],
        response_format: ResponseFormatJSONSchema | None = None,
    ) -> ChatCompletion:
        with mapped_errors(SERVICE, credentials_hint=CREDENTIALS_HINT):
            return await self.client().chat.completions.create(
                model=self.model,
                messages=messages,
                tools=tools or openai.omit,
                reasoning_effort=self.settings.effort,
                response_format=openai.omit if response_format is None else response_format,
            )


class OpenAICompatibleSession(LLMSession):
    def __init__(
        self,
        provider: OpenAICompatibleProvider,
        *,
        system: str,
        tools: list[ChatCompletionFunctionToolParam],
    ) -> None:
        self._provider = provider
        self._tools = tools
        self._messages: list[ChatCompletionMessageParam] = [{"role": "system", "content": system}]

    def add_user_text(self, text: str, image: ImageInput | None = None) -> None:
        if image is None:
            self._messages.append({"role": "user", "content": text})
            return
        # OCP forwards image_url parts to Claude as image blocks.
        self._messages.append(
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": text},
                    {"type": "image_url", "image_url": {"url": image.data_url}},
                ],
            }
        )

    def add_tool_outcomes(self, outcomes: Sequence[ToolOutcome]) -> None:
        for outcome in outcomes:
            content = f"Error: {outcome.content}" if outcome.is_error else outcome.content
            self._messages.append(
                {"role": "tool", "tool_call_id": outcome.call_id, "content": content}
            )

    async def complete(self) -> ModelTurn:
        completion = await self._provider.create(messages=self._messages, tools=self._tools)
        self._messages.append(_assistant_replay(completion.choices[0].message))
        return to_model_turn(completion)


def _assistant_replay(message: ChatCompletionMessage) -> ChatCompletionAssistantMessageParam:
    """The assistant turn exactly as received, so the next request replays it unchanged."""
    replay: ChatCompletionAssistantMessageParam = {"role": "assistant", "content": message.content}
    calls: list[ChatCompletionMessageFunctionToolCallParam] = [
        {
            "id": call.id,
            "type": "function",
            "function": {"name": call.function.name, "arguments": call.function.arguments},
        }
        for call in message.tool_calls or []
        if call.type == "function"
    ]
    if calls:
        replay["tool_calls"] = calls
    return replay


def to_model_turn(completion: ChatCompletion) -> ModelTurn:
    choice = completion.choices[0]
    message = choice.message
    calls = [
        ToolCall(
            id=call.id,
            name=call.function.name,
            arguments=json.loads(call.function.arguments or "{}"),
        )
        for call in message.tool_calls or []
        if call.type == "function"
    ]
    if calls:
        stop = StopReason.TOOL_USE
    elif message.refusal or choice.finish_reason == "content_filter":
        stop = StopReason.REFUSAL
    elif choice.finish_reason == "length":
        stop = StopReason.MAX_TOKENS
    else:
        stop = StopReason.END
    return ModelTurn(
        text=(message.content or "").strip(),
        stop=stop,
        usage=_usage(completion),
        tool_calls=tuple(calls),
    )


def _usage(completion: ChatCompletion) -> Usage:
    usage = completion.usage
    if usage is None:
        return Usage()
    details = usage.prompt_tokens_details
    cached = (details.cached_tokens or 0) if details else 0
    return Usage(
        input_tokens=usage.prompt_tokens - cached,
        output_tokens=usage.completion_tokens,
        cache_read_tokens=cached,
    )


def _to_tool_param(spec: ToolSpec) -> ChatCompletionFunctionToolParam:
    return {
        "type": "function",
        "function": {
            "name": spec.name,
            "description": spec.description,
            "parameters": spec.input_schema,
        },
    }
