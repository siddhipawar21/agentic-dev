from __future__ import annotations

DEFAULT_AFTER_LOGIN = "/dashboard"


def sanitize_next(value: str | None) -> str:
    path = (value or "").strip()
    if not path.startswith("/") or path.startswith("//") or "\\" in path or "://" in path:
        return DEFAULT_AFTER_LOGIN
    if path.startswith("/login") or path.startswith("/signup"):
        return DEFAULT_AFTER_LOGIN
    return path
