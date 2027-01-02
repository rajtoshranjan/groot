"""Browser sign-in (OAuth) for web address servers you add."""

import argparse
import asyncio
import json
import socket
import stat
import time
from io import StringIO
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from urllib.parse import parse_qs, urlsplit

import httpx2
import pytest
from anyio import create_task_group, sleep
from mcp.server.mcpserver import MCPServer
from mcp.shared.auth import AuthorizationCodeResult, OAuthClientInformationFull, OAuthToken
from pydantic import ValidationError

from groot.bootstrap import bring_back
from groot.cli import cmd_mcp
from groot.config import Settings
from groot.core.group import Group
from groot.core.lost import Lost
from groot.core.restarts import Restarts
from groot.core.signins import SignIns
from groot.domain.permissions import PermissionLevel
from groot.errors import AuthError, ConfigError, SignInElsewhere, ToolError
from groot.tools import connect, manage, oauth
from groot.tools.connect import ClientTarget
from groot.tools.hub import ToolHub
from groot.tools.registry import ADDED_DEFAULT, Registry, ServerSpec, load_servers, save_registry
from tests.fake_network import until
from tests.homes import homes

pytestmark = pytest.mark.anyio

URL = "https://mcp.example.test/mcp"
AUTH = "https://auth.example.test"


def yours(name: str = "tracker", **fields: object) -> ServerSpec:
    entry: dict[str, object] = {
        "url": URL,
        "auth": "oauth",
        "permission": ADDED_DEFAULT,
        "untrusted_content": True,
        "added": True,
    }
    return ServerSpec(name=name, **(entry | fields))


def signed_in_as(auth_dir: Path, name: str, access: str = "access-1") -> None:
    oauth.token_path(auth_dir, name).parent.mkdir(parents=True, exist_ok=True)
    oauth.token_path(auth_dir, name).write_text(
        json.dumps({"url": URL, "tokens": {"access_token": access, "token_type": "Bearer"}})
    )


def free_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port: int = probe.getsockname()[1]
        return port


async def anyio_sleep() -> None:
    await sleep(0.02)


def mcp_args(action: str, name: str, *flags: str) -> argparse.Namespace:
    return argparse.Namespace(action=action, name=name, json=False, here="--here" in flags)


class SignInServer:
    """A web address server that signs in through the browser, and its
    sign-in service, as the MCP authorization spec describes them."""

    def __init__(self) -> None:
        self.registered = 0
        self.signed: list[str] = []

    def __call__(self, request: httpx2.Request) -> httpx2.Response:
        url = str(request.url).split("?")[0]
        if url == URL:
            bearer = request.headers.get("authorization", "")
            if bearer != "Bearer issued-token":
                return httpx2.Response(
                    401,
                    headers={
                        "WWW-Authenticate": 'Bearer resource_metadata="https://mcp.example.test/'
                        '.well-known/oauth-protected-resource"'
                    },
                )
            self.signed.append(bearer)
            return httpx2.Response(200, json={"ok": True})
        if url.endswith("/.well-known/oauth-protected-resource"):
            return httpx2.Response(200, json={"resource": URL, "authorization_servers": [AUTH]})
        if url == f"{AUTH}/.well-known/oauth-authorization-server":
            return httpx2.Response(
                200,
                json={
                    "issuer": AUTH,
                    "authorization_endpoint": f"{AUTH}/authorize",
                    "token_endpoint": f"{AUTH}/token",
                    "registration_endpoint": f"{AUTH}/register",
                    "response_types_supported": ["code"],
                    "code_challenge_methods_supported": ["S256"],
                },
            )
        if url == f"{AUTH}/register":
            self.registered += 1
            sent = json.loads(request.content)
            return httpx2.Response(201, json=sent | {"client_id": "groot-client"})
        if url == f"{AUTH}/token":
            return httpx2.Response(
                200,
                json={
                    "access_token": "issued-token",
                    "token_type": "Bearer",
                    "expires_in": 3600,
                    "refresh_token": "refresh-1",
                },
            )
        return httpx2.Response(404)


