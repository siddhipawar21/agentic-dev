from __future__ import annotations

from pathlib import Path
from typing import Any

from app.runtime.base import ApplicationRunner


class StaticRunner(ApplicationRunner):
    name = "static"

    def install(self, root: Path) -> dict[str, Any]:
        return {"ok": True, "executed": False, "log": "Static files do not require install."}

    def test(self, root: Path) -> dict[str, Any]:
        html = list(root.rglob("*.html"))
        return {"ok": bool(html), "executed": True, "log": f"{len(html)} HTML file(s) on disk."}

    def start(self, root: Path, port: int) -> dict[str, Any]:
        return {"port": None, "static_root": str(root), "isolation": "static-proxy", "log": "Served through the platform reverse proxy."}

    def stop(self, handle: dict[str, Any]) -> None:
        return None

    def health_check(self, port: int) -> bool:
        return True
