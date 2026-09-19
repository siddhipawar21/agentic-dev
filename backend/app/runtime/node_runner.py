from __future__ import annotations

from pathlib import Path
from typing import Any

from app.runtime.base import ApplicationRunner


class NodeRunner(ApplicationRunner):
    name = "node"

    def install(self, root: Path) -> dict[str, Any]:
        return {
            "ok": False,
            "executed": False,
            "log": "Node.js install is disabled unless Docker isolation is configured. Host npm install is not permitted.",
        }

    def test(self, root: Path) -> dict[str, Any]:
        return {"ok": False, "executed": False, "log": "Node tests require a container runner."}

    def start(self, root: Path, port: int) -> dict[str, Any]:
        raise RuntimeError("Node applications start only inside Docker isolation.")

    def stop(self, handle: dict[str, Any]) -> None:
        return None

    def health_check(self, port: int) -> bool:
        return False