def test_your_web_address_server_may_sign_in_through_the_browser() -> None:
    # Act
    spec = yours()

    # Assert
    assert spec.auth == "oauth"


@pytest.mark.parametrize(
    ("fields", "message"),
    [
        ({"url": None, "command": "tracker-mcp"}, "auth only applies to url"),
        ({"auth": "google"}, "only Google's Drive, Docs and Sheets"),
    ],
)
def test_a_browser_sign_in_is_only_for_a_web_address_and_googles_only_for_google(
    fields: dict[str, object], message: str
) -> None:
    # Act & Assert
    with pytest.raises(ValidationError, match=message):
        yours("tracker", **fields)


async def test_tokens_are_kept_owner_only_and_signing_in_again_keeps_the_registration(
    tmp_path: Path,
) -> None:
    # Arrange
    store = oauth.TokenFile(oauth.token_path(tmp_path / "mcp-auth", "tracker"), URL)
    await store.set_client_info(
        OAuthClientInformationFull(client_id="groot-client", redirect_uris=["http://127.0.0.1/cb"])
    )
    await store.set_tokens(OAuthToken(access_token="access-1", token_type="Bearer"))

    # Act
    store.forget_tokens()

    # Assert
    path = oauth.token_path(tmp_path / "mcp-auth", "tracker")
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert await store.get_tokens() is None
    info = await store.get_client_info()
    assert info is not None and info.client_id == "groot-client"


