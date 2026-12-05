import os
import shutil
import threading
import uuid
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

from app.config import get_settings
from app.utils.paths import safe_workspace_path
from app.utils.security import is_allowed_generated_file, sanitize_filename

_INTERNAL_STATE_FILES = {".aegis_coder_state.json"}
_write_locks_guard = threading.Lock()
_write_locks: dict[str, threading.Lock] = {}


def _lock_for_path(path: Path) -> threading.Lock:
    key = str(path.resolve())
    with _write_locks_guard:
        lock = _write_locks.get(key)
        if lock is None:
            lock = threading.Lock()
            _write_locks[key] = lock
        return lock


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
        if len(content.encode("utf-8")) > 1_000_000:
            raise ValueError("Generated file exceeds size limit")
        text = content.replace("\r\n", "\n").replace("\r", "\n")
        lock = _lock_for_path(path)
        with lock:
            path.parent.mkdir(parents=True, exist_ok=True)
            tmp_path = path.parent / f".{path.name}.{uuid.uuid4().hex[:10]}.tmp"
            try:
                tmp_path.write_text(text, encoding="utf-8", newline="\n")
                for attempt in range(5):
                    try:
                        os.replace(tmp_path, path)
                        break
                    except PermissionError:
                        if attempt == 4:
                            path.write_text(text, encoding="utf-8", newline="\n")
                        else:
                            import time

                            time.sleep(0.01 * (attempt + 1))
            finally:
                if tmp_path.exists():
                    try:
                        tmp_path.unlink()
                    except OSError:
                        pass
        return path.relative_to(root).as_posix()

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
            if p.name in _INTERNAL_STATE_FILES or (p.name.startswith(".") and p.name.endswith(".tmp")):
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

    def count_files(self, project_id: str) -> int:
        root = self.root / sanitize_filename(project_id)
        if not root.is_dir():
            return 0
        return sum(1 for path in root.rglob("*") if path.is_file() and self._exportable(path))

    def has_source_files(self, project_id: str) -> bool:
        files = self.existing_files(project_id)
        return any(not f.endswith(".md") for f in files)

    def zip_project(self, project_id: str, dest: Path) -> Path:
        root = self.project_dir(project_id)
        files = [p for p in root.rglob("*") if p.is_file() and self._exportable(p)]
        if not files:
            raise FileNotFoundError("No generated files exist on disk for this project")
        dest.parent.mkdir(parents=True, exist_ok=True)
        with ZipFile(dest, "w", ZIP_DEFLATED) as zf:
            for p in files:
                zf.write(p, p.relative_to(root))
            names = {p.relative_to(root).as_posix() for p in files}
            if ".env.example" not in names:
                zf.writestr(
                    ".env.example",
                    "OPENAI_API_KEY=\nGEMINI_API_KEY=\nOPENROUTER_API_KEY=\n# This archive does not contain credentials.\n",
                )
        return dest

    def _exportable(self, path: Path) -> bool:
        name = path.name.lower()
        if name in _INTERNAL_STATE_FILES or (name.startswith(".") and name.endswith(".tmp")):
            return False
        if name in {".env", ".env.local", ".env.production", "cookies.txt"} or name.startswith(".env."):
            return False
        if path.suffix.lower() in {".pem", ".key", ".sqlite", ".db", ".pyc"}:
            return False
        blocked = {".git", ".sandbox_home", "__pycache__", "chroma", "node_modules"}
        return not blocked.intersection(path.parts)

    def copy_files(self, source_id: str, dest_id: str) -> list[str]:
        source = self.project_dir(source_id)
        dest = self.project_dir(dest_id)
        copied: list[str] = []
        for path in source.rglob("*"):
            if not path.is_file() or not self._exportable(path):
                continue
            relative = path.relative_to(source)
            target = dest / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(path, target)
            copied.append(relative.as_posix())
        return copied

    def remove_project_dir(self, project_id: str) -> None:
        import stat

        def _handle_readonly(func, p, _exc_info):
            try:
                os.chmod(p, stat.S_IWRITE)
                func(p)
            except OSError:
                pass

        root = self.root / sanitize_filename(project_id)
        archive = root.parent / f"{sanitize_filename(project_id)}.zip"
        if root.exists():
            shutil.rmtree(root, onerror=_handle_readonly)
        if archive.is_file():
            archive.unlink()


workspace_service = WorkspaceService()
