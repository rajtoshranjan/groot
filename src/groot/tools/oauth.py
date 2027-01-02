"""Browser sign-in (OAuth) for a web address server you added.

`groot mcp login NAME`, which Settings → MCP Servers runs from its Sign in
button, opens the browser at the server's own sign-in page, catches the answer
on a loopback port and keeps the tokens owner-only in `mcp-auth/NAME.json`
under the data folder. Every later connection uses them, refreshing them when
they expire; a server not signed in is skipped with a note saying so, without
being contacted. The MCP SDK does the protocol (discovery, registering Groot as
a client, PKCE, refresh); this module only stores, opens and listens. Tokens
are never listed or logged.

Those files are the same on all of the user's devices, and one device renews them. A device
may have a sign-in to itself instead, in a folder beside them that no other device gets: a
phone does, since it can't renew the shared ones.
"""

import asyncio
import json
import time
import webbrowser
from collections.abc import AsyncGenerator, Awaitable, Callable, Collection
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlsplit

import httpx2
from mcp.client.auth import OAuthClientProvider
from mcp.client.auth.oauth2 import OAuthContext
from mcp.shared.auth import (
    AuthorizationCodeResult,
    OAuthClientInformationFull,
    OAuthClientMetadata,
    OAuthMetadata,
    OAuthToken,
    ProtectedResourceMetadata,
)
from pydantic import AnyUrl

from groot import callback
from groot.domain.signins import Renewals
from groot.errors import AuthError, ConfigError, SignInElsewhere
from groot.storage.files import exclusively, write_private
from groot.tools.connect import open_client, reason, root_cause
from groot.tools.registry import ServerSpec

CALLBACK_HOST = "127.0.0.1"
REDIRECT_PORT = 8767
CALLBACK_PATH = "/callback"
# How long the browser sign-in may take before it is given up.
SIGN_IN_SECONDS = 300.0
# Under the folder of those the devices share: what this device has to itself.
OWN = "this-device"
LOGIN_AT = "from Settings → MCP Servers"


def own_dir(auth_dir: Path) -> Path:
    return auth_dir / OWN


def used_dir(auth_dir: Path, spec: ServerSpec) -> Path:
    """Where the sign-in to the server is that this device uses: its own, or the shared one."""
    own = own_dir(auth_dir)
    return own if signed_in(own, spec) else auth_dir


def login_dir(auth_dir: Path, spec: ServerSpec, *, here: bool) -> Path:
    """Where signing in keeps what it gets; `here`: for this device alone."""
    return own_dir(auth_dir) if here else used_dir(auth_dir, spec)


def forget(auth_dir: Path, name: str) -> None:
    """Every sign-in to the server on this device."""
    for folder in (auth_dir, own_dir(auth_dir)):
        sign_out(folder, name)


def forget_others(auth_dir: Path, names: Collection[str]) -> None:
    """Drops what this device has to itself for servers that are gone: they may have been
    removed on another device."""
    for path in own_dir(auth_dir).glob("*.json"):
        if path.stem not in names:
            path.unlink(missing_ok=True)


def token_path(auth_dir: Path, name: str) -> Path:
    return auth_dir / f"{name}.json"


def renewed_as(name: str) -> str:
    """What the sign-in to a server is called among those the user's devices share."""
    return f"mcp {name}"


def signed_in(auth_dir: Path, spec: ServerSpec) -> bool:
    """Whether there is a sign-in to the server at the address it has now."""
    return spec.url is not None and _stored(auth_dir, spec.name, spec.url).signed_in


def sign_out(auth_dir: Path, name: str) -> bool:
    """Forgets the server's tokens and registration. Whether there were any."""
    path = token_path(auth_dir, name)
    existed = path.exists()
    path.unlink(missing_ok=True)
    return existed


