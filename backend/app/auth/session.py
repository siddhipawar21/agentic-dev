from __future__ import annotations

import base64
import hashlib
import hmac
import json
import time
from dataclasses import dataclass
from typing import Any

from fastapi import Request, Response

from app.config import get_settings

COOKIE_NAME = "aegis_session"


@dataclass
class CurrentUser:
    id: str
    email: str
    name: str
    picture: str = ""
    provider: str = "google"


def _secret() -> bytes:
    settings = get_settings()
    secret = (settings.session_secret or "").strip()
    if not secret:
        if settings.app_env == "production":
            raise RuntimeError("SESSION_SECRET is not configured")
        secret = "aegis-dev-session-secret"
    return secret.encode("utf-8")


def sign_payload(payload: dict[str, Any]) -> str:
    raw = base64.urlsafe_b64encode(json.dumps(payload, separators=(",", ":")).encode()).decode()
    sig = hmac.new(_secret(), raw.encode(), hashlib.sha256).hexdigest()
    return f"{raw}.{sig}"


def verify_token(token: str) -> CurrentUser | None:
    try:
        raw, sig = token.rsplit(".", 1)
        expected = hmac.new(_secret(), raw.encode(), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(sig, expected):
            return None
        payload = json.loads(base64.urlsafe_b64decode(raw.encode()))
        if int(payload.get("exp") or 0) < int(time.time()):
            return None
        return CurrentUser(
            id=str(payload["sub"]),
            email=str(payload["email"]),
            name=str(payload.get("name") or payload["email"]),
            picture=str(payload.get("picture") or ""),
            provider=str(payload.get("provider") or "google"),
        )
    except Exception:
        return None


def issue_token(user: CurrentUser) -> str:
    settings = get_settings()
    exp = int(time.time()) + int(settings.session_ttl_hours) * 3600
    return sign_payload(
        {
            "sub": user.id,
            "email": user.email,
            "name": user.name,
            "picture": user.picture,
            "provider": user.provider,
            "exp": exp,
        }
    )


def write_session_cookie(response: Response, user: CurrentUser) -> None:
    settings = get_settings()
    response.set_cookie(
        COOKIE_NAME,
        issue_token(user),
        httponly=True,
        samesite="lax",
        secure=settings.app_env == "production",
        max_age=int(settings.session_ttl_hours) * 3600,
        path="/",
    )


def clear_session_cookie(response: Response) -> None:
    response.delete_cookie(COOKIE_NAME, path="/")


def read_session(request: Request) -> CurrentUser | None:
    token = request.cookies.get(COOKIE_NAME)
    if not token:
        return None
    try:
        return verify_token(token)
    except RuntimeError:
        return None