async def test_the_whole_sign_in_registers_signs_in_and_signs_each_request(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Arrange
    service = SignInServer()
    opened: list[str] = []

    async def browser(url: str) -> None:
        opened.append(url)

    async def answer() -> AuthorizationCodeResult:
        state = parse_qs(urlsplit(opened[-1]).query)["state"][0]
        return AuthorizationCodeResult(code="code-1", state=state)

    monkeypatch.setattr(oauth, "_open_browser", browser)
    monkeypatch.setattr(oauth, "_wait_for_code", answer)
    auth = oauth.provider(yours(), tmp_path, interactive=True)

    # Act
    async with httpx2.AsyncClient(transport=httpx2.MockTransport(service), auth=auth) as http:
        response = await http.get(URL)

    # Assert
    asked = parse_qs(urlsplit(opened[0]).query)
    assert response.status_code == 200
    assert opened[0].startswith(f"{AUTH}/authorize?")
    assert asked["redirect_uri"] == [f"http://127.0.0.1:{oauth.REDIRECT_PORT}/callback"]
    assert asked["code_challenge_method"] == ["S256"]
    assert service.registered == 1
    assert service.signed == ["Bearer issued-token"]
    assert oauth.signed_in(tmp_path, yours())


async def test_without_a_sign_in_the_service_never_opens_the_browser(tmp_path: Path) -> None:
    # Arrange
    auth = oauth.provider(yours(), tmp_path)

    # Act & Assert
    async with httpx2.AsyncClient(
        transport=httpx2.MockTransport(SignInServer()), auth=auth
    ) as http:
        with pytest.raises(AuthError, match="sign in from Settings"):
            await http.get(URL)


async def test_a_server_not_signed_in_is_skipped_before_it_is_contacted(tmp_path: Path) -> None:
    # Arrange
    spec = yours(url="https://unreachable.invalid/mcp")

    # Act
    async with ToolHub.from_specs([spec], auth_dir=tmp_path) as hub:
        problems = dict(hub.problems)

    # Assert
    assert problems == {"tracker": "not signed in to tracker: sign in from Settings → MCP Servers"}


async def test_the_browser_answer_is_caught_on_the_loopback_port() -> None:
    # Arrange
    port = free_port()
    callback = f"http://127.0.0.1:{port}/callback?code=code-1&state=abc"

    async def browser() -> list[int]:
        async with httpx2.AsyncClient() as http:
            for _ in range(50):
                try:
                    favicon = await http.get(f"http://127.0.0.1:{port}/favicon.ico")
                    break
                except httpx2.ConnectError:
                    await anyio_sleep()
            done = await http.get(callback)
        return [favicon.status_code, done.status_code]

    # Act
    async with create_task_group() as group:
        statuses: list[int] = []

        async def visit() -> None:
            statuses.extend(await browser())

        group.start_soon(visit)
        result = await oauth._wait_for_code(port)

    # Assert
    assert (result.code, result.state) == ("code-1", "abc")
    assert statuses == [404, 200]


async def test_a_refused_sign_in_says_so() -> None:
    # Arrange
    port = free_port()

    async def refuse() -> None:
        async with httpx2.AsyncClient() as http:
            for _ in range(50):
                try:
                    await http.get(f"http://127.0.0.1:{port}/callback?error=access_denied")
                    return
                except httpx2.ConnectError:
                    await anyio_sleep()

    # Act & Assert
    async with create_task_group() as group:
        group.start_soon(refuse)
        with pytest.raises(AuthError, match="refused \\(access_denied\\)"):
            await oauth._wait_for_code(port)


def test_a_listing_says_whether_your_server_is_signed_in(tmp_path: Path) -> None:
    # Arrange
    registry = Registry(builtin=(), added=(yours(), yours("other")))
    signed_in_as(tmp_path, "tracker")

    # Act
    rows = manage.listing(registry, auth_dir=tmp_path)

    # Assert
    assert {row["name"]: row["signed_in"] for row in rows} == {"tracker": True, "other": False}
    assert all(row["auth"] == "oauth" for row in rows)


def test_saving_a_draft_keeps_its_browser_sign_in() -> None:
    # Arrange
    draft = manage.Draft(name="tracker", url=URL, auth="oauth")

    # Act
    registry = manage.save(Registry(builtin=(), added=()), draft)

    # Assert
    assert registry.added[0].auth == "oauth"


def test_signing_in_is_only_for_a_server_that_signs_in_through_the_browser(
    settings: Settings,
) -> None:
    # Arrange
    tokened = yours(auth=None, headers={"Authorization": "Bearer x"})
    save_registry(Registry(builtin=(), added=(tokened,)), settings.added_servers_path)

    # Act & Assert
    with pytest.raises(ConfigError, match="doesn't sign in through the browser"):
        cmd_mcp(settings, mcp_args("login", "tracker"))


def test_signing_out_forgets_the_tokens(settings: Settings) -> None:
    # Arrange
    save_registry(Registry(builtin=(), added=(yours(),)), settings.added_servers_path)
    signed_in_as(settings.mcp_auth_dir, "tracker")

    # Act
    cmd_mcp(settings, mcp_args("logout", "tracker"))

    # Assert
    assert not oauth.signed_in(settings.mcp_auth_dir, yours())


def test_removing_a_server_forgets_its_sign_in(settings: Settings) -> None:
    # Arrange
    save_registry(Registry(builtin=(), added=(yours(),)), settings.added_servers_path)
    signed_in_as(settings.mcp_auth_dir, "tracker")

    # Act
    cmd_mcp(settings, mcp_args("remove", "tracker"))

    # Assert
    assert not oauth.token_path(settings.mcp_auth_dir, "tracker").exists()


def test_your_file_keeps_that_a_server_signs_in_through_the_browser(tmp_path: Path) -> None:
    # Arrange
    path = tmp_path / "servers.toml"
    save_registry(Registry(builtin=(), added=(yours(),)), path)

    # Act
    loaded = load_servers(path, added=True)

    # Assert
    assert [spec.auth for spec in loaded] == ["oauth"]


class Tracker(SignInServer):
    """The same service with an MCP server behind it, whose tokens run out."""

    def __init__(self) -> None:
        super().__init__()
        self.good = "issued-token"
        self.refreshes = True
        # The server itself can't be reached; its sign-in service can.
        self.down = False
        self.refreshed: list[str] = []
        # Every address that was asked for anything, with the token it was given.
        self.given: list[tuple[str, str]] = []

    def __call__(self, request: httpx2.Request) -> httpx2.Response:
        url, bearer = str(request.url), request.headers.get("authorization", "")
        self.given.append((url, bearer))
        if url == f"{AUTH}/token":
            sent = parse_qs(request.content.decode())
            if sent["grant_type"] == ["refresh_token"]:
                if not self.refreshes:
                    return httpx2.Response(400, json={"error": "invalid_grant"})
                self.refreshed.append(sent["refresh_token"][0])
                self.good = f"renewed-{len(self.refreshed)}"
                return httpx2.Response(
                    200,
                    json={"access_token": self.good, "token_type": "Bearer", "expires_in": 3600},
                )
        if self.down and url == URL:
            raise httpx2.ConnectError("out of reach")
        if url != URL or bearer != f"Bearer {self.good}":
            return super().__call__(httpx2.Request("GET", url, content=request.content))
        if request.method != "POST":
            return httpx2.Response(405)
        asked = json.loads(request.content)
        if "id" not in asked:
            return httpx2.Response(202)
        results: dict[str, dict[str, Any]] = {
            "initialize": {
                "protocolVersion": "2025-06-18",
                "capabilities": {"tools": {}},
                "serverInfo": {"name": "tracker", "version": "1"},
            },
            "tools/list": {"tools": [{"name": "search", "inputSchema": {"type": "object"}}]},
            "tools/call": {"content": [{"type": "text", "text": "found it"}]},
        }
        if (result := results.get(asked["method"])) is None:
            error = {"code": -32601, "message": "Method not found"}
            return httpx2.Response(200, json={"jsonrpc": "2.0", "id": asked["id"], "error": error})
        return httpx2.Response(200, json={"jsonrpc": "2.0", "id": asked["id"], "result": result})

    def runs_out(self) -> None:
        """The token it gave is no good from now on."""
        self.good = "nobody has this"


@pytest.fixture
def tracker(monkeypatch: pytest.MonkeyPatch) -> Tracker:
    """Reached in place of every web address."""
    service = Tracker()

    def client(**options: Any) -> httpx2.AsyncClient:
        return httpx2.AsyncClient(transport=httpx2.MockTransport(service), **options)

    reached = SimpleNamespace(AsyncClient=client, Timeout=httpx2.Timeout)
    monkeypatch.setattr(connect, "httpx2", reached)
    return service


@pytest.fixture
def browser(monkeypatch: pytest.MonkeyPatch) -> dict[str, str]:
    """The user's browser: what it comes back with, a code unless a test says otherwise."""
    answer = {"code": "code-1"}
    opened: list[str] = []

    async def visit(url: str) -> None:
        opened.append(url)

    async def come_back() -> AuthorizationCodeResult:
        if "error" in answer:
            raise AuthError(f"the sign-in was refused ({answer['error']})")
        state = parse_qs(urlsplit(opened[-1]).query)["state"][0]
        return AuthorizationCodeResult(code=answer["code"], state=state)

    monkeypatch.setattr(oauth, "_open_browser", visit)
    monkeypatch.setattr(oauth, "_wait_for_code", come_back)
    return answer


def expire(auth_dir: Path) -> None:
    path = oauth.token_path(auth_dir, "tracker")
    kept = json.loads(path.read_text())
    path.write_text(json.dumps(kept | {"expires_at": time.time() - 60}))


async def search(hub: ToolHub, name: str = "tracker__search") -> str:
    tool = hub.get(name)
    assert tool is not None
    return (await hub.call(tool, {})).content


@pytest.mark.usefixtures("browser")
async def test_signing_in_from_start_to_finish(tmp_path: Path, tracker: Tracker) -> None:
    # Act
    tools = await oauth.sign_in(yours(), tmp_path)

    # Assert
    assert tools == 1
    assert oauth.signed_in(tmp_path, yours())
    assert tracker.registered == 1


@pytest.mark.usefixtures("tracker")
async def test_refusing_the_sign_in_in_the_browser_says_so(
    tmp_path: Path, browser: dict[str, str]
) -> None:
    # Arrange
    browser["error"] = "access_denied"

    # Act & Assert
    with pytest.raises(AuthError, match=r"refused \(access_denied\)"):
        await oauth.sign_in(yours(), tmp_path)


@pytest.mark.usefixtures("browser")
async def test_a_sign_in_that_breaks_off_says_why(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, tracker: Tracker
) -> None:
    # Arrange
    monkeypatch.setattr(tracker, "good", "never the one it gives")

    # Act & Assert
    with pytest.raises(AuthError, match="could not sign in to tracker"):
        await oauth.sign_in(yours(), tmp_path)


@pytest.mark.usefixtures("browser")
async def test_a_token_that_ran_out_since_the_sign_in_is_renewed_where_it_came_from(
    tmp_path: Path, tracker: Tracker
) -> None:
    # Arrange
    await oauth.sign_in(yours(), tmp_path)
    expire(tmp_path)
    tracker.runs_out()

    # Act
    async with ToolHub.from_specs([yours()], auth_dir=tmp_path) as hub:
        found = await search(hub)

    # Assert
    assert (found, hub.problems) == ("found it", {})
    assert tracker.refreshed == ["refresh-1"]
    kept = json.loads(oauth.token_path(tmp_path, "tracker").read_text())
    assert kept["tokens"]["access_token"] == "renewed-1"
    assert kept["tokens"]["refresh_token"] == "refresh-1"
    assert kept["expires_at"] > time.time() + 3000


@pytest.mark.usefixtures("browser")
async def test_a_token_that_runs_out_while_groot_runs_is_renewed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, tracker: Tracker
) -> None:
    # Arrange
    await oauth.sign_in(yours(), tmp_path)
    clock = time.time

    # Act
    async with ToolHub.from_specs([yours()], auth_dir=tmp_path) as hub:
        before = await search(hub)
        tracker.runs_out()
        monkeypatch.setattr(time, "time", lambda: clock() + 4000)
        after = await search(hub)

    # Assert
    assert (before, after) == ("found it", "found it")
    assert tracker.refreshed == ["refresh-1"]


