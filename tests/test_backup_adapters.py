"""What every provider's adapter does for models that stand in for each other: it takes over
what another model said, and says whether another one could answer instead."""

import json
from collections.abc import Callable, Mapping, Sequence
from typing import Any

import anthropic
import httpx2
import openai
import pytest

from groot.config import Settings
from groot.errors import LLMError, ModelUnavailable
from groot.llm.anthropic import AnthropicProvider
from groot.llm.backup import LONG_REST, Lineup, WithBackups
from groot.llm.base import (
    NO_WORDS,
    SDK_RETRIES,
    BaseLLMProvider,
    ModelTurn,
    StopReason,
    ToolCall,
    ToolOutcome,
    ToolSpec,
    Usage,
    retries,
    status_error,
)
from groot.llm.chatgpt import PLAN_LIMIT, PLAN_LIMIT_CODE, ChatGPTProvider
from groot.llm.chatgpt_auth import ChatGPTTokens
from groot.llm.openai import OpenAIProvider
from groot.llm.openai_compatible import OpenAICompatibleProvider
from tests.conftest import openai_message, openai_response, sse
from tests.test_anthropic_adapter import message
from tests.test_chatgpt_adapter import signed_in
from tests.test_openai_compatible_adapter import completion

pytestmark = pytest.mark.anyio

TOOLS = [ToolSpec(name="clock__ping", description="d", input_schema={"type": "object"})]
STEP = ModelTurn(
    "Looking.", StopReason.TOOL_USE, Usage(), (ToolCall("call_1", "clock__ping", {"n": 1}),)
)
SILENT = ModelTurn("", StopReason.END, Usage())
Handler = Callable[[httpx2.Request], httpx2.Response]
NAMES = ("anthropic", "chatgpt", "openai", "openai_compatible")


def build(name: str, settings: Settings, handler: Handler) -> BaseLLMProvider:
    """That provider over a stand-in for its service. The SDKs ask only once, as they do
    when there is a backup."""
    wire = httpx2.MockTransport(handler)
    chosen = settings.model_copy(
        update={"openai_model": "gpt-test", "chatgpt_keep_connection": False}
    )
    if name == "anthropic":
        return AnthropicProvider(
            chosen,
            anthropic.AsyncAnthropic(
                api_key="k",
                max_retries=0,
                http_client=anthropic.DefaultAsyncHttpxClient(transport=wire),
            ),
        )
    client = openai.AsyncOpenAI(
        api_key="k",
        base_url="https://service.test/v1",
        max_retries=0,
        http_client=openai.DefaultAsyncHttpxClient(transport=wire),
    )
    if name == "chatgpt":
        tokens = ChatGPTTokens(signed_in(chosen.chatgpt_auth_path))
        return ChatGPTProvider(chosen, client, tokens)
    if name == "openai":
        return OpenAIProvider(chosen, client)
    return OpenAICompatibleProvider(chosen, client)


def reply(name: str, text: str) -> httpx2.Response:
    """What that service answers with."""
    if name == "anthropic":
        return httpx2.Response(200, json=message([{"type": "text", "text": text}], "end_turn"))
    if name == "openai_compatible":
        return httpx2.Response(200, json=completion({"role": "assistant", "content": text}))
    answer = openai_response([openai_message(text)], rid="r")
    return sse({"type": "response.completed", "response": answer})


def ignored(piece: str) -> None:
    """Somebody reads along, so that the adapters that can stream do."""


def said(name: str, body: Mapping[str, Any]) -> list[Any]:
    """The conversation in a request, without the instructions and marks for the cache."""
    if name == "anthropic":
        return [_plain(part) for part in body["messages"]]
    if name == "openai_compatible":
        return list(body["messages"][1:])
    return list(body["input"])


def _plain(part: dict[str, Any]) -> dict[str, Any]:
    content = part["content"]
    if isinstance(content, list):
        content = [{k: v for k, v in block.items() if k != "cache_control"} for block in content]
    return {"role": part["role"], "content": content}


