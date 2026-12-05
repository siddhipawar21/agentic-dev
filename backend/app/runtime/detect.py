from __future__ import annotations

import json
from pathlib import Path

_FRONTEND_FILES = (
    "index.html",
    "static/index.html",
    "frontend/index.html",
    "frontend/package.json",
    "src/main.tsx",
    "src/main.jsx",
    "app/page.tsx",
    "pages/index.tsx",
)


def detect_app_type(root: Path) -> dict:
    files = [p for p in root.rglob("*") if p.is_file() and ".git" not in p.parts and "__pycache__" not in p.parts]
    names = {str(p.relative_to(root)).replace("\\", "/") for p in files}
    blob = ""
    for p in files:
        if p.suffix in {".py", ".js", ".ts", ".tsx", ".json", ".html"} and p.stat().st_size < 200_000:
            try:
                blob += p.read_text(encoding="utf-8", errors="ignore")[:4000] + "\n"
            except OSError:
                continue
    package_valid: bool | None = None
    if "package.json" in names:
        try:
            parsed = json.loads((root / "package.json").read_text(encoding="utf-8"))
            package_valid = isinstance(parsed, dict)
        except (OSError, json.JSONDecodeError, UnicodeError):
            package_valid = False
    has_frontend = any(name in names for name in _FRONTEND_FILES) or any(
        n.startswith(("static/", "frontend/")) or n.endswith((".html", ".tsx", ".jsx")) for n in names
    )
    has_python_files = any(n.endswith(".py") for n in names)
    has_python_api = "FastAPI(" in blob or "from fastapi" in blob or "Flask(" in blob or "from flask" in blob
    app_type = "unknown"
    entry = ""
    preview_path = "/"
    kind = "process"
    if package_valid and not has_python_files and not has_python_api and ("next" in blob.lower() or any(n.startswith("app/") for n in names)):
        app_type = "nextjs"
        entry = "package.json"
    elif package_valid and not has_python_files and not has_python_api and ("vite.config.ts" in names or "vite.config.js" in names):
        app_type = "vite"
        entry = "vite.config.ts" if "vite.config.ts" in names else "vite.config.js"
    elif package_valid and not has_python_files and not has_python_api and "package.json" in names:
        app_type = "node"
        entry = "package.json"
    elif "FastAPI(" in blob or "from fastapi" in blob or has_python_files:
        app_type = "fastapi"
        # Prioritize actual app/api entrypoints over test modules
        fastapi_candidates = (
            "backend/app/main.py",
            "backend/main.py",
            "app/main.py",
            "src/api.py",
            "main.py",
            "src/app.py",
            "api.py",
            "app.py",
        )
        entry = next((c for c in fastapi_candidates if c in names), "")
        if not entry:
            entry = next((n for n in names if n.endswith(".py") and not n.startswith("tests/") and "test_" not in n and "api" in n.lower()), "")
        if not entry:
            entry = next((n for n in names if n.endswith(".py") and not n.startswith("tests/") and "test_" not in n), "app/main.py")
        has_static_html = any(n == "index.html" or n.endswith("/index.html") or n.endswith(".html") for n in names)
        preview_path = "/" if (has_static_html or has_frontend) else "/docs"
    elif "Flask(" in blob or "from flask" in blob:
        app_type = "flask"
        flask_candidates = ("app.py", "main.py", "src/app.py", "wsgi.py")
        entry = next((c for c in flask_candidates if c in names), next((n for n in names if n.endswith(".py") and not n.startswith("tests/")), "app.py"))
        preview_path = "/" if ("static/index.html" in names or "index.html" in names) else "/"
    elif any(n.endswith(".html") for n in names) and not any(n.endswith(".py") for n in names):
        app_type = "static"
        entry = "index.html" if "index.html" in names else next((n for n in names if n.endswith(".html")), "")
        kind = "static"
        preview_path = "/"
    elif any(n.endswith(".py") for n in names):
        app_type = "python"
        entry = (
            "src/app.py"
            if "src/app.py" in names
            else "src/api.py"
            if "src/api.py" in names
            else next((n for n in sorted(names) if n.endswith(".py") and not n.startswith("tests/")), next((n for n in sorted(names) if n.endswith(".py")), ""))
        )
    preview_target = "frontend" if preview_path == "/" and (has_frontend or app_type == "static") else "api"
    if app_type == "fastapi" and preview_path == "/docs":
        preview_target = "api"
    backend_only = (preview_target == "api") and (app_type in {"fastapi", "flask", "python"})
    return {
        "app_type": app_type,
        "entry": entry,
        "kind": kind,
        "preview_path": preview_path,
        "preview_target": preview_target,
        "has_frontend": preview_target == "frontend",
        "backend_only": backend_only,
        "package_valid": package_valid,
        "files": sorted(names),
    }