@pytest.mark.usefixtures("browser")
async def test_a_sign_in_that_ends_meanwhile_costs_only_that_server(
    tmp_path: Path, tracker: Tracker
) -> None:
    # Arrange
    await oauth.sign_in(yours(), tmp_path)
    notes = MCPServer("notes")
    notes.add_tool(lambda: "a note", name="read", description="Read.")
    own = ServerSpec(name="notes", command="x", permission=PermissionLevel.READ)
    others = yours("others", url=None, command="x", auth=None)
    servers: list[tuple[ServerSpec, ClientTarget]] = [
        (own, notes),
        (others, notes),
        (yours(), URL),
    ]

    # Act
    async with ToolHub(servers, auth_dir=tmp_path) as hub:
        tracker.runs_out()
        with pytest.raises(ToolError, match="not signed in to tracker"):
            await search(hub)
        rest = [await search(hub, "notes__read"), await search(hub, "others__read")]
        tracker.good = "issued-token"
        again = await search(hub)

    # Assert
    assert rest == ["a note", "a note"]
    assert again == "found it"


@pytest.mark.usefixtures("browser")
async def test_a_refresh_that_is_refused_asks_for_a_new_sign_in(
    tmp_path: Path, tracker: Tracker
) -> None:
    # Arrange
    await oauth.sign_in(yours(), tmp_path)
    expire(tmp_path)
    tracker.runs_out()
    tracker.refreshes = False

    # Act
    async with ToolHub.from_specs([yours()], auth_dir=tmp_path) as hub:
        problems, tools = dict(hub.problems), hub.specs()

    # Assert
    assert "sign in from Settings" in problems["tracker"]
    assert tools == []


