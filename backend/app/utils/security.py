import re
from pathlib import Path

_SAFE_NAME = re.compile(r"[^A-Za-z0-9._-]+")


def sanitize_filename(name: str) -> str:
    cleaned = _SAFE_NAME.sub("_", name).strip("._")
    if not cleaned or cleaned in {".", ".."}:
        raise ValueError("Invalid filename")
    if len(cleaned) > 180:
        cleaned = cleaned[:180]
    return cleaned


def is_allowed_generated_file(path: Path) -> bool:
    blocked = {".exe", ".dll", ".so", ".dylib", ".bat", ".cmd", ".ps1"}
    return path.suffix.lower() not in blocked


_SECRET_ASSIGNMENT = re.compile(
    r"(?i)\b(api[_-]?key|serpapi[_-]?api[_-]?key|gemini[_-]?api[_-]?key|openrouter[_-]?api[_-]?key|openai[_-]?api[_-]?key|groq[_-]?api[_-]?key|cloudflare[_-]?api[_-]?token|cloudflare[_-]?account[_-]?id|secret|password|token|authorization|session)\b\s*[:=]\s*['\"]?[^\s'\"&]+"
)
_BEARER = re.compile(r"(?i)\bbearer\s+[A-Za-z0-9\-._~+/]+=*")
_SK_KEY = re.compile(r"\b(?:sk-[A-Za-z0-9\-_]{8,}|AIza[0-9A-Za-z\-_]{20,})\b")


def redact_sensitive(value: str) -> str:
    """Mask credential-shaped text before it is logged or stored."""
    text = _SECRET_ASSIGNMENT.sub(lambda match: f"{match.group(1)}=[REDACTED]", str(value or ""))
    text = _BEARER.sub("Bearer [REDACTED]", text)
    return _SK_KEY.sub("[REDACTED]", text)
