"""Sign in with ChatGPT: lets Groot use the user's ChatGPT plan instead of an API key.

OpenAI's flow for open-source, locally hosted apps
(https://developers.openai.com/siwc/token-sharing-open-source): a one-time
loopback sign-in in the browser registers Groot on the user's account and
returns an issued client id; after that the access token (one hour) is renewed
silently from a rotating refresh token (30 days, renewed on every refresh).

The tokens live in one owner-only file read by the ChatGPT adapter alone. They
are never put in the environment, so no MCP server ever receives them.
"""

import asyncio
import base64
import hashlib
import json
import secrets
import time
import uuid
import webbrowser
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import quote, urlencode

import httpx2

from groot.callback import wait_for_callback
from groot.config import Settings
from groot.domain.signins import Renewals
from groot.errors import AuthError, SignInElsewhere
from groot.machine import or_run
from groot.storage.files import exclusively, write_private

ISSUER = "https://auth.openai.com"
AUTHORIZE_URL = f"{ISSUER}/api/accounts/authorize"
TOKEN_URL = f"{ISSUER}/api/accounts/oauth/token"
DISCOVERY_URL = f"{ISSUER}/.well-known/openid-configuration"
# The API the tokens are for, sent as `resource` on every grant.
RESOURCE = "https://api.openai.com/v1"
# Identity, a refresh token, and permission to use the user's plan.
PLAN_SCOPE = "chatgpt.tokens.use.direct"
SCOPES = ("openid", "profile", "email", "offline_access", "resource.invoke", PLAN_SCOPE)
# Asks OpenAI to register this app on first sign-in; never saved or used after.
DYNAMIC_CLIENT = "dynamic_agent_client"
AGENT_NAME = "Groot"
# OpenAI requires the literal loopback address; only the port may vary.
CALLBACK_HOST = "127.0.0.1"
CALLBACK_PATH = "/auth/callback"
REDIRECT_PORT = 1455
# Refresh this long before the access token actually expires.
EXPIRY_MARGIN_SECONDS = 120
# When it can't be renewed now, it is used for as long as it has this much left.
STILL_GOOD_SECONDS = 15
# Refresh errors after which only a new sign-in helps.
SIGNED_OUT_ERRORS = frozenset(
    {
        "invalid_grant",
        "invalid_refresh_token",
        "token_expired",
        "refresh_token_expired",
        "refresh_token_invalidated",
        "refresh_token_reused",
    }
)
LOGIN_AT = "under Settings → Model"
LOGIN_HINT = f"sign in {LOGIN_AT}" + or_run("chatgpt-login")
# What the user's devices call this sign-in among them.
SIGN_IN = "chatgpt"


@dataclass(frozen=True)
class SignIn:
    """One sign-in attempt: what goes in the browser and what must come back."""

    url: str
    state: str
    nonce: str
    verifier: str
    redirect_uri: str
    client_id: str | None  # the saved issued id, or None for a first registration


@dataclass(frozen=True)
class SignedIn:
    email: str
    client_id: str


def start_sign_in(path: Path, *, port: int = REDIRECT_PORT) -> SignIn:
    """Build the authorization request. A first sign-in registers Groot; later
    ones reuse the issued client id saved in `path`."""
    data = _read(path)
    host_id = data.get("host_id") or f"urn:uuid:{uuid.uuid4()}"
    if "host_id" not in data:
        # Stable per machine: the same id on every sign-in.
        _write(path, data | {"host_id": host_id})
    client_id: str | None = data.get("client_id")
    verifier = secrets.token_urlsafe(64)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest())
    state, nonce = secrets.token_urlsafe(24), secrets.token_urlsafe(24)
    redirect_uri = f"http://{CALLBACK_HOST}:{port}{CALLBACK_PATH}"
    params = {
        "client_id": client_id or DYNAMIC_CLIENT,
        "ext_agent_host_id": host_id,
        "response_type": "code",
        "redirect_uri": redirect_uri,
        "scope": " ".join(SCOPES),
        "resource": RESOURCE,
        "state": state,
        "nonce": nonce,
        "code_challenge_method": "S256",
        "code_challenge": challenge.rstrip(b"=").decode(),
    }
    if client_id is None:
        params["agent_name_hint"] = AGENT_NAME
    elif "id_token" in data:
        params["id_token_hint"] = data["id_token"]
    url = f"{AUTHORIZE_URL}?{urlencode(params, quote_via=quote)}"
    return SignIn(url, state, nonce, verifier, redirect_uri, client_id)