@pytest.mark.usefixtures("browser")
async def test_another_address_never_gets_the_old_ones_token(
    tmp_path: Path, tracker: Tracker
) -> None:
    # Arrange
    await oauth.sign_in(yours(), tmp_path)
    tracker.given.clear()
    moved = yours(url="https://elsewhere.example.test/mcp")

    # Act
    async with ToolHub.from_specs([moved], auth_dir=tmp_path) as hub:
        problems = dict(hub.problems)

    # Assert
    assert "not signed in to tracker" in problems["tracker"]
    assert tracker.given == []
    assert not oauth.signed_in(tmp_path, moved)


@pytest.mark.parametrize(
    ("change", "kept"),
    [
        ({}, True),
        ({"url": "https://elsewhere.example.test/mcp"}, False),
        ({"auth": None}, False),
    ],
)
def test_saving_a_server_with_another_address_forgets_its_sign_in(
    settings: Settings, monkeypatch: pytest.MonkeyPatch, change: dict[str, object], kept: bool
) -> None:
    # Arrange
    save_registry(Registry(builtin=(), added=(yours(),)), settings.added_servers_path)
    signed_in_as(settings.mcp_auth_dir, "tracker")
    draft = {"name": "tracker", "url": URL, "auth": "oauth"} | change
    monkeypatch.setattr("sys.stdin", StringIO(json.dumps(draft)))

    # Act
    cmd_mcp(settings, mcp_args("save", "tracker"))

    # Assert
    assert oauth.token_path(settings.mcp_auth_dir, "tracker").exists() is kept


