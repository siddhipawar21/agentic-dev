"""Autonomous Dependency Manager for Aegis Forge generated projects.

Detects missing Python dependencies from AST imports, requirement manifests,
and test/runtime tracebacks. Resolves PyPI distribution names, installs them
into the project environment autonomously, updates requirements.txt, and
verifies importability without requiring manual user intervention.
"""

from __future__ import annotations

import ast
import logging
import os
import re
import subprocess
import sys
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

# Mapping from import/module names to PyPI package distribution names
_IMPORT_TO_DIST: dict[str, str] = {
    "multipart": "python-multipart",
    "python_multipart": "python-multipart",
    "cv2": "opencv-python",
    "pil": "pillow",
    "yaml": "pyyaml",
    "dotenv": "python-dotenv",
    "jose": "python-jose[cryptography]",
    "jwt": "pyjwt",
    "sklearn": "scikit-learn",
    "dateutil": "python-dateutil",
    "bs4": "beautifulsoup4",
    "starlette": "starlette",
    "fastapi": "fastapi",
    "uvicorn": "uvicorn",
    "sqlalchemy": "sqlalchemy",
    "pydantic": "pydantic",
    "pydantic_settings": "pydantic-settings",
    "alembic": "alembic",
    "passlib": "passlib",
    "bcrypt": "bcrypt",
    "email_validator": "email-validator",
    "httpx": "httpx",
    "requests": "requests",
    "aiofiles": "aiofiles",
    "websockets": "websockets",
    "jinja2": "jinja2",
    "chromadb": "chromadb",
    "pytest": "pytest",
}

_NO_MODULE_REGEX = re.compile(r"No module named ['\"]([^'\"]+)['\"]", re.IGNORECASE)
_FORM_DATA_REGEX = re.compile(r"requires\s+[\"']([a-zA-Z0-9_\-]+)[\"']\s+to be installed", re.IGNORECASE)
_IMPORT_ERROR_REGEX = re.compile(r"ModuleNotFoundError:\s+No module named\s+['\"]([^'\"]+)['\"]", re.IGNORECASE)

_IGNORE_DIRS = {".git", ".sandbox_home", "__pycache__", ".pytest_cache", "node_modules", ".venv", "venv"}

_DISALLOWED_PIP_PACKAGES = {
    "main", "app", "api", "server", "models", "schemas", "database",
    "routes", "routers", "views", "controllers", "utils", "config", "settings",
    "backend", "frontend", "src", "tests", "test", "core", "common", "auth",
}


