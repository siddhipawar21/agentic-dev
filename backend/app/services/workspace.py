from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

from app.config import get_settings
from app.utils.paths import PathTraversalError, safe_workspace_path
from app.utils.security import is_allowed_generated_file, sanitize_filename


class WorkspaceService:
    def __init__(self) -> None:
        settings = get_settings()
        self.root = settings.workspace_root
        self.root.mkdir(parents=True, exist_ok=True)

    def project_dir(self, project_id: str) -> Path:
        pid = sanitize_filename(project_id)
        path = self.root / pid
        path.mkdir(parents=True, exist_ok=True)
        return path

    def write_file(self, project_id: str, relative: str, content: str) -> str:
        root = self.project_dir(project_id)
        path = safe_workspace_path(root, relative)
        if not is_allowed_generated_file(path):
            raise ValueError("File type is not allowed in the generated workspace")
        path.parent.mkdir(parents=True, exist_ok=True)
        if len(content.encode("utf-8")) > 1_000_000:
            raise ValueError("Generated file exceeds size limit")
        path.write_text(content, encoding="utf-8")
        return str(path.relative_to(root))

    def read_file(self, project_id: str, relative: str) -> str:
        root = self.project_dir(project_id)
        path = safe_workspace_path(root, relative)
        if not path.is_file():
            raise FileNotFoundError(relative)
        if path.stat().st_size > 1_000_000:
            raise ValueError("File too large to preview")
        return path.read_text(encoding="utf-8", errors="replace")

    def list_tree(self, project_id: str) -> list[dict]:
        root = self.project_dir(project_id)
        items: list[dict] = []
        for p in sorted(root.rglob("*")):
            rel = str(p.relative_to(root)).replace("\\", "/")
            items.append(
                {
                    "path": rel,
                    "type": "dir" if p.is_dir() else "file",
                    "size": p.stat().st_size if p.is_file() else 0,
                }
            )
        return items

    def zip_project(self, project_id: str, dest: Path) -> Path:
        root = self.project_dir(project_id)
        dest.parent.mkdir(parents=True, exist_ok=True)
        with ZipFile(dest, "w", ZIP_DEFLATED) as zf:
            for p in root.rglob("*"):
                if p.is_file():
                    zf.write(p, p.relative_to(root))
        return dest


workspace_service = WorkspaceService()