class Elsewhere:
    """Another device that renews the sign-in: its tokens arrive as a file."""

    def __init__(self, auth_dir: Path) -> None:
        self.asked: list[str] = []
        self._auth_dir = auth_dir

    def renews(self, kind: str, how: object) -> None:
        return None

    def certain(self) -> bool:
        return True

    async def renewed_elsewhere(self, kind: str) -> bool:
        self.asked.append(kind)
        path = oauth.token_path(self._auth_dir, "tracker")
        data = json.loads(path.read_text())
        data["tokens"]["access_token"] = "access-2"
        data["expires_at"] = time.time() + 3600
        path.write_text(json.dumps(data))
        return True


async def test_a_shared_sign_in_is_renewed_by_the_device_that_does_so(tmp_path: Path) -> None:
    # Arrange
    due = {
        "url": URL,
        "tokens": {"access_token": "access-1", "refresh_token": "once", "token_type": "Bearer"},
        "client_info": {"client_id": "groot", "redirect_uris": ["http://127.0.0.1:1/callback"]},
        "expires_at": time.time() - 10,
    }
    path = oauth.token_path(tmp_path, "tracker")
    path.write_text(json.dumps(due))
    renewals = Elsewhere(tmp_path)
    signer = oauth.shared(yours(), tmp_path, renewals)
    seen: list[str] = []

    def server(request: httpx2.Request) -> httpx2.Response:
        seen.append(f"{request.url.host} {request.headers.get('authorization')}")
        return httpx2.Response(200)

    # Act
    async with httpx2.AsyncClient(transport=httpx2.MockTransport(server)) as http:
        for _ in range(2):
            await http.get(URL, auth=signer)

    # Assert
    assert renewals.asked == ["mcp tracker"]
    assert seen == ["mcp.example.test Bearer access-2"] * 2


def borrowing(settings: Settings) -> Settings:
    """A device that can't renew what it shares with others, as a phone."""
    settings.shared_settings_path.touch()
    return settings.model_copy(update={"can_be_master": False})


def own(settings: Settings) -> Path:
    return oauth.own_dir(settings.mcp_auth_dir)


async def test_a_device_uses_the_sign_in_it_has_to_itself(tmp_path: Path, tracker: Tracker) -> None:
    # Arrange
    signed_in_as(tmp_path, "tracker", "shared")
    signed_in_as(oauth.own_dir(tmp_path), "tracker", "its-own")
    tracker.good = "its-own"
    renewals = Elsewhere(tmp_path)

    # Act
    async with ToolHub.from_specs([yours()], auth_dir=tmp_path, renewals=renewals) as hub:
        found = await search(hub)

    # Assert
    assert found == "found it"
    assert set(tracker.given) == {(URL, "Bearer its-own")}