def issued_client_id(sign_in: SignIn, callback: dict[str, str]) -> str:
    """Check the browser's callback and return the client id to use from now on."""
    if callback.get("state") != sign_in.state:
        raise AuthError("ChatGPT sign-in returned an unexpected state; try again")
    if "error" in callback:
        raise AuthError(f"ChatGPT sign-in was not completed: {callback['error']}")
    if "code" not in callback:
        raise AuthError("ChatGPT sign-in returned no authorization code")
    returned = callback.get("client_id")
    if sign_in.client_id is not None:
        if returned not in (None, sign_in.client_id):
            raise AuthError("ChatGPT sign-in returned a different app id than the saved one")
        return sign_in.client_id
    if not returned or returned == DYNAMIC_CLIENT:
        raise AuthError("ChatGPT sign-in did not register Groot; try again")
    return returned


def login(path: Path, *, port: int = REDIRECT_PORT) -> SignedIn:
    """Open the browser to sign in with ChatGPT and store the tokens."""
    sign_in = start_sign_in(path, port=port)
    print(
        f"Opening your browser to sign in with ChatGPT. If it doesn't open, visit:\n{sign_in.url}\n"
    )
    webbrowser.open(sign_in.url)
    callback = wait_for_callback(port, CALLBACK_PATH)
    client_id = issued_client_id(sign_in, callback)
    response = httpx2.post(
        TOKEN_URL,
        data={
            "grant_type": "authorization_code",
            "client_id": client_id,
            "code": callback["code"],
            "code_verifier": sign_in.verifier,
            "redirect_uri": sign_in.redirect_uri,
            "resource": RESOURCE,
        },
    )
    payload = _token_payload(response)
    claims = verify_id_token(payload.get("id_token", ""), client_id=client_id, nonce=sign_in.nonce)
    if PLAN_SCOPE not in str(payload.get("scope", "")).split():
        raise AuthError("this ChatGPT account did not allow plan usage; check your plan")
    data = _read(path) | {"client_id": client_id}
    _write(path, _with_tokens(data, payload))
    return SignedIn(email=str(claims.get("email", "")), client_id=client_id)


def logout(path: Path) -> bool:
    """Revoke the refresh token and forget the tokens. The machine's host id and
    Groot's issued app id stay, so signing in again reuses them."""
    data = _read(path)
    if "refresh_token" not in data:
        return False
    _revoke(data)
    _write(path, _without_tokens(data))
    return True


def end_everywhere(path: Path) -> None:
    """The same, but only once OpenAI has ended it: for a sign-in that a lost device has too."""
    data = _read(path)
    if not _revoke(data):
        raise AuthError("OpenAI didn't end the sign-in")
    _write(path, _without_tokens(data))


def _revoke(data: dict[str, Any]) -> bool:
    endpoint = _discovery().get("revocation_endpoint")
    if not endpoint:
        return False
    response = httpx2.post(
        str(endpoint),
        data={
            "token": data["refresh_token"],
            "token_type_hint": "refresh_token",
            "client_id": data["client_id"],
        },
    )
    return response.is_success


def is_signed_in(path: Path) -> bool:
    return "refresh_token" in _read(path)


def sign_in_path(settings: Settings) -> Path:
    """The sign-in this device uses: one it has to itself, or else the one your devices share."""
    here = settings.chatgpt_device_auth_path
    return here if is_signed_in(here) else settings.chatgpt_auth_path


def login_path(settings: Settings, *, here: bool) -> Path:
    """Where signing in keeps what it gets: with the one your devices share, unless it is for
    this device alone (`here`), as the one it has now may be."""
    own = settings.chatgpt_device_auth_path
    return own if here or is_signed_in(own) else settings.chatgpt_auth_path


def uses_shared(settings: Settings) -> bool:
    """Whether this device is signed in, and only with what your devices share."""
    return sign_in_path(settings) != settings.chatgpt_device_auth_path and is_signed_in(
        settings.chatgpt_auth_path
    )


def verify_id_token(token: str, *, client_id: str, nonce: str) -> dict[str, Any]:
    """Check the ID token's signature, issuer, audience, expiry and nonce."""
    import jwt

    if not token:
        raise AuthError("ChatGPT sign-in returned no ID token")
    try:
        jwks_uri = str(_discovery()["jwks_uri"])
        key = jwt.PyJWKClient(jwks_uri).get_signing_key_from_jwt(token)
        claims: dict[str, Any] = jwt.decode(
            token, key, algorithms=["RS256"], audience=client_id, issuer=ISSUER
        )
    except (jwt.PyJWTError, KeyError) as exc:
        raise AuthError(f"ChatGPT sign-in returned an ID token that failed checks: {exc}") from exc
    if claims.get("nonce") != nonce:
        raise AuthError("ChatGPT sign-in returned an ID token for another request")
    return claims


