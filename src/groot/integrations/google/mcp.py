"""Connecting to Google's official MCP servers with the assistant account's token."""

import json
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

import httpx2
from mcp import Client
from mcp.client.streamable_http import streamable_http_client
from mcp.types import CallToolResult, TextContent

from groot.errors import ToolError
from groot.integrations.google.oauth import GoogleTokenStore

CALENDAR_MCP_URL = "https://calendarmcp.googleapis.com/mcp/v1"
GMAIL_MCP_URL = "https://gmailmcp.googleapis.com/mcp/v1"

# Matches the MCP SDK's defaults: the server may hold a response stream open.
HTTP_TIMEOUT = httpx2.Timeout(30.0, read=300.0)


class GoogleMCP:
    """Opens a short-lived MCP session per operation, with a fresh access token."""

    def __init__(self, url: str, tokens: GoogleTokenStore, service: str) -> None:
        self._url = url
        self._tokens = tokens
        self._service = service

    @asynccontextmanager
    async def session(self) -> AsyncIterator["GoogleSession"]:
        headers = {"Authorization": f"Bearer {await self._tokens.access_token()}"}
        async with (
            httpx2.AsyncClient(headers=headers, timeout=HTTP_TIMEOUT) as http,
            Client(streamable_http_client(self._url, http_client=http)) as client,
        ):
            yield GoogleSession(client, self._service)


class GoogleSession:
    def __init__(self, client: Client, service: str) -> None:
        self._client = client
        self._service = service

    async def call(self, tool: str, arguments: dict[str, Any]) -> dict[str, Any]:
        return payload(await self._client.call_tool(tool, arguments), self._service)


def payload(result: CallToolResult, service: str) -> dict[str, Any]:
    text = "\n".join(b.text for b in result.content if isinstance(b, TextContent))
    if result.is_error:
        raise ToolError(f"{service}: {text or 'unknown error'}")
    if isinstance(result.structured_content, dict):
        return result.structured_content
    if not text.strip():
        return {}
    try:
        data: dict[str, Any] = json.loads(text)
    except json.JSONDecodeError as exc:
        raise ToolError(f"{service} returned a result that is not JSON") from exc
    return data