def _responses(text: str) -> list[dict[str, Any]]:
    """In the Responses API, which OpenAI's two adapters share."""
    return [
        {"role": "assistant", "content": text},
        {
            "type": "function_call",
            "call_id": "call_1",
            "name": "clock__ping",
            "arguments": '{"n": 1}',
        },
        {"type": "function_call_output", "call_id": "call_1", "output": "pong"},
    ]


TAKEN_OVER: dict[str, list[dict[str, Any]]] = {
    "anthropic": [
        {
            "role": "assistant",
            "content": [
                {"type": "text", "text": "Looking."},
                {"type": "tool_use", "id": "call_1", "name": "clock__ping", "input": {"n": 1}},
            ],
        },
        {
            "role": "user",
            "content": [{"type": "tool_result", "tool_use_id": "call_1", "content": "pong"}],
        },
    ],
    "chatgpt": _responses("Looking."),
    "openai": _responses("Looking."),
    "openai_compatible": [
        {
            "role": "assistant",
            "content": "Looking.",
            "tool_calls": [
                {
                    "id": "call_1",
                    "type": "function",
                    "function": {"name": "clock__ping", "arguments": '{"n": 1}'},
                }
            ],
        },
        {"role": "tool", "tool_call_id": "call_1", "content": "pong"},
    ],
}


@pytest.mark.parametrize("name", NAMES)
async def test_goes_on_from_a_step_another_model_took(settings: Settings, name: str) -> None:
    # Arrange
    sent: list[dict[str, Any]] = []

    def service(request: httpx2.Request) -> httpx2.Response:
        sent.append(json.loads(request.content))
        return reply(name, "It said pong.")

    session = build(name, settings, service).open_session(system="s", tools=TOOLS)
    session.add_user_text("ping it")
    session.adopt(STEP)
    session.add_tool_outcomes([ToolOutcome("call_1", "pong")])

    # Act
    turn = await session.complete(ignored)

    # Assert
    assert turn.text == "It said pong."
    asked, *taken_over = said(name, sent[0])
    assert asked["role"] == "user"
    assert [_without_defaults(part) for part in taken_over] == TAKEN_OVER[name]


def _without_defaults(part: dict[str, Any]) -> dict[str, Any]:
    """Whether a tool failed is said by some even when it didn't."""
    content = part.get("content")
    if not isinstance(content, list):
        return part
    return part | {
        "content": [{k: v for k, v in b.items() if (k, v) != ("is_error", False)} for b in content]
    }


@pytest.mark.parametrize("name", NAMES)
async def test_a_reply_without_words_is_still_a_reply(settings: Settings, name: str) -> None:
    # Arrange: services refuse one that is empty.
    sent: list[dict[str, Any]] = []

    def service(request: httpx2.Request) -> httpx2.Response:
        sent.append(json.loads(request.content))
        return reply(name, "Yes.")

    session = build(name, settings, service).open_session(system="s", tools=[])
    session.add_user_text("hm")
    session.adopt(SILENT)
    session.add_user_text("are you there?")

    # Act
    await session.complete(ignored)

    # Assert
    _, silence, _ = said(name, sent[0])
    assert silence["role"] == "assistant"
    assert NO_WORDS in json.dumps(silence)


# Whether another model could answer instead


async def failure(provider: BaseLLMProvider) -> LLMError:
    session = provider.open_session(system="s", tools=[])
    session.add_user_text("hi")
    with pytest.raises(LLMError) as raised:
        await session.complete(ignored)
    return raised.value


ERROR = {"error": {"type": "e", "message": "no", "code": None}}


@pytest.mark.parametrize("name", NAMES)
@pytest.mark.parametrize("status", [401, 402, 403, 404, 429, 500, 503, 529])
async def test_a_service_with_nothing_to_give_is_unavailable(
    settings: Settings, name: str, status: int
) -> None:
    # Arrange
    provider = build(name, settings, lambda request: httpx2.Response(status, json=ERROR))

    # Act
    exc = await failure(provider)

    # Assert
    assert isinstance(exc, ModelUnavailable)
    assert exc.passing is exc.again is (status >= 500)


