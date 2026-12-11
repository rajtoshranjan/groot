import json
from pathlib import Path
from typing import Any

import httpx2
import openai
import pytest
from pydantic import ValidationError

from groot.config import Settings
from groot.errors import LLMError
from groot.llm.base import ImageInput, StopReason, ToolOutcome, ToolSpec, Usage
from groot.llm.openai_compatible import OpenAICompatibleProvider
from groot.llm.registry import build_provider

pytestmark = pytest.mark.anyio

TOOLS = [ToolSpec(name="rules__schedule", description="d", input_schema={"type": "object"})]


def completion(
    message: dict[str, Any], finish_reason: str = "stop", cached: int = 60
) -> dict[str, Any]:
    return {
        "id": "chatcmpl-1",
        "object": "chat.completion",
        "created": 0,
        "model": "claude-opus-5-5",
        "choices": [{"index": 0, "message": message, "finish_reason": finish_reason}],
        "usage": {
            "prompt_tokens": 100,
            "completion_tokens": 20,
            "total_tokens": 120,
            "prompt_tokens_details": {"cached_tokens": cached},
        },
    }


def settings_for(tmp_path: Path, **values: Any) -> Settings:
    return Settings(timezone="Asia/Kolkata", data_dir=tmp_path, _env_file=None, **values)


def provider(
    tmp_path: Path, replies: list[httpx2.Response], sent: list[dict[str, Any]]
) -> OpenAICompatibleProvider:
    def handler(request: httpx2.Request) -> httpx2.Response:
        sent.append({"url": str(request.url), "body": json.loads(request.content)})
        return replies.pop(0)

    client = openai.AsyncOpenAI(
        base_url="http://127.0.0.1:3456/v1",
        api_key="not-needed",
        max_retries=0,
        http_client=openai.DefaultAsyncHttpxClient(transport=httpx2.MockTransport(handler)),
    )
    return OpenAICompatibleProvider(settings_for(tmp_path, effort="high"), client)


async def test_tool_round_trip_replays_the_whole_transcript(tmp_path: Path) -> None:
    # Arrange
    sent: list[dict[str, Any]] = []
    tool_call = {
        "id": "call_1",
        "type": "function",
        "function": {"name": "rules__schedule", "arguments": '{"start": "2026-12-10T00:00:00"}'},
    }
    llm = provider(
        tmp_path,
        [
            httpx2.Response(
                200,
                json=completion(
                    {"role": "assistant", "content": None, "tool_calls": [tool_call]},
                    "tool_calls",
                ),
            ),
            httpx2.Response(
                200, json=completion({"role": "assistant", "content": "Standup at 10."})
            ),
        ],
        sent,
    ).open_session(system="be brief", tools=TOOLS)
    llm.add_user_text("tomorrow?")

    # Act
    first = await llm.complete()
    llm.add_tool_outcomes([ToolOutcome("call_1", "no events", is_error=False)])
    second = await llm.complete()

    # Assert
    assert first.stop is StopReason.TOOL_USE
    (call,) = first.tool_calls
    assert (call.id, call.name, call.arguments) == (
        "call_1",
        "rules__schedule",
        {"start": "2026-12-10T00:00:00"},
    )
    assert first.usage == Usage(input_tokens=40, output_tokens=20, cache_read_tokens=60)
    assert (second.text, second.stop) == ("Standup at 10.", StopReason.END)
    one, two = (s["body"] for s in sent)
    assert sent[0]["url"] == "http://127.0.0.1:3456/v1/chat/completions"
    assert one["model"] == "claude-opus-5-5"
    assert one["reasoning_effort"] == "high"
    assert one["tools"][0]["function"]["name"] == "rules__schedule"
    assert "tool_choice" not in one  # OCP refuses forced tool choice
    # Stateless: the second request carries everything, the assistant turn unchanged.
    assert two["messages"] == [
        {"role": "system", "content": "be brief"},
        {"role": "user", "content": "tomorrow?"},
        {"role": "assistant", "content": None, "tool_calls": [tool_call]},
        {"role": "tool", "tool_call_id": "call_1", "content": "no events"},
    ]


async def test_no_tools_means_no_tools_field(tmp_path: Path) -> None:
    # Arrange
    sent: list[dict[str, Any]] = []
    reply = completion({"role": "assistant", "content": "Quiet day."})
    llm = provider(tmp_path, [httpx2.Response(200, json=reply)], sent).open_session(
        system="s", tools=[]
    )
    llm.add_user_text("brief me")

    # Act
    result = await llm.complete()

    # Assert
    assert result.text == "Quiet day."
    assert "tools" not in sent[0]["body"]


