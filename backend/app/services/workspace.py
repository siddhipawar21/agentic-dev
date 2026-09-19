from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

from app.config import get_settings
from app.utils.paths import safe_workspace_path
from app.utils.security import is_allowed_generated_file, sanitize_filename


class WorkspaceService:
    """Isolated project workspaces under generated_projects/<project_id>/.

    `root` is read from live settings so tests and runtime env overrides are
    not stuck on a path captured at import time.
    """

    @property
    def root(self) -> Path:
        path = get_settings().workspace_root
        path.mkdir(parents=True, exist_ok=True)
        return path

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
            if ".git" in p.parts or ".sandbox_home" in p.parts or "__pycache__" in p.parts:
                continue
            rel = str(p.relative_to(root)).replace("\\", "/")
            items.append(
                {
                    "path": rel,
                    "type": "dir" if p.is_dir() else "file",
                    "size": p.stat().st_size if p.is_file() else 0,
                }
            )
        return items

    def existing_files(self, project_id: str) -> list[str]:
        return [i["path"] for i in self.list_tree(project_id) if i["type"] == "file"]

    def has_source_files(self, project_id: str) -> bool:
        files = self.existing_files(project_id)
        return any(not f.endswith(".md") for f in files)

    def zip_project(self, project_id: str, dest: Path) -> Path:
        root = self.project_dir(project_id)
        files = [
            p
            for p in root.rglob("*")
            if p.is_file()
            and ".git" not in p.parts
            and ".sandbox_home" not in p.parts
            and "__pycache__" not in p.parts
        ]
        if not files:
            raise FileNotFoundError("No generated files exist on disk for this project")
        dest.parent.mkdir(parents=True, exist_ok=True)
        with ZipFile(dest, "w", ZIP_DEFLATED) as zf:
            for p in files:
                zf.write(p, p.relative_to(root))
        return dest


workspace_service = WorkspaceService()