@pytest.mark.parametrize(
    "said",
    [
        "Your credit balance is too low to access the Anthropic API. Go to Plans & Billing.",
        "You have reached your specified API usage limits. You will regain access on 2027-02-01.",
        "You have reached your specified workspace API usage limits. You will regain access soon.",
    ],
)
async def test_an_account_that_may_spend_no_more_is_unavailable(
    settings: Settings, said: str
) -> None:
    # Arrange
    spent = {"type": "error", "error": {"type": "invalid_request_error", "message": said}}
    provider = build("anthropic", settings, lambda request: httpx2.Response(400, json=spent))

    # Act
    exc = await failure(provider)

    # Assert
    assert isinstance(exc, ModelUnavailable)
    assert not exc.again and said in str(exc)


async def test_a_spend_cap_is_not_called_a_rate_limit(settings: Settings) -> None:
    # Arrange
    capped = {
        "type": "error",
        "error": {
            "type": "rate_limit_error",
            "message": "You have reached your API usage limits.",
            "details": {"error_code": "enforced_spend_limit_reached"},
        },
    }
    provider = build("anthropic", settings, lambda request: httpx2.Response(429, json=capped))

    # Act
    exc = await failure(provider)

    # Assert
    assert isinstance(exc, ModelUnavailable)
    assert "You have reached your API usage limits." in str(exc)


@pytest.mark.parametrize("name", NAMES)
@pytest.mark.parametrize("status", [400, 413, 422])
async def test_a_wrong_request_is_wrong_everywhere(
    settings: Settings, name: str, status: int
) -> None:
    # Arrange
    provider = build(name, settings, lambda request: httpx2.Response(status, json=ERROR))

    # Act
    exc = await failure(provider)

    # Assert
    assert not isinstance(exc, ModelUnavailable)


@pytest.mark.parametrize("name", NAMES)
@pytest.mark.parametrize(
    ("trouble", "again"), [(httpx2.ConnectError, True), (httpx2.ReadTimeout, False)]
)
async def test_no_connection_is_unavailable_and_a_long_wait_is_not_waited_for_twice(
    settings: Settings, name: str, trouble: type[httpx2.TransportError], again: bool
) -> None:
    # Arrange
    def service(request: httpx2.Request) -> httpx2.Response:
        raise trouble("no", request=request)

    # Act
    exc = await failure(build(name, settings, service))

    # Assert
    assert isinstance(exc, ModelUnavailable)
    assert (exc.passing, exc.again) == (True, again)


@pytest.mark.parametrize("name", ["chatgpt", "openai"])
@pytest.mark.parametrize(
    ("code", "unavailable", "passing"),
    [
        ("server_error", True, True),
        ("server_is_overloaded", True, True),
        ("rate_limit_exceeded", True, False),
        ("insufficient_quota", True, False),
        ("context_length_exceeded", False, False),
        ("invalid_prompt", False, False),
    ],
)
@pytest.mark.parametrize("kind", ["response.failed", "error"])
async def test_a_reply_that_fails_half_way_says_which_it_was(
    settings: Settings, name: str, code: str, unavailable: bool, passing: bool, kind: str
) -> None:
    # Arrange
    failed = openai_response([], rid="r", status="failed")
    events: dict[str, dict[str, Any]] = {
        "response.failed": {"response": failed | {"error": {"code": code, "message": "no"}}},
        "error": {"code": code, "message": "no", "param": None},
    }
    provider = build(name, settings, lambda request: sse({"type": kind} | events[kind]))

    # Act
    exc = await failure(provider)

    # Assert
    assert isinstance(exc, ModelUnavailable) is unavailable
    assert (isinstance(exc, ModelUnavailable) and exc.passing) or not passing


@pytest.mark.parametrize("name", ["chatgpt", "openai"])
async def test_a_reply_that_just_stops_is_asked_for_again(settings: Settings, name: str) -> None:
    # Act
    exc = await failure(build(name, settings, lambda request: sse()))

    # Assert
    assert isinstance(exc, ModelUnavailable) and exc.again


