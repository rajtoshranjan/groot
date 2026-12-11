import json
from pathlib import Path
from typing import Any

import httpx2
import openai
import pytest

from groot.config import Settings
from groot.errors import ConfigError, LLMError
from groot.llm.base import ImageInput, StopReason, ToolOutcome, ToolSpec, Usage
from groot.llm.openai import OpenAIProvider

pytestmark = pytest.mark.anyio


def response(
    output: list[dict[str, Any]], *, rid: str, status: str = "completed"
) -> dict[str, Any]:
    return {
        "id": rid,
        "object": "response",
        "created_at": 0,
        "model": "gpt-test",
        "status": status,
        "output": output,
        "parallel_tool_calls": True,
        "tool_choice": "auto",
        "tools": [],
        "incomplete_details": {"reason": "max_output_tokens"} if status == "incomplete" else None,
        "usage": {
            "input_tokens": 100,
            "input_tokens_details": {"cached_tokens": 60},
            "output_tokens": 20,
            "output_tokens_details": {"reasoning_tokens": 0},
            "total_tokens": 120,
        },
    }


def message(text: str) -> dict[str, Any]:
    return {
        "type": "message",
        "id": "msg_1",
        "role": "assistant",
        "status": "completed",
        "content": [{"type": "output_text", "text": text, "annotations": []}],
    }


def provider(
    tmp_path: Path, replies: list[httpx2.Response], sent: list[dict[str, Any]]
) -> OpenAIProvider:
    def handler(request: httpx2.Request) -> httpx2.Response:
        sent.append(json.loads(request.content))
        return replies.pop(0)

    client = openai.AsyncOpenAI(
        api_key="test",
        max_retries=0,
        http_client=openai.DefaultAsyncHttpxClient(transport=httpx2.MockTransport(handler)),
    )
    settings = Settings(
        timezone="Asia/Kolkata", data_dir=tmp_path, openai_model="gpt-test", _env_file=None
    )
    return OpenAIProvider(settings, client)


TOOLS = [ToolSpec(name="rules__schedule", description="d", input_schema={"type": "object"})]


async def test_tool_round_trip_chains_responses(tmp_path: Path) -> None:
    # Arrange
    sent: list[dict[str, Any]] = []
    call = {
        "type": "function_call",
        "id": "fc_1",
        "call_id": "call_1",
        "name": "rules__schedule",
        "arguments": '{"start": "2026-12-10T00:00:00"}',
        "status": "completed",
    }
    llm = provider(
        tmp_path,
        [
            httpx2.Response(200, json=response([call], rid="resp_1")),
            httpx2.Response(200, json=response([message("Standup at 10.")], rid="resp_2")),
        ],
        sent,
    ).open_session(system="be brief", tools=TOOLS)
    llm.add_user_text("tomorrow?")

    # Act
    first = await llm.complete()
    llm.add_tool_outcomes([ToolOutcome("call_1", "nope", is_error=True)])
    second = await llm.complete()

    # Assert
    assert first.stop is StopReason.TOOL_USE
    (tool_call,) = first.tool_calls
    assert (tool_call.id, tool_call.arguments) == ("call_1", {"start": "2026-12-10T00:00:00"})
    assert first.usage == Usage(input_tokens=40, output_tokens=20, cache_read_tokens=60)
    assert (second.text, second.stop) == ("Standup at 10.", StopReason.END)
    one, two = sent
    assert one["instructions"] == "be brief"
    assert one["tools"][0]["name"] == "rules__schedule"
    assert "previous_response_id" not in one or one["previous_response_id"] is None
    assert two["previous_response_id"] == "resp_1"
    assert two["input"] == [
        {"type": "function_call_output", "call_id": "call_1", "output": "Error: nope"}
    ]


async def test_incomplete_response_maps_to_max_tokens(tmp_path: Path) -> None:
    # Arrange
    reply = response([message("partial")], rid="r", status="incomplete")
    llm = provider(tmp_path, [httpx2.Response(200, json=reply)], []).open_session(
        system="s", tools=[]
    )
    llm.add_user_text("hi")

    # Act
    result = await llm.complete()

    # Assert
    assert result.stop is StopReason.MAX_TOKENS


async def test_structured_output(tmp_path: Path) -> None:
    # Arrange
    sent: list[dict[str, Any]] = []
    reply = response([message('{"decisions": []}')], rid="r")
    llm = provider(tmp_path, [httpx2.Response(200, json=reply)], sent)

    # Act
    result = await llm.complete_structured(system="s", prompt="p", schema={"type": "object"})

    # Assert
    assert result.data == {"decisions": []}
    assert sent[0]["text"]["format"]["type"] == "json_schema"


async def test_api_errors_become_llm_errors(tmp_path: Path) -> None:
    # Arrange
    error = {"error": {"message": "bad key", "type": "invalid_request_error", "code": None}}
    llm = provider(tmp_path, [httpx2.Response(401, json=error)], []).open_session(
        system="s", tools=[]
    )
    llm.add_user_text("hi")

    # Act & Assert
    with pytest.raises(LLMError, match="credentials"):
        await llm.complete()


def test_needs_a_model_name(settings: Settings) -> None:
    # Act & Assert
    with pytest.raises(ConfigError, match="GROOT_OPENAI_MODEL"):
        OpenAIProvider(settings)


async def test_a_screenshot_is_an_input_image(tmp_path: Path) -> None:
    # Arrange
    sent: list[dict[str, Any]] = []
    reply = response([message("A login page.")], rid="r")
    llm = provider(tmp_path, [httpx2.Response(200, json=reply)], sent).open_session(
        system="s", tools=[]
    )
    llm.add_user_text("what is this?", ImageInput("image/jpeg", "AAAA"))

    # Act
    await llm.complete()

    # Assert
    assert sent[0]["input"][0]["content"] == [
        {"type": "input_text", "text": "what is this?"},
        {"type": "input_image", "image_url": "data:image/jpeg;base64,AAAA", "detail": "auto"},
    ]
