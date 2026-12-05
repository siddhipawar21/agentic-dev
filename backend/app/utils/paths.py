import os
from pathlib import Path


class PathTraversalError(ValueError):
    pass


def safe_workspace_path(root: Path, relative: str) -> Path:
    """Resolve a path under root, rejecting traversal."""
    resolved_root = root.resolve()
    rel = relative.replace("\\", "/").lstrip("/")
    if not rel or ".." in Path(rel).parts:
        raise PathTraversalError("Path traversal is not allowed")
    candidate = Path(os.path.normpath(str(resolved_root / rel)))
    if candidate.is_symlink():
        candidate = candidate.resolve()
    try:
        candidate.relative_to(resolved_root)
    except ValueError as exc:
        raise PathTraversalError("Path is outside the project workspace") from exc
    return candidate
