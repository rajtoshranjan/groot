"""Google OAuth: a one-time loopback sign-in, then silent access-token refresh.

Only the rules server uses these credentials. The agent process never holds a
Google token.
"""

import base64
import hashlib
import json
import secrets
import time
import webbrowser
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import urlencode

import anyio
import httpx2

from groot.callback import wait_for_callback
from groot.errors import AuthError
from groot.machine import or_run

AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"
REVOKE_URL = "https://oauth2.googleapis.com/revoke"
CALLBACK_PATH = "/oauth2/callback"
LOGIN_HINT = "sign in under Settings → MCP Servers" + or_run("google-login")

CALENDAR_READ = "https://www.googleapis.com/auth/calendar.events.readonly"
GMAIL_READ = "https://www.googleapis.com/auth/gmail.readonly"
# Holds and event changes. The assistant account can write only to calendars
# it owns or that are shared with it as "Make changes to events".
CALENDAR_WRITE = "https://www.googleapis.com/auth/calendar.events"
# Sending mail you confirmed, from the assistant account. It can't read,
# change or delete mail: gmail.modify and gmail.compose are never requested.
GMAIL_SEND = "https://www.googleapis.com/auth/gmail.send"


def required_scopes(*, mail: bool, holds: bool, events: bool, send: bool) -> tuple[str, ...]:
    scopes = [CALENDAR_WRITE if holds or events else CALENDAR_READ]
    if mail:
        scopes.append(GMAIL_READ)
    if send:
        scopes.append(GMAIL_SEND)
    return tuple(scopes)


# Refresh this long before the access token actually expires.
EXPIRY_MARGIN_SECONDS = 120


@dataclass(frozen=True)
class OAuthClient:
    client_id: str
    client_secret: str
    redirect_port: int

    @property
    def redirect_uri(self) -> str:
        return f"http://127.0.0.1:{self.redirect_port}{CALLBACK_PATH}"


def login(
    client: OAuthClient, scopes: tuple[str, ...], token_path: Path, *, choose_account: bool = False
) -> None:
    """Open the browser for consent and store the refresh token. `choose_account`
    has Google ask which account, also when only one is signed in there."""
    if not client.client_id or not client.client_secret:
        raise AuthError("set GROOT_GOOGLE_CLIENT_ID and GROOT_GOOGLE_CLIENT_SECRET first")

    verifier = secrets.token_urlsafe(64)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest())
    state = secrets.token_urlsafe(16)
    url = (
        AUTH_URL
        + "?"
        + urlencode(
            {
                "client_id": client.client_id,
                "redirect_uri": client.redirect_uri,
                "response_type": "code",
                "scope": " ".join(scopes),
                "access_type": "offline",  # ask for a refresh token
                # and get a new one even on re-consent
                "prompt": "select_account consent" if choose_account else "consent",
                "code_challenge": challenge.rstrip(b"=").decode(),
                "code_challenge_method": "S256",
                "state": state,
            }
        )
    )
    print(f"Opening your browser to sign in. If it doesn't open, visit:\n{url}\n")
    webbrowser.open(url)
    code = _wait_for_code(client.redirect_port, state)

    response = httpx2.post(
        TOKEN_URL,
        data={
            "code": code,
            "client_id": client.client_id,
            "client_secret": client.client_secret,
            "redirect_uri": client.redirect_uri,
            "grant_type": "authorization_code",
            "code_verifier": verifier,
        },
    )
    payload = _token_payload(response)
    if "refresh_token" not in payload:
        raise AuthError("Google returned no refresh token; revoke the app and sign in again")
    _write_tokens(
        token_path, payload, refresh_token=payload["refresh_token"], scope=payload.get("scope", "")
    )


def _wait_for_code(port: int, expected_state: str) -> str:
    received = wait_for_callback(
        port, CALLBACK_PATH, lambda given: given.get("state") == expected_state
    )
    if "error" in received:
        raise AuthError(f"Google sign-in failed: {received['error']}")
    if "code" not in received:
        raise AuthError("Google sign-in returned no authorization code")
    return received["code"]


class GoogleTokenStore:
    """Hands out a valid access token, refreshing it from the stored refresh token."""

    def __init__(self, client: OAuthClient, token_path: Path) -> None:
        self._client = client
        self._path = token_path
        self._lock = anyio.Lock()

    async def access_token(self) -> str:
        async with self._lock:
            tokens = self._read()
            if tokens.get("expires_at", 0) - EXPIRY_MARGIN_SECONDS > time.time():
                return str(tokens["access_token"])
            async with httpx2.AsyncClient() as http:
                response = await http.post(
                    TOKEN_URL,
                    data={
                        "grant_type": "refresh_token",
                        "refresh_token": tokens["refresh_token"],
                        "client_id": self._client.client_id,
                        "client_secret": self._client.client_secret,
                    },
                )
            payload = _token_payload(response)
            _write_tokens(
                self._path,
                payload,
                refresh_token=str(tokens["refresh_token"]),
                scope=tokens.get("scope", ""),
            )
            return str(payload["access_token"])

    def _read(self) -> dict[str, Any]:
        try:
            data: dict[str, Any] = json.loads(self._path.read_text())
        except FileNotFoundError:
            raise AuthError(f"not signed in to Google; {LOGIN_HINT}") from None
        if "refresh_token" not in data:
            raise AuthError(f"the Google sign-in has no refresh token; {LOGIN_HINT}")
        return data


def end_everywhere(token_path: Path) -> None:
    """Has Google end the sign-in, then forgets it: a lost device has it too."""
    token = json.loads(token_path.read_text()).get("refresh_token", "")
    response = httpx2.post(REVOKE_URL, data={"token": token})
    # 400: Google doesn't know it any more, so it is over already.
    if response.status_code not in (httpx2.codes.OK, httpx2.codes.BAD_REQUEST):
        raise AuthError(f"Google didn't end the sign-in ({response.status_code})")
    token_path.unlink(missing_ok=True)


def granted_scopes(token_path: Path) -> set[str]:
    """What the user allowed when they signed in; nothing when they haven't."""
    try:
        return set(json.loads(token_path.read_text()).get("scope", "").split())
    except (FileNotFoundError, json.JSONDecodeError):
        return set()


def _token_payload(response: httpx2.Response) -> dict[str, Any]:
    if "invalid_grant" in response.text:
        raise AuthError(f"the Google sign-in has ended; {LOGIN_HINT}")
    if response.status_code != 200:
        # Google's error body names the problem (invalid_grant means the grant
        # was revoked or expired) and never echoes secrets.
        raise AuthError(f"Google token request failed ({response.status_code}): {response.text}")
    payload: dict[str, Any] = response.json()
    return payload


def _write_tokens(path: Path, payload: dict[str, Any], *, refresh_token: str, scope: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.touch(mode=0o600, exist_ok=True)
    path.write_text(
        json.dumps(
            {
                "refresh_token": refresh_token,
                "access_token": payload["access_token"],
                "expires_at": time.time() + float(payload.get("expires_in", 3600)),
                "scope": scope,
            }
        )
    )