class AutonomousDependencyManager:
    """Detects, resolves, installs, and records project dependencies autonomously."""

    def __init__(self, default_timeout: int = 120) -> None:
        self.default_timeout = default_timeout

    def resolve_package_name(self, module_name: str) -> str:
        """Resolve a Python import module name to its PyPI package distribution name."""
        clean = module_name.split(".")[0].strip().lower()
        if clean in _IMPORT_TO_DIST:
            return _IMPORT_TO_DIST[clean]
        # Common pattern: underscores to hyphens
        return clean.replace("_", "-")

    def get_project_interpreter(self, root: Path) -> str:
        """Find the python executable for the project, checking project venv first."""
        if os.name == "nt":
            venv_python = root / ".venv" / "Scripts" / "python.exe"
            venv_python_alt = root / "venv" / "Scripts" / "python.exe"
        else:
            venv_python = root / ".venv" / "bin" / "python"
            venv_python_alt = root / "venv" / "bin" / "python"

        if venv_python.is_file():
            return str(venv_python)
        if venv_python_alt.is_file():
            return str(venv_python_alt)
        return sys.executable

    def is_local_module(self, root: Path, module_name: str) -> bool:
        """Check if a module name refers to application source code within the project."""
        top = module_name.split(".")[0].strip().lower()
        if not top:
            return True

        # Check standard library
        stdlib = getattr(sys, "stdlib_module_names", set())
        if top in stdlib:
            return True

        # Search candidates in root and subdirectories
        candidates = [
            root / top,
            root / f"{top}.py",
            root / "src" / top,
            root / "src" / f"{top}.py",
            root / "backend" / top,
            root / "backend" / f"{top}.py",
            root / "backend" / "app" / top,
            root / "backend" / "app" / f"{top}.py",
            root / "app" / top,
            root / "app" / f"{top}.py",
        ]
        return any(c.exists() for c in candidates)

    def is_importable(self, module_name: str, interpreter: str | None = None) -> bool:
        """Check if a module is currently importable in the specified or current interpreter."""
        top = module_name.split(".")[0].strip()
        # Direct check if current interpreter
        if not interpreter or interpreter == sys.executable:
            mapping = {
                "python-multipart": "multipart",
                "python_multipart": "multipart",
            }
            target = mapping.get(top, top).replace("-", "_")
            try:
                __import__(target)
                return True
            except Exception:
                return False

        # In subprocess for project-specific venv
        cmd = [interpreter, "-c", f"import {top}"]
        try:
            res = subprocess.run(cmd, capture_output=True, timeout=5, check=False)
            return res.returncode == 0
        except Exception:
            return False

    def detect_missing_dependencies(self, root: Path, error_log: str = "") -> list[str]:
        """Detect missing packages from requirements.txt, AST imports, and error logs."""
        missing: list[str] = []
        interpreter = self.get_project_interpreter(root)

        # 1. Parse error log for explicit missing module or package errors
        if error_log:
            for match in _NO_MODULE_REGEX.finditer(error_log):
                mod = match.group(1).split(".")[0].strip()
                if not self.is_local_module(root, mod):
                    pkg = self.resolve_package_name(mod)
                    if pkg not in missing:
                        missing.append(pkg)

            for match in _FORM_DATA_REGEX.finditer(error_log):
                pkg = match.group(1).strip()
                if pkg not in missing:
                    missing.append(pkg)

        # 2. Check requirements.txt
        req_path = root / "requirements.txt"
        if req_path.is_file():
            try:
                for line in req_path.read_text(encoding="utf-8", errors="replace").splitlines():
                    clean = line.split("#")[0].strip()
                    if not clean or clean.startswith("-"):
                        continue
                    pkg_raw = re.split(r"[=><~]", clean)[0].strip()
                    if pkg_raw:
                        pkg_norm = pkg_raw.lower()
                        # Test if importable
                        import_target = pkg_norm.replace("-", "_")
                        if pkg_norm == "python-multipart":
                            import_target = "multipart"
                        if not self.is_importable(import_target, interpreter):
                            if pkg_norm not in missing:
                                missing.append(pkg_norm)
            except Exception as exc:
                logger.debug("Error reading requirements.txt: %s", exc)

        # 3. Check AST of all python files in root
        ast_imports: set[str] = set()
        for py_file in root.rglob("*.py"):
            if any(part in _IGNORE_DIRS for part in py_file.parts):
                continue
            try:
                tree = ast.parse(py_file.read_text(encoding="utf-8", errors="replace"))
                for node in ast.walk(tree):
                    if isinstance(node, ast.Import):
                        for alias in node.names:
                            ast_imports.add(alias.name.split(".")[0])
                    elif isinstance(node, ast.ImportFrom) and node.module:
                        ast_imports.add(node.module.split(".")[0])
            except Exception:
                pass

        for mod in ast_imports:
            if not self.is_local_module(root, mod):
                pkg = self.resolve_package_name(mod)
                # Verify importability
                import_check = mod
                if pkg in ("python-multipart", "python_multipart"):
                    import_check = "multipart"
                if not self.is_importable(import_check, interpreter):
                    if pkg not in missing:
                        missing.append(pkg)

        return [p for p in missing if p.lower() not in _DISALLOWED_PIP_PACKAGES]

    def install_packages(
        self,
        root: Path,
        packages: list[str],
        timeout: int | None = None,
    ) -> dict[str, Any]:
        """Autonomously install packages using pip into the project environment."""
        if not packages:
            return {"ok": True, "installed": [], "log": "No packages required installation."}

        interpreter = self.get_project_interpreter(root)
        limit = timeout or self.default_timeout

        logger.info("Autonomous pip install starting: packages=%s interpreter=%s", packages, interpreter)
        cmd = [interpreter, "-m", "pip", "install", *packages]

        try:
            proc = subprocess.run(
                cmd,
                cwd=str(root),
                capture_output=True,
                text=True,
                timeout=limit,
                check=False,
            )
            out = (proc.stdout or "") + ("\n" + proc.stderr if proc.stderr else "")
            ok = proc.returncode == 0
            if ok:
                self.record_requirements(root, packages)
                logger.info("Autonomous pip install succeeded: %s", packages)
            else:
                logger.warning("Autonomous pip install failed (exit %s): %s", proc.returncode, out[-500:])

            return {
                "ok": ok,
                "installed": packages if ok else [],
                "log": out.strip(),
                "returncode": proc.returncode,
            }
        except subprocess.TimeoutExpired:
            msg = f"pip install timed out after {limit}s for packages: {packages}"
            logger.error(msg)
            return {"ok": False, "installed": [], "log": msg, "returncode": 124}
        except Exception as exc:
            msg = f"pip install failed with error: {exc}"
            logger.error(msg)
            return {"ok": False, "installed": [], "log": msg, "returncode": 1}

    def record_requirements(self, root: Path, packages: list[str]) -> None:
        """Ensure packages are added to project requirements.txt manifest."""
        req_path = root / "requirements.txt"
        existing_lines = []
        existing_pkgs = set()

        if req_path.is_file():
            try:
                existing_lines = req_path.read_text(encoding="utf-8", errors="replace").splitlines()
                for line in existing_lines:
                    clean = line.split("#")[0].strip()
                    if clean:
                        pkg_raw = re.split(r"[=><~]", clean)[0].strip().lower()
                        existing_pkgs.add(pkg_raw)
            except Exception:
                existing_lines = []

        to_add = [pkg for pkg in packages if pkg.lower() not in existing_pkgs]
        if to_add:
            new_content = list(existing_lines)
            for pkg in to_add:
                new_content.append(pkg)
            try:
                req_path.write_text("\n".join(new_content) + "\n", encoding="utf-8")
                logger.info("Updated %s with autonomous dependencies: %s", req_path, to_add)
            except Exception as exc:
                logger.warning("Failed to write requirements.txt: %s", exc)

    def ensure_project_dependencies(self, root: Path, error_log: str = "") -> dict[str, Any]:
        """Full autonomous detection + installation pipeline."""
        missing = self.detect_missing_dependencies(root, error_log)
        py_res = self.install_packages(root, missing) if missing else {"ok": True, "installed": [], "log": "All dependencies satisfied."}
        node_res = self.ensure_node_dependencies(root)
        return {
            "ok": py_res.get("ok", True) and node_res.get("ok", True),
            "installed": py_res.get("installed", []),
            "node": node_res,
            "log": py_res.get("log", ""),
        }

    def ensure_node_dependencies(self, root: Path) -> dict[str, Any]:
        """Detect frontend Node.js / React / TypeScript dependencies and ensure package.json is configured."""
        pkg_json = root / "package.json"
        frontend_pkg = root / "frontend" / "package.json"
        target_pkg = frontend_pkg if frontend_pkg.is_file() else pkg_json

        # Discover frontend imports in .tsx, .jsx, .ts, .js files
        fe_imports = set()
        for ext in ("*.tsx", "*.jsx", "*.ts", "*.js"):
            for f in root.rglob(ext):
                if any(p in {"node_modules", ".git", "dist", "build", ".next"} for p in f.parts):
                    continue
                try:
                    content = f.read_text(encoding="utf-8", errors="replace")
                    for m in re.finditer(r'(?:from\s+[\'"]([@a-zA-Z0-9_\-\/]+)[\'"]|import\s+[\'"]([@a-zA-Z0-9_\-\/]+)[\'"])', content):
                        spec = (m.group(1) or m.group(2) or "").strip()
                        if spec and not spec.startswith((".", "/")):
                            pkg_name = spec.split("/")[0] if not spec.startswith("@") else "/".join(spec.split("/")[:2])
                            fe_imports.add(pkg_name)
                except Exception:
                    pass

        default_deps: dict[str, str] = {
            "react": "^18.2.0",
            "react-dom": "^18.2.0",
            "lucide-react": "^0.359.0",
            "clsx": "^2.1.0",
            "tailwind-merge": "^2.2.1",
        }
        for imp in fe_imports:
            if imp not in default_deps and imp not in {"react/jsx-runtime"}:
                default_deps[imp] = "latest"

        import json
        if not target_pkg.is_file():
            pkg_data = {
                "name": "aegis-forge-app",
                "version": "1.0.0",
                "private": True,
                "dependencies": default_deps,
                "scripts": {
                    "dev": "vite",
                    "build": "vite build",
                    "preview": "vite preview"
                }
            }
            try:
                target_pkg.parent.mkdir(parents=True, exist_ok=True)
                target_pkg.write_text(json.dumps(pkg_data, indent=2), encoding="utf-8")
                return {"ok": True, "created": str(target_pkg), "dependencies": list(default_deps.keys())}
            except Exception as exc:
                return {"ok": False, "error": str(exc)}
        else:
            try:
                data = json.loads(target_pkg.read_text(encoding="utf-8", errors="replace"))
                deps = data.setdefault("dependencies", {})
                added = []
                for k, v in default_deps.items():
                    if k not in deps:
                        deps[k] = v
                        added.append(k)
                if added:
                    target_pkg.write_text(json.dumps(data, indent=2), encoding="utf-8")
                return {"ok": True, "updated": str(target_pkg), "added": added}
            except Exception as exc:
                return {"ok": False, "error": str(exc)}


dependency_manager = AutonomousDependencyManager()
