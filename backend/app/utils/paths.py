from pathlib import Path


class PathTraversalError(ValueError):
    pass


def safe_workspace_path(root: Path, relative: str) -> Path:
    """Resolve a path under root, rejecting traversal."""
    root = root.resolve()
    rel = relative.replace("\\", "/").lstrip("/")
    if ".." in Path(rel).parts:
        raise PathTraversalError("Path traversal is not allowed")
    candidate = (root / rel).resolve()
    try:
        candidate.relative_to(root)
    except ValueError as exc:
        raise PathTraversalError("Path is outside the project workspace") from exc
    return candidate