async def test_the_plans_limit_makes_way_for_a_backup(settings: Settings) -> None:
    # Arrange
    limited = {"error": {"type": "usage_limit", "message": "limit", "code": PLAN_LIMIT_CODE}}
    plan = build("chatgpt", settings, lambda request: httpx2.Response(429, json=limited))
    claude = build("anthropic", settings, lambda request: reply("anthropic", "Hi."))
    session = WithBackups([plan, claude]).open_session(system="s", tools=TOOLS)
    session.add_user_text("hi")

    # Act
    turn = await session.complete(ignored)

    # Assert
    assert turn.text == "Hi."
    assert turn.stand_in is not None
    assert (turn.stand_in.provider, turn.stand_in.because) == ("anthropic", PLAN_LIMIT)


async def test_no_sign_in_makes_way_for_a_backup(settings: Settings) -> None:
    # Arrange: as on a phone that was never signed in, with the computers off.
    plan = ChatGPTProvider(settings, tokens=ChatGPTTokens(settings.chatgpt_auth_path))
    claude = build("anthropic", settings, lambda request: reply("anthropic", "Hi."))
    session = WithBackups([plan, claude]).open_session(system="s", tools=[])
    session.add_user_text("hi")

    # Act
    turn = await session.complete(ignored)

    # Assert
    assert turn.text == "Hi."
    assert turn.stand_in is not None and "groot chatgpt-login" in turn.stand_in.because


@pytest.mark.parametrize(
    "order", [("anthropic", "chatgpt"), ("openai", "anthropic"), ("openai_compatible", "openai")]
)
async def test_a_task_passes_between_real_formats_and_back(
    settings: Settings, order: Sequence[str]
) -> None:
    # Arrange: the first answers, can't, then can again.
    first, second = order
    sent: dict[str, list[Any]] = {first: [], second: []}
    down: set[str] = set()
    now = [0.0]

    def service(name: str, text: str) -> Handler:
        def answer(request: httpx2.Request) -> httpx2.Response:
            if name in down:
                return httpx2.Response(429, json=ERROR)
            sent[name].append(json.loads(request.content))
            return reply(name, text)

        return answer

    models = [
        build(first, settings, service(first, "From the first.")),
        build(second, settings, service(second, "From the second.")),
    ]
    provider = WithBackups(models, Lineup(models, clock=lambda: now[0]))
    session = provider.open_session(system="s", tools=TOOLS)
    answers = []

    # Act
    for number, cannot in enumerate((set[str](), {first}, set[str]())):
        down.clear()
        down.update(cannot)
        session.add_user_text(f"question {number}")
        answers.append((await session.complete(ignored)).text)
        now[0] += LONG_REST

    # Assert
    assert answers == ["From the first.", "From the second.", "From the first."]
    for name, count in ((first, 2), (second, 1)):
        assert len(sent[name]) == count
    told = json.dumps(sent[second][0])
    assert "question 0" in told and "From the first." in told and "question 1" in told
    last = json.dumps(sent[first][-1])
    assert "question 1" in last and "From the second." in last and "question 2" in last


# How often to ask again


@pytest.mark.parametrize(
    ("headers", "again", "wait"),
    [
        ({}, True, None),
        ({"retry-after": "1"}, True, 1.0),
        ({"retry-after": "30"}, False, 30.0),
        ({"retry-after": "Wed, 21 Oct 2026 07:28:00 GMT"}, True, None),
        ({"retry-after": "-3"}, True, 0.0),
    ],
)
def test_a_service_that_says_how_long_is_believed(
    headers: dict[str, str], again: bool, wait: float | None
) -> None:
    # Act
    exc = status_error("down", 503, headers)

    # Assert
    assert isinstance(exc, ModelUnavailable)
    assert (exc.again, exc.wait) == (again, wait)


def test_with_a_backup_the_sdk_leaves_asking_again_to_groot(settings: Settings) -> None:
    # Act & Assert
    assert retries(settings) == SDK_RETRIES
    assert retries(settings.model_copy(update={"backup_models": "anthropic"})) == 0
