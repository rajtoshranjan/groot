"""A stand-in for Gmail: its MCP server and its API, over the messages a test puts in.

Both answer as Google documents them: a format that holds no subject gives none, files are
named by the MCP server and given out only by the API, and every call is written down.
"""

import base64
import json
import re
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx2
from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError

from groot.integrations.google.gmail import GmailFiles, GmailSender, GmailSource
from groot.integrations.google.oauth import GoogleTokenStore, OAuthClient
from tests.conftest import IST, google_mcp

ME = "you@example.com"
# What each format holds besides where a message is and when it came.
_SHORT = {"subject", "snippet", "sender", "toRecipients", "ccRecipients", "addressDisplayNames"}
_FORMATS = {
    "METADATA_ONLY": {"sender", "toRecipients", "ccRecipients", "addressDisplayNames"},
    "MINIMAL": _SHORT,
    "PLAIN_TEXT": _SHORT | {"plaintextBody", "attachments"},
}


def given(arguments: dict[str, Any]) -> dict[str, Any]:
    """The arguments a stand-in tool was called with, leaving out the ones not sent."""
    return {k: v for k, v in arguments.items() if v is not None and k != "self"}


class Mailbox:
    def __init__(self, tmp_path: Path) -> None:
        self.messages: list[dict[str, Any]] = []
        self.files: dict[tuple[str, str], bytes] = {}
        self.calls: list[tuple[str, dict[str, Any]]] = []
        self.asked: list[str] = []
        # What the API answers instead, when it refuses.
        self.refusal: httpx2.Response | httpx2.HTTPError | None = None
        self._tmp_path = tmp_path

    def add(
        self,
        mail_id: str,
        subject: str,
        text: str = "",
        *,
        sender: str = "sam@example.com",
        thread: str = "",
        hours_ago: float = 1,
        files: list[tuple[str, bytes]] | None = None,
        labels: list[str] | None = None,
        **more: Any,
    ) -> None:
        received = datetime.now(UTC) - timedelta(hours=hours_ago)
        self.messages.append(
            {
                "id": mail_id,
                "threadId": thread or f"t-{mail_id}",
                "subject": subject,
                "snippet": " ".join(text.split())[:100],
                "plaintextBody": text,
                "sender": sender,
                "toRecipients": [ME],
                "date": received.strftime("%Y-%m-%dT%H:%M:%SZ"),
                "labelIds": ["INBOX"] if labels is None else labels,
                "attachments": [
                    {"id": f"mcp-{at}", "partId": str(at), "filename": name}
                    for at, (name, _) in enumerate(files or [], 1)
                ],
                **more,
            }
        )
        for at, (_, data) in enumerate(files or [], 1):
            self.files[mail_id, str(at)] = data

    @property
    def source(self) -> GmailSource:
        mcp = google_mcp(self._tmp_path, self._server(), "Gmail")
        client = OAuthClient(client_id="c", client_secret="s", redirect_port=8766)
        tokens = GoogleTokenStore(client, self._tmp_path / "google-token.json")
        files = GmailFiles(tokens, transport=httpx2.MockTransport(self._api))
        return GmailSource(mcp, files, IST)

    @property
    def sender(self) -> GmailSender:
        return GmailSender(google_mcp(self._tmp_path, self._server(), "Gmail"))

    def _shown(self, message: dict[str, Any], format_: str) -> dict[str, Any]:
        keys = _FORMATS[format_] | {"id", "threadId", "date", "labelIds"}
        return {key: value for key, value in message.items() if key in keys}

    def _server(self) -> MCPServer:
        server = MCPServer("gmail")

        @server.tool()
        def search_threads(query: str, view: str, pageSize: int) -> dict[str, Any]:
            """The newest message of each thread whose words are in the brackets."""
            self.calls.append(("search_threads", given(locals())))
            words = re.findall(r"\((.*)\)", query)
            found: dict[str, dict[str, Any]] = {}
            for message in sorted(self.messages, key=lambda m: str(m["date"])):
                if not words or words[0].lower() in json.dumps(message).lower():
                    found[message["threadId"]] = self._shown(message, "MINIMAL")
            return {"threads": [{"id": t, "messages": [m]} for t, m in found.items()][:pageSize]}

        @server.tool()
        def get_message(messageId: str, messageFormat: str) -> dict[str, Any]:
            """One message."""
            for message in self.messages:
                if message["id"] == messageId:
                    return self._shown(message, messageFormat)
            raise ToolError("Requested entity was not found.")

        @server.tool()
        def get_thread(threadId: str, messageFormat: str) -> dict[str, Any]:
            """Every message of a thread."""
            inside = [m for m in self.messages if m["threadId"] == threadId]
            return {"id": threadId, "messages": [self._shown(m, messageFormat) for m in inside]}

        @server.tool()
        def send_message(
            to: list[str],
            subject: str,
            body: str,
            includeSignature: bool,
            cc: list[str] | None = None,
        ) -> dict[str, Any]:
            """Send a message."""
            self.calls.append(("send_message", given(locals())))
            return {"id": "sent-1"}

        @server.tool()
        def reply(
            messageId: str,
            to: list[str],
            body: str,
            replyAll: bool,
            includeSignature: bool,
            cc: list[str] | None = None,
        ) -> dict[str, Any]:
            """Answer a message."""
            self.calls.append(("reply", given(locals())))
            return {"id": "sent-1"}

        return server

    def _api(self, request: httpx2.Request) -> httpx2.Response:
        self.asked.append(f"{request.method} {request.url.host}{request.url.path}")
        assert request.headers["authorization"] == "Bearer t"
        if isinstance(self.refusal, httpx2.HTTPError):
            raise self.refusal
        if self.refusal is not None:
            return self.refusal
        *_, mail_id, last = request.url.path.split("/")
        if last in {m["id"] for m in self.messages}:
            return httpx2.Response(200, json={"id": last, "payload": self._payload(last)})
        mail_id = request.url.path.split("/")[-3]
        data = self.files[mail_id, last.removeprefix("api-")]
        return httpx2.Response(200, json={"size": len(data), "data": _encoded(data)})

    def _payload(self, mail_id: str) -> dict[str, Any]:
        """The message as MIME: its text first, then the files, the small ones inside it."""
        (message,) = [m for m in self.messages if m["id"] == mail_id]
        parts: list[dict[str, Any]] = [{"partId": "0", "mimeType": "text/plain", "filename": ""}]
        for file in message["attachments"]:
            data = self.files[mail_id, file["partId"]]
            body: dict[str, Any] = {"size": len(data)}
            if len(data) < 20:
                body["data"] = _encoded(data)
            else:
                body["attachmentId"] = f"api-{file['partId']}"
            parts.append({"partId": file["partId"], "filename": file["filename"], "body": body})
        inner = {"partId": "", "mimeType": "multipart/related", "filename": "", "parts": parts[1:]}
        return {"mimeType": "multipart/mixed", "filename": "", "parts": [parts[0], inner]}


def _encoded(data: bytes) -> str:
    """As Gmail does: for a web address, without the filling at its end."""
    return base64.urlsafe_b64encode(data).decode().rstrip("=")
