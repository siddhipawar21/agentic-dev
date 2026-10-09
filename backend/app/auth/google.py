from __future__ import annotations

from urllib.parse import urlencode

import httpx

from app.config import get_settings


class GoogleAuthError(RuntimeError):
    pass


def google_configured() -> bool:
    settings = get_settings()
    return bool(settings.google_client_id.strip() and settings.google_client_secret.strip() and settings.session_secret.strip())


def authorization_url(state: str) -> str:
    settings = get_settings()
    if not google_configured():
        raise GoogleAuthError("Google OAuth is not configured. Set GOOGLE_CLIENT_ID, GOOGLE_CLIENT_SECRET, and SESSION_SECRET.")
    params = {
        "client_id": settings.google_client_id.strip(),
        "redirect_uri": settings.google_redirect_uri.strip(),
        "response_type": "code",
        "scope": "openid email profile",
        "access_type": "online",
        "include_granted_scopes": "true",
        "prompt": "select_account",
        "state": state,
    }
    return "https://accounts.google.com/o/oauth2/v2/auth?" + urlencode(params)


def exchange_code(code: str) -> dict:
    settings = get_settings()
    if not google_configured():
        raise GoogleAuthError("Google OAuth is not configured.")
    data = {
        "code": code,
        "client_id": settings.google_client_id.strip(),
        "client_secret": settings.google_client_secret.strip(),
        "redirect_uri": settings.google_redirect_uri.strip(),
        "grant_type": "authorization_code",
    }
    with httpx.Client(timeout=20.0) as client:
        token_res = client.post("https://oauth2.googleapis.com/token", data=data)
        if token_res.status_code >= 400:
            raise GoogleAuthError("Google rejected the authorization code. Confirm GOOGLE_REDIRECT_URI matches the Google Cloud client.")
        tokens = token_res.json()
        access = tokens.get("access_token")
        if not access:
            raise GoogleAuthError("Google token response did not include an access token.")
        info = client.get("https://www.googleapis.com/oauth2/v3/userinfo", headers={"Authorization": f"Bearer {access}"})
        if info.status_code >= 400:
            raise GoogleAuthError("Could not read the Google user profile.")
        profile = info.json()
    email = str(profile.get("email") or "").strip()
    if not email:
        raise GoogleAuthError("Google account did not return an email address.")
    return {
        "id": str(profile.get("sub") or email),
        "email": email,
        "name": str(profile.get("name") or email),
        "picture": str(profile.get("picture") or ""),
    }