def end_everywhere(auth_dir: Path, spec: ServerSpec) -> None:
    """Has the server's sign-in service end the sign-in, then forgets it: a lost device has
    it too. Raises AuthError when the service offers no way to."""
    data = _read(token_path(auth_dir, spec.name))
    endpoint = (data.get("service") or {}).get("revocation_endpoint")
    tokens, client = data.get("tokens") or {}, data.get("client_info") or {}
    if not endpoint:
        raise AuthError(f"{spec.name} has no way to end a sign-in from here")
    given = {
        "token": tokens.get("refresh_token") or tokens.get("access_token", ""),
        "client_id": client.get("client_id", ""),
        "client_secret": client.get("client_secret", ""),
    }
    response = httpx2.post(str(endpoint), data={k: v for k, v in given.items() if v})
    if not response.is_success:
        raise AuthError(f"{spec.name} didn't end the sign-in ({response.status_code})")
    sign_out(auth_dir, spec.name)


class TokenFile:
    """The SDK's token storage, in one owner-only file per server.

    What it holds was given for one address, kept with it: a server whose address
    has changed has no sign-in, so another host never gets the old one's tokens.
    """

    def __init__(self, path: Path, url: str) -> None:
        self._path = path
        self._url = url

    @property
    def signed_in(self) -> bool:
        return "tokens" in self._data()

    async def get_tokens(self) -> OAuthToken | None:
        tokens = self._data().get("tokens")
        return OAuthToken.model_validate(tokens) if tokens else None

    async def set_tokens(self, tokens: OAuthToken) -> None:
        ends = None if tokens.expires_in is None else time.time() + tokens.expires_in
        self._update(
            tokens=tokens.model_dump(mode="json", exclude_none=True),
            expires_at=ends,
        )

    async def get_client_info(self) -> OAuthClientInformationFull | None:
        info = self._data().get("client_info")
        return OAuthClientInformationFull.model_validate(info) if info else None

    async def set_client_info(self, client_info: OAuthClientInformationFull) -> None:
        self._update(client_info=client_info.model_dump(mode="json", exclude_none=True))

    def forget_tokens(self) -> None:
        """Keeps the registration, so signing in again needs no new one."""
        data = self._data()
        data.pop("expires_at", None)
        if data.pop("tokens", None) is not None:
            _write(self._path, data)

    def remember_service(self, context: OAuthContext) -> None:
        """Where the sign-in was done: tokens are refreshed there, not at the server."""
        self._update(
            **{
                key: found.model_dump(mode="json", exclude_none=True) if found else None
                for key, found in (
                    ("resource", context.protected_resource_metadata),
                    ("service", context.oauth_metadata),
                )
            }
        )

    def restore(self, context: OAuthContext) -> None:
        """Gives the SDK what it keeps only in memory: when the token runs out, without
        which it takes any for valid, and where to refresh it."""
        data = self._data()
        context.token_expiry_time = data.get("expires_at")
        if resource := data.get("resource"):
            found = ProtectedResourceMetadata.model_validate(resource)
            context.protected_resource_metadata = found
            if found.authorization_servers:
                context.auth_server_url = str(found.authorization_servers[0])
        if service := data.get("service"):
            context.oauth_metadata = OAuthMetadata.model_validate(service)

    def _data(self) -> dict[str, Any]:
        data = _read(self._path)
        return data if data.get("url") == self._url else {}

    def _update(self, **values: object) -> None:
        _write(self._path, self._data() | {"url": self._url} | values)


def _stored(auth_dir: Path, name: str, url: str) -> TokenFile:
    return TokenFile(token_path(auth_dir, name), url)


