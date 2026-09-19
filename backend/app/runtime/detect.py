from __future__ import annotations

from pathlib import Path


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
    app_type = "unknown"
    entry = ""
    preview_path = "/"
    kind = "process"
    if "package.json" in names and ("next" in blob.lower() or any(n.startswith("app/") for n in names)):
        app_type = "nextjs"
        entry = "package.json"
    elif "vite.config.ts" in names or "vite.config.js" in names:
        app_type = "vite"
        entry = "vite.config.ts" if "vite.config.ts" in names else "vite.config.js"
    elif "package.json" in names:
        app_type = "node"
        entry = "package.json"
    elif "FastAPI(" in blob or "from fastapi" in blob:
        app_type = "fastapi"
        entry = "src/api.py" if "src/api.py" in names else next((n for n in names if n.endswith(".py") and "api" in n.lower()), "src/api.py")
        preview_path = "/docs"
    elif "Flask(" in blob or "from flask" in blob:
        app_type = "flask"
        entry = next((n for n in names if n.endswith(".py")), "app.py")
    elif any(n.endswith(".html") for n in names) and not any(n.endswith(".py") for n in names):
        app_type = "static"
        entry = "index.html" if "index.html" in names else next(n for n in names if n.endswith(".html"))
        kind = "static"
        preview_path = "/"
    elif any(n.endswith(".py") for n in names):
        app_type = "python"
        entry = "src/api.py" if "src/api.py" in names else "src/records.py"
    return {
        "app_type": app_type,
        "entry": entry,
        "kind": kind,
        "preview_path": preview_path,
        "files": sorted(names),
    }
