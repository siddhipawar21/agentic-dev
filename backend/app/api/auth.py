from __future__ import annotations

import secrets
from urllib.parse import urlencode

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse, RedirectResponse

from app.auth.google import GoogleAuthError, authorization_url, exchange_code, google_configured
from app.auth.passwords import DEMO_EMAIL, DEMO_NAME, DEMO_PASSWORD, authenticate, create_user, upsert_google_user
from app.auth.redirects import sanitize_next
from app.auth.session import CurrentUser, clear_session_cookie, read_session, write_session_cookie
from app.config import get_settings
from app.models.schemas import PasswordAuthRequest

router = APIRouter(prefix="/api/auth", tags=["auth"])


@router.get("/config")
def auth_config() -> dict:
    settings = get_settings()
    missing = []
    if not settings.google_client_id.strip():
        missing.append("GOOGLE_CLIENT_ID")
    if not settings.google_client_secret.strip():
        missing.append("GOOGLE_CLIENT_SECRET")
    if not settings.session_secret.strip():
        missing.append("SESSION_SECRET")
    demo = None
    if settings.app_env != "production":
        demo = {"email": DEMO_EMAIL, "password": DEMO_PASSWORD, "name": DEMO_NAME, "label": "Demo credentials"}
    return {
        "google_configured": google_configured(),
        "password_auth": True,
        "auth_required": settings.auth_required and settings.app_env != "test",
        "frontend_url": settings.frontend_url,
        "redirect_uri": settings.google_redirect_uri,
        "missing": missing,
        "session_ttl_hours": settings.session_ttl_hours,
        "demo_credentials": demo,
    }


@router.get("/me")
def me(request: Request) -> dict:
    user = read_session(request)
    if not user:
        raise HTTPException(401, "Authentication required")
    return {"id": user.id, "email": user.email, "name": user.name, "picture": user.picture, "provider": user.provider}


def _session_user(account) -> CurrentUser:
    return CurrentUser(id=account.id, email=account.email, name=account.name or account.email, provider=account.provider or "password")


@router.post("/signup")
def signup(body: PasswordAuthRequest):
    try:
        account = create_user(body.email, body.password, body.name)
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from exc
    response = JSONResponse(
        {"id": account.id, "email": account.email, "name": account.name, "provider": account.provider}
    )
    write_session_cookie(response, _session_user(account))
    return response


@router.post("/login")
def password_login(body: PasswordAuthRequest):
    account = authenticate(body.email, body.password)
    if not account:
        raise HTTPException(401, "Email or password is incorrect")
    response = JSONResponse(
        {"id": account.id, "email": account.email, "name": account.name, "provider": account.provider}
    )
    write_session_cookie(response, _session_user(account))
    return response


def _oauth_cookie_kwargs() -> dict:
    settings = get_settings()
    return {
        "httponly": True,
        "samesite": "lax",
        "secure": settings.app_env == "production",
        "max_age": 600,
        "path": "/",
    }


@router.get("/google/start")
def google_start(next: str | None = None):
    settings = get_settings()
    nxt = sanitize_next(next)
    if not google_configured():
        dest = f"{settings.frontend_url.rstrip('/')}/login?error=google_unconfigured&next={nxt}"
        return RedirectResponse(dest, status_code=302)
    state = secrets.token_urlsafe(24)
    try:
        url = authorization_url(state)
    except GoogleAuthError as exc:
        raise HTTPException(503, str(exc)) from exc
    response = RedirectResponse(url, status_code=302)
    cookies = _oauth_cookie_kwargs()
    response.set_cookie("aegis_oauth_state", state, **cookies)
    response.set_cookie("aegis_oauth_next", nxt, **cookies)
    return response


@router.get("/google/callback")
def google_callback(request: Request, code: str | None = None, state: str | None = None, error: str | None = None):
    settings = get_settings()
    nxt = sanitize_next(request.cookies.get("aegis_oauth_next"))
    login = f"{settings.frontend_url.rstrip('/')}/login"
    if error:
        return RedirectResponse(f"{login}?error={error}&next={nxt}", status_code=302)
    expected = request.cookies.get("aegis_oauth_state")
    if not code or not state or not expected or state != expected:
        return RedirectResponse(f"{login}?error=invalid_state&next={nxt}", status_code=302)
    try:
        profile = exchange_code(code)
        account = upsert_google_user(profile["email"], profile["name"])
    except GoogleAuthError as exc:
        return RedirectResponse(f"{login}?{urlencode({'error': str(exc), 'next': nxt})}", status_code=302)
    user = CurrentUser(
        id=account.id,
        email=account.email,
        name=account.name,
        picture=profile.get("picture") or "",
        provider="google",
    )
    dest = f"{settings.frontend_url.rstrip('/')}{nxt}"
    response = RedirectResponse(dest, status_code=302)
    write_session_cookie(response, user)
    response.delete_cookie("aegis_oauth_state", path="/")
    response.delete_cookie("aegis_oauth_next", path="/")
    return response


@router.post("/logout")
def logout():
    response = JSONResponse({"ok": True})
    clear_session_cookie(response)
    return response