def provider(spec: ServerSpec, auth_dir: Path, *, interactive: bool = False) -> OAuthClientProvider:
    """Signs every request to the server with its tokens, refreshed when due.

    Only `interactive` (the sign-in itself) may open the browser: anywhere
    else, a server that needs a new sign-in fails with a note saying where.
    """
    if spec.url is None or spec.auth != "oauth":
        raise ConfigError(f"{spec.name!r} doesn't sign in through the browser")
    redirect: Callable[[str], Awaitable[None]]
    callback: Callable[[], Awaitable[AuthorizationCodeResult]]
    if interactive:
        redirect, callback = _open_browser, _wait_for_code
    else:
        redirect, callback = _needs_sign_in(spec.name), _never
    stored = _stored(auth_dir, spec.name, spec.url)
    signer = OAuthClientProvider(
        server_url=spec.url,
        client_metadata=OAuthClientMetadata(
            client_name="Groot",
            redirect_uris=[AnyUrl(f"http://{CALLBACK_HOST}:{REDIRECT_PORT}{CALLBACK_PATH}")],
            grant_types=["authorization_code", "refresh_token"],
            response_types=["code"],
            token_endpoint_auth_method="none",
        ),
        storage=stored,
        redirect_handler=redirect,
        callback_handler=callback,
    )
    stored.restore(signer.context)
    return signer


def shared(spec: ServerSpec, auth_dir: Path, renewals: Renewals) -> "SharedSignIn":
    """Signs with tokens that the user's other devices may use too."""
    signer = SharedSignIn(spec, auth_dir, renewals)
    renewals.renews(signer.kind, signer.use)
    return signer


class SharedSignIn(httpx2.Auth):
    """A server's sign-in that one of the user's devices renews for all of them. When that
    is this one, or there is no other, the SDK does it as ever."""

    requires_response_body = OAuthClientProvider.requires_response_body

    def __init__(self, spec: ServerSpec, auth_dir: Path, renewals: Renewals) -> None:
        self.kind = renewed_as(spec.name)
        self._spec = spec
        self._path = token_path(auth_dir, spec.name)
        self._stored = _stored(auth_dir, spec.name, spec.url or "")
        self._signer = provider(spec, auth_dir)
        self._renewals = renewals
        # Nothing yet: the first request reads it, before the SDK would renew by itself.
        self._read: int | None = None
        self._turn = asyncio.Lock()

    async def use(self) -> None:
        """Asks the server for its tools, which renews the sign-in when it is due. What counts
        is the sign-in: the server may be one that only another device reaches."""
        url, headers = self._spec.url or "", self._spec.headers
        try:
            async with open_client(url, headers=headers, auth=self) as http:
                await http.list_tools()
        except Exception as exc:
            if not self._signer.context.is_token_valid():
                raise AuthError(reason(exc)) from exc

    async def async_auth_flow(
        self, request: httpx2.Request
    ) -> AsyncGenerator[httpx2.Request, httpx2.Response]:
        async with self._turn:
            await self._get_ready()
        flow = self._signer.async_auth_flow(request)
        try:
            asks = await anext(flow)
            while True:
                answer = yield asks
                asks = await flow.asend(answer)
        except StopAsyncIteration:
            return
        finally:
            await flow.aclose()

    async def _get_ready(self) -> None:
        await self._reread()
        context = self._signer.context
        due = not context.is_token_valid() and context.can_refresh_token()
        try:
            renewed = due and await self._renewals.renewed_elsewhere(self.kind)
        except SignInElsewhere as exc:
            raise SignInElsewhere(f"{exc} {LOGIN_AT}") from None
        if renewed:
            await self._reread()
            # Never renewed here, even when the two devices' clocks differ.
            context.token_expiry_time = None

    async def _reread(self) -> None:
        """Takes up what another device, or another sign-in, has written since."""
        changed = _changed_at(self._path)
        if changed != self._read:
            context = self._signer.context
            context.current_tokens = await self._stored.get_tokens()
            context.client_info = await self._stored.get_client_info()
            self._stored.restore(context)
            self._read = changed


def _changed_at(path: Path) -> int:
    try:
        return path.stat().st_mtime_ns
    except FileNotFoundError:
        return 0


