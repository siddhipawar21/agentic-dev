from __future__ import annotations

from abc import ABC, abstractmethod
from pathlib import Path
from typing import Any


class ApplicationRunner(ABC):
    name: str = "runner"

    @abstractmethod
    def install(self, root: Path) -> dict[str, Any]:
        raise NotImplementedError

    @abstractmethod
    def test(self, root: Path) -> dict[str, Any]:
        raise NotImplementedError

    @abstractmethod
    def start(self, root: Path, port: int) -> dict[str, Any]:
        raise NotImplementedError

    @abstractmethod
    def stop(self, handle: dict[str, Any]) -> None:
        raise NotImplementedError

    @abstractmethod
    def health_check(self, port: int) -> bool:
        raise NotImplementedError

    def detect_port(self, handle: dict[str, Any]) -> int | None:
        return handle.get("port")

    def logs(self, handle: dict[str, Any]) -> str:
        return str(handle.get("log") or "")
