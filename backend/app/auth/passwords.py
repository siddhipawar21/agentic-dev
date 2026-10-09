from __future__ import annotations

import hashlib
import hmac
import secrets
import uuid

from sqlalchemy import select

from app.config import get_settings
from app.models.db import UserAccount, get_db

DEMO_EMAIL = "demo@aegisforge.dev"
DEMO_PASSWORD = "AegisForge!2026"
DEMO_NAME = "Demo Operator"


def hash_password(password: str, salt: str | None = None) -> tuple[str, str]:
    salt = salt or secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt.encode("utf-8"), 180_000)
    return digest.hex(), salt


def verify_password(password: str, password_hash: str, salt: str) -> bool:
    candidate, _ = hash_password(password, salt)
    return hmac.compare_digest(candidate, password_hash)


def normalize_email(email: str) -> str:
    return email.strip().lower()


def get_user_by_email(email: str) -> UserAccount | None:
    db = get_db()
    try:
        return db.scalar(select(UserAccount).where(UserAccount.email == normalize_email(email)))
    finally:
        db.close()


def create_user(email: str, password: str, name: str, provider: str = "password") -> UserAccount:
    email = normalize_email(email)
    if get_user_by_email(email):
        raise ValueError("An account with that email already exists")
    digest, salt = hash_password(password)
    db = get_db()
    try:
        user = UserAccount(
            id=str(uuid.uuid4()),
            email=email,
            name=(name or email.split("@")[0]).strip()[:200],
            password_hash=digest,
            password_salt=salt,
            provider=provider,
        )
        db.add(user)
        db.commit()
        db.refresh(user)
        return user
    finally:
        db.close()


def authenticate(email: str, password: str) -> UserAccount | None:
    user = get_user_by_email(email)
    if not user or not user.password_hash:
        return None
    if not verify_password(password, user.password_hash, user.password_salt):
        return None
    return user


def upsert_google_user(email: str, name: str) -> UserAccount:
    email = normalize_email(email)
    db = get_db()
    try:
        existing = db.scalar(select(UserAccount).where(UserAccount.email == email))
        if existing:
            if name:
                existing.name = name[:200]
            if not existing.provider:
                existing.provider = "google"
            db.commit()
            db.refresh(existing)
            return existing
        user = UserAccount(
            id=str(uuid.uuid4()),
            email=email,
            name=(name or email.split("@")[0]).strip()[:200],
            password_hash="",
            password_salt="",
            provider="google",
        )
        db.add(user)
        db.commit()
        db.refresh(user)
        return user
    finally:
        db.close()


def seed_demo_user() -> None:
    settings = get_settings()
    if settings.app_env == "production":
        return
    if get_user_by_email(DEMO_EMAIL):
        return
    create_user(DEMO_EMAIL, DEMO_PASSWORD, DEMO_NAME, provider="password")