async def sign_in(spec: ServerSpec, auth_dir: Path) -> int:
    """Signs in through the browser, then lists the server's tools as a check.
    Signing in again always asks the browser. Returns how many tools it offers."""
    if spec.url is None or spec.auth != "oauth":
        raise ConfigError(f"{spec.name!r} doesn't sign in through the browser")
    stored = _stored(auth_dir, spec.name, spec.url)
    stored.forget_tokens()
    auth = provider(spec, auth_dir, interactive=True)
    try:
        async with asyncio.timeout(SIGN_IN_SECONDS):
            async with open_client(spec.url, headers=spec.headers, auth=auth) as client:
                listed = await client.list_tools()
    except TimeoutError:
        raise AuthError(f"the sign-in to {spec.name} took too long; try again") from None
    except Exception as exc:
        # The SDK signs in inside its own tasks, so what went wrong comes in a group.
        if isinstance(cause := root_cause(exc), AuthError):
            raise cause from None
        raise AuthError(f"could not sign in to {spec.name}: {reason(exc)}") from exc
    if not stored.signed_in:
        raise AuthError(f"{spec.name} answered without asking you to sign in")
    stored.remember_service(auth.context)
    return len(listed.tools)


async def _open_browser(url: str) -> None:
    print(f"Opening your browser to sign in. If it doesn't open, visit:\n{url}\n", flush=True)
    webbrowser.open(url)


async def _wait_for_code(port: int = REDIRECT_PORT) -> AuthorizationCodeResult:
    """The browser's answer, caught on the loopback port. Other requests (a
    favicon) are turned away and waited past."""
    answer: asyncio.Future[dict[str, str]] = asyncio.get_running_loop().create_future()

    async def handle(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        try:
            line = (await reader.readline()).decode(errors="replace").split()
            while (await reader.readline()).strip():
                pass
            target = urlsplit(line[1]) if len(line) > 1 and line[0] == "GET" else None
            ours = target is not None and target.path == CALLBACK_PATH
            body = b"Groot: you can close this tab." if ours else b"Not found."
            status = b"200 OK" if ours else b"404 Not Found"
            writer.write(
                b"HTTP/1.1 " + status + b"\r\nContent-Type: text/plain; charset=utf-8\r\n"
                b"Content-Length: "
                + str(len(body)).encode()
                + b"\r\nConnection: close\r\n\r\n"
                + body
            )
            await writer.drain()
            if ours and target is not None and not answer.done():
                answer.set_result({k: v[0] for k, v in parse_qs(target.query).items()})
        finally:
            writer.close()

    try:
        server = await asyncio.start_server(handle, CALLBACK_HOST, port)
    except OSError:
        raise AuthError(
            f"port {port} is in use, so the sign-in can't finish; free it and try again"
        ) from None
    async with server:
        while not (await asyncio.wait({answer}, timeout=callback.LOOK_SECONDS))[0]:
            callback.check()
        received = answer.result()
    if "error" in received:
        raise AuthError(f"the sign-in was refused ({received['error']})")
    if "code" not in received:
        raise AuthError("the sign-in came back without a code")
    return AuthorizationCodeResult(
        code=received["code"], state=received.get("state"), iss=received.get("iss")
    )


def _needs_sign_in(name: str) -> Callable[[str], Awaitable[None]]:
    async def refuse(_: str) -> None:
        raise AuthError(f"not signed in to {name}: sign in {LOGIN_AT}")

    return refuse


async def _never() -> AuthorizationCodeResult:
    raise AuthError(f"a browser sign-in happens only {LOGIN_AT}")


def _read(path: Path) -> dict[str, Any]:
    try:
        data: dict[str, Any] = json.loads(path.read_text())
    except (FileNotFoundError, json.JSONDecodeError):
        return {}
    return data


def _write(path: Path, data: dict[str, Any]) -> None:
    """Owner-only from the first byte, replacing the file in one step."""
    with exclusively(path.parent):
        write_private(path, json.dumps(data))
