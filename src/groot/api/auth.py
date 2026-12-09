"""Bearer-token protection for the local service."""

import secrets
from pathlib import Path

from fastapi import HTTPException, Request, status

from groot.errors import AuthError


def create_token(path: Path) -> str:
    """Write a new random token, readable only by you."""
    token = secrets.token_urlsafe(32)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.touch(mode=0o600, exist_ok=True)
    path.write_text(token)
    return token


def read_token(path: Path) -> str:
    try:
        token = path.read_text().strip()
    except FileNotFoundError:
        raise AuthError(f"no API token at {path}; run `groot init`") from None
    if not token:
        raise AuthError(f"API token file {path} is empty; run `groot init`")
    return token


def require_token(request: Request) -> None:
    expected: str = request.app.state.api_token
    scheme, _, supplied = request.headers.get("authorization", "").partition(" ")
    if scheme.lower() != "bearer" or not secrets.compare_digest(
        supplied.encode(), expected.encode()
    ):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "invalid or missing bearer token")