async def test_one_for_an_address_the_server_no_longer_has_is_not_used(tmp_path: Path) -> None:
    # Arrange
    signed_in_as(tmp_path, "tracker")
    moved = yours(url="https://elsewhere.example.test/mcp")
    signed_in_as(oauth.own_dir(tmp_path), "tracker")

    # Act
    used = oauth.used_dir(tmp_path, moved)

    # Assert
    assert used == tmp_path


@pytest.mark.usefixtures("browser")
@pytest.mark.parametrize("flags", [[], ["--here"]])
def test_signing_in_where_it_cannot_be_renewed_keeps_it_there(
    settings: Settings, tracker: Tracker, flags: list[str]
) -> None:
    # Arrange
    there = borrowing(settings) if not flags else settings
    save_registry(Registry(builtin=(), added=(yours(),)), settings.added_servers_path)

    # Act
    cmd_mcp(there, mcp_args("login", "tracker", *flags))

    # Assert
    assert tracker.registered == 1
    assert oauth.signed_in(own(settings), yours())
    assert not oauth.signed_in(settings.mcp_auth_dir, yours())


@pytest.mark.parametrize(("flags", "shared_stays"), [([], False), (["--here"], True)])
def test_signing_out_here_leaves_the_others_signed_in(
    settings: Settings, flags: list[str], shared_stays: bool
) -> None:
    # Arrange
    save_registry(Registry(builtin=(), added=(yours(),)), settings.added_servers_path)
    signed_in_as(settings.mcp_auth_dir, "tracker")

    # Act
    cmd_mcp(settings, mcp_args("logout", "tracker", *flags))

    # Assert
    assert oauth.signed_in(settings.mcp_auth_dir, yours()) is shared_stays


@pytest.mark.parametrize("has_its_own", [False, True])
def test_a_sign_in_that_others_renew_is_listed_as_theirs(
    settings: Settings, has_its_own: bool
) -> None:
    # Arrange
    registry = Registry(builtin=(), added=(yours(), yours("plain", auth=None)))
    signed_in_as(settings.mcp_auth_dir, "tracker")
    if has_its_own:
        signed_in_as(own(settings), "tracker")

    # Act
    rows = manage.listing(registry, auth_dir=settings.mcp_auth_dir, borrows=True)

    # Assert
    assert [row["signed_in"] for row in rows] == [True, None]
    assert [bool(row["borrowed"]) for row in rows] == [not has_its_own, False]


def test_a_removed_server_leaves_no_sign_in_of_either_kind(settings: Settings) -> None:
    # Arrange
    save_registry(Registry(builtin=(), added=(yours(),)), settings.added_servers_path)
    for folder in (settings.mcp_auth_dir, own(settings)):
        signed_in_as(folder, "tracker")

    # Act
    cmd_mcp(settings, mcp_args("remove", "tracker"))

    # Assert
    assert not oauth.signed_in(settings.mcp_auth_dir, yours())
    assert not oauth.signed_in(own(settings), yours())


def test_one_removed_on_another_device_leaves_none_here(settings: Settings) -> None:
    # Arrange
    for name in ("tracker", "kept"):
        signed_in_as(own(settings), name)

    # Act
    oauth.forget_others(settings.mcp_auth_dir, {"kept"})

    # Assert
    assert [path.stem for path in own(settings).glob("*")] == ["kept"]


class Renews:
    """The device that renews for all: it notes what it can renew, and how."""

    def __init__(self) -> None:
        self.how: dict[str, Any] = {}

    def renews(self, kind: str, how: Any) -> None:
        self.how[kind] = how

    def certain(self) -> bool:
        return True

    async def renewed_elsewhere(self, kind: str) -> bool:
        return False