@pytest.mark.parametrize(
    ("finish_reason", "refusal", "stop"),
    [("length", None, StopReason.MAX_TOKENS), ("stop", "no", StopReason.REFUSAL)],
)
async def test_stop_reasons(
    tmp_path: Path, finish_reason: str, refusal: str | None, stop: StopReason
) -> None:
    # Arrange
    message = {"role": "assistant", "content": "x", "refusal": refusal}
    reply = completion(message, finish_reason)
    llm = provider(tmp_path, [httpx2.Response(200, json=reply)], []).open_session(
        system="s", tools=[]
    )
    llm.add_user_text("hi")

    # Act
    result = await llm.complete()

    # Assert
    assert result.stop is stop


async def test_structured_output(tmp_path: Path) -> None:
    # Arrange
    sent: list[dict[str, Any]] = []
    reply = completion({"role": "assistant", "content": '{"decisions": []}'})
    llm = provider(tmp_path, [httpx2.Response(200, json=reply)], sent)

    # Act
    result = await llm.complete_structured(system="s", prompt="p", schema={"type": "object"})

    # Assert
    assert result.data == {"decisions": []}
    body = sent[0]["body"]
    assert body["response_format"]["type"] == "json_schema"
    assert body["messages"][0] == {"role": "system", "content": "s"}


async def test_structured_refusal_is_an_error(tmp_path: Path) -> None:
    # Arrange
    reply = completion({"role": "assistant", "content": None, "refusal": "could not comply"})
    llm = provider(tmp_path, [httpx2.Response(200, json=reply)], [])

    # Act & Assert
    with pytest.raises(LLMError, match="structured"):
        await llm.complete_structured(system="s", prompt="p", schema={"type": "object"})


async def test_server_down_is_an_llm_error(tmp_path: Path) -> None:
    # Arrange
    def refuse(request: httpx2.Request) -> httpx2.Response:
        raise httpx2.ConnectError("connection refused")

    client = openai.AsyncOpenAI(
        base_url="http://127.0.0.1:3456/v1",
        api_key="x",
        max_retries=0,
        http_client=openai.DefaultAsyncHttpxClient(transport=httpx2.MockTransport(refuse)),
    )
    llm = OpenAICompatibleProvider(settings_for(tmp_path), client).open_session(
        system="s", tools=[]
    )
    llm.add_user_text("hi")

    # Act & Assert
    with pytest.raises(LLMError, match="Could not reach"):
        await llm.complete()


def test_registered_and_defaults_to_local_ocp(tmp_path: Path) -> None:
    # Arrange
    settings = settings_for(tmp_path)

    # Act
    built = build_provider(settings, "openai_compatible")

    # Assert
    assert built.model == "claude-opus-5-5"
    assert settings.compat_base_url == "http://127.0.0.1:3456/v1"


@pytest.mark.parametrize(
    "url",
    ["http://127.0.0.1:3456/v1/", "http://localhost:3456/v1", "https://llm.example/v1"],
)
def test_base_url_allowed_and_trailing_slash_stripped(tmp_path: Path, url: str) -> None:
    # Act
    settings = settings_for(tmp_path, compat_base_url=url)

    # Assert
    assert not settings.compat_base_url.endswith("/")


@pytest.mark.parametrize("url", ["http://192.168.1.5:3456/v1", "http://box.tail1234.ts.net/v1"])
def test_plain_http_only_to_this_machine(tmp_path: Path, url: str) -> None:
    # Act & Assert
    with pytest.raises(ValidationError, match="compat_base_url"):
        settings_for(tmp_path, compat_base_url=url)


async def test_a_screenshot_is_an_image_url_part(tmp_path: Path) -> None:
    # Arrange
    sent: list[dict[str, Any]] = []
    reply = completion({"role": "assistant", "content": "A login page."})
    llm = provider(tmp_path, [httpx2.Response(200, json=reply)], sent).open_session(
        system="s", tools=[]
    )
    llm.add_user_text("what is this?", ImageInput("image/png", "AAAA"))

    # Act
    await llm.complete()

    # Assert
    assert sent[0]["body"]["messages"][1]["content"] == [
        {"type": "text", "text": "what is this?"},
        {"type": "image_url", "image_url": {"url": "data:image/png;base64,AAAA"}},
    ]