class ChatGPTTokens:
    """Hands out a valid access token, refreshing it from the stored refresh token."""

    def __init__(
        self,
        path: Path,
        *,
        transport: httpx2.AsyncBaseTransport | None = None,
        renewals: Renewals | None = None,
    ) -> None:
        self._path = path
        self._transport = transport
        # Who renews it when several of the user's devices share it.
        self.renewals = renewals
        # The renewal under way, shared by everyone who needs the token meanwhile.
        self._renewal: asyncio.Task[str] | None = None
        # One that was refused here, while another device may have the one that came after it.
        self._refused = ""

    async def access_token(self) -> str:
        if self._renewal is None:
            data = _read(self._path)
            if "refresh_token" not in data or "client_id" not in data:
                raise AuthError(f"not signed in with ChatGPT; {LOGIN_HINT}")
            if data.get("expires_at", 0) - EXPIRY_MARGIN_SECONDS > time.time():
                return str(data["access_token"])
            self._renewal = asyncio.create_task(self._renew())
            self._renewal.add_done_callback(self._renewed)
        # A renewal spends the refresh token and brings the next one: it is always
        # seen through, also when the question that needed it was stopped.
        return await asyncio.shield(self._renewal)

    async def _renew(self) -> str:
        if self.renewals is not None and await self._renewed_elsewhere(self.renewals):
            data = _read(self._path)
            if "access_token" not in data:
                raise AuthError(f"the ChatGPT sign-in has ended; {LOGIN_HINT}")
            return str(data["access_token"])
        data = _read(self._path)
        ended = AuthError(f"the ChatGPT sign-in has ended; {LOGIN_HINT}")
        if data["refresh_token"] == self._refused:
            raise ended
        try:
            async with httpx2.AsyncClient(transport=self._transport) as http:
                response = await http.post(
                    TOKEN_URL,
                    data={
                        "grant_type": "refresh_token",
                        "client_id": data["client_id"],
                        "refresh_token": data["refresh_token"],
                        "resource": RESOURCE,
                    },
                )
        except httpx2.HTTPError as exc:
            raise AuthError("could not reach ChatGPT to renew the sign-in") from exc
        if response.status_code != 200 and _error_code(response) in SIGNED_OUT_ERRORS:
            if self.renewals is None or self.renewals.certain():
                _write(self._path, _without_tokens(data))
            else:
                self._refused = data["refresh_token"]
            raise ended
        payload = _token_payload(response)
        _write(self._path, _with_tokens(data, payload))
        return str(payload["access_token"])

    async def _renewed_elsewhere(self, renewals: Renewals) -> bool:
        """Whether what is in the file now is what to use, so that nothing is renewed here."""
        try:
            return await renewals.renewed_elsewhere(SIGN_IN)
        except AuthError as exc:
            if _read(self._path).get("expires_at", 0) - STILL_GOOD_SECONDS > time.time():
                return True
            if isinstance(exc, SignInElsewhere):
                raise SignInElsewhere(f"{exc} {LOGIN_AT}") from None
            raise

    def _renewed(self, renewal: asyncio.Task[str]) -> None:
        self._renewal = None


def _discovery() -> dict[str, Any]:
    response = httpx2.get(DISCOVERY_URL)
    if response.status_code != 200:
        raise AuthError(f"could not read OpenAI's sign-in settings ({response.status_code})")
    data: dict[str, Any] = response.json()
    return data


def _error_code(response: httpx2.Response) -> str:
    try:
        body = response.json()
    except ValueError:
        return ""
    error = body.get("error") if isinstance(body, dict) else None
    if isinstance(error, dict):
        return str(error.get("code") or error.get("type") or "")
    return str(error or "")


def _token_payload(response: httpx2.Response) -> dict[str, Any]:
    if response.status_code != 200:
        # The error body names the problem and never echoes tokens.
        raise AuthError(f"ChatGPT token request failed ({response.status_code}): {response.text}")
    payload: dict[str, Any] = response.json()
    if "access_token" not in payload:
        raise AuthError("ChatGPT token request returned no access token")
    return payload


def _with_tokens(data: dict[str, Any], payload: dict[str, Any]) -> dict[str, Any]:
    """The new token set replaces the old one whole: access token, expiry, scopes
    and the rotated refresh token together."""
    updated = data | {
        "access_token": payload["access_token"],
        "refresh_token": payload.get("refresh_token", data.get("refresh_token")),
        "scope": payload.get("scope", data.get("scope", "")),
        "expires_at": time.time() + float(payload.get("expires_in", 3600)),
    }
    if "id_token" in payload:
        updated["id_token"] = payload["id_token"]  # the hint for the next sign-in
    return updated


def _without_tokens(data: dict[str, Any]) -> dict[str, Any]:
    kept = ("host_id", "client_id")
    return {key: value for key, value in data.items() if key in kept}


def _read(path: Path) -> dict[str, Any]:
    try:
        data: dict[str, Any] = json.loads(path.read_text())
    except FileNotFoundError:
        return {}
    return data


def _write(path: Path, data: dict[str, Any]) -> None:
    with exclusively(path):
        write_private(path, json.dumps(data))
