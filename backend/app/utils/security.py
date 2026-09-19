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
