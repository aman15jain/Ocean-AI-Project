"""Authentication-ready dependency. With API_KEYS unset the API runs in open local
mode; with API_KEYS set every /api route requires `Authorization: Bearer <key>`."""
from __future__ import annotations

from fastapi import Header, HTTPException, status

from .config import settings


def require_user(authorization: str | None = Header(default=None)) -> str:
    if not settings.api_keys:
        return "local"
    if not authorization or not authorization.lower().startswith("bearer "):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "missing bearer token")
    token = authorization.split(" ", 1)[1].strip()
    if token not in settings.api_keys:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "invalid token")
    return f"key:{token[:4]}"