@pytest.mark.usefixtures("browser")
async def test_a_server_that_runs_on_another_device_only_is_renewed_for_it(
    tmp_path: Path, tracker: Tracker
) -> None:
    # Arrange
    await oauth.sign_in(yours(), tmp_path)
    expire(tmp_path)
    renewals = Renews()
    there = yours(only_on="laptop")

    # Act
    async with ToolHub.from_specs(
        [there], auth_dir=tmp_path, renewals=renewals, here="desktop"
    ) as hub:
        await renewals.how["mcp tracker"]()

    # Assert
    assert hub.specs() == []
    assert tracker.refreshed == ["refresh-1"]


@pytest.mark.usefixtures("browser")
async def test_a_sign_in_is_renewed_though_the_server_is_out_of_reach(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, tracker: Tracker
) -> None:
    # Arrange
    await oauth.sign_in(yours(), tmp_path)
    expire(tmp_path)
    tracker.down = True
    signer = oauth.shared(yours(), tmp_path, Renews())

    # Act
    await signer.use()

    # Assert
    assert tracker.refreshed == ["refresh-1"]


class Refused(Renews):
    """Another device renews it, and is off."""

    async def renewed_elsewhere(self, kind: str) -> bool:
        raise SignInElsewhere("pc renews the sign-in, and can't be reached now.")


@pytest.mark.usefixtures("browser", "tracker")
async def test_a_server_skipped_for_a_sign_in_others_renew_is_remembered(tmp_path: Path) -> None:
    # Arrange
    await oauth.sign_in(yours(), tmp_path)
    expire(tmp_path)
    servers = [yours(), yours("signed_out")]

    # Act
    async with ToolHub.from_specs(servers, auth_dir=tmp_path, renewals=Refused()) as hub:
        problems = dict(hub.problems)

    # Assert
    assert [server.name for server in hub.signs_in_later] == ["tracker"]
    assert problems["tracker"].endswith("from Settings → MCP Servers")
    assert "not signed in" in problems["signed_out"]


async def nothing_lost() -> Lost:
    return Lost()


@pytest.mark.usefixtures("browser")
@pytest.mark.parametrize("phone_is_off", [False, True])
async def test_a_master_gets_its_servers_back_once_it_knows_that_it_still_is(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, tracker: Tracker, phone_is_off: bool
) -> None:
    monkeypatch.setattr("groot.core.signins.LOOK_EVERY", 0.005)
    async with homes(tmp_path, "mac", "phone", never_lead={"phone"}) as (mac, phone):
        # Arrange: it starts with an access that ran out, before it has asked the phone.
        await until(mac.master.leads)
        await mac.master.close()
        auth_dir, restarted = mac.settings.mcp_auth_dir, asyncio.Event()
        await oauth.sign_in(yours(), auth_dir)
        expire(auth_dir)
        if phone_is_off:
            await phone.go_away()
            mac.network.later(hours=8)
        master = mac.new_master()
        sign_ins = SignIns(mac.devices, master, share=mac.sync.take_in, fetch=mac.sync.fetch)
        restarts = Restarts(sleep=lambda _: asyncio.sleep(0))
        restarts.how = restarted.set
        group = Group(
            mac.devices,
            mac.sync,
            master,
            sign_ins,
            restarts,
            end_sign_ins=nothing_lost,
            borrowed=str,
        )

        # Act
        async with ToolHub.from_specs([yours()], auth_dir=auth_dir, renewals=sign_ins) as hub:
            at_first = hub.specs()
            back = asyncio.create_task(bring_back(hub, group))
            await master.start()
            while not restarted.is_set():
                mac.network.later(seconds=5)
                await asyncio.sleep(0.01)
            await back
        async with ToolHub.from_specs([yours()], auth_dir=auth_dir, renewals=sign_ins) as hub:
            afterwards = [tool.name for tool in hub.specs()]
        await restarts.close()
        await master.close()

        # Assert
        assert at_first == []
        assert afterwards == ["tracker__search"]
        assert tracker.refreshed == ["refresh-1"]
