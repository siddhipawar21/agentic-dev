from __future__ import annotations

from pathlib import Path
from typing import Any

from app.runtime.detect import detect_app_type
from app.runtime.service import runtime_service
from app.services.workspace import workspace_service


class ProjectRunner:
    """Project-type-aware execution facade used by the workflow and preview APIs."""

    def __init__(self, project_id: str) -> None:
        self.project_id = project_id
        self.root = workspace_service.project_dir(project_id)
        self.detected = detect_app_type(self.root) if self.root.exists() else {"app_type": "unknown"}
        self.app_type = str(self.detected.get("app_type") or "unknown")
        self._inner = runtime_service.runner_for(self.app_type)

    def prepare(self) -> dict[str, Any]:
        files = workspace_service.existing_files(self.project_id)
        return {
            "project_id": self.project_id,
            "project_path": str(self.root),
            "app_type": self.app_type,
            "files": files,
            "entry": self.detected.get("entry"),
            "ok": bool(files),
        }

    def install_dependencies(self) -> dict[str, Any]:
        return self._inner.install(self.root)

    def run_tests(self) -> dict[str, Any]:
        return self._inner.test(self.root)

    def start(self, force: bool = False, run_id: str | None = None) -> dict[str, Any]:
        return runtime_service.start(self.project_id, force=force, run_id=run_id)

    def stop(self) -> dict[str, Any]:
        return runtime_service.stop(self.project_id)

    def restart(self) -> dict[str, Any]:
        return runtime_service.restart(self.project_id)

    def health_check(self) -> bool:
        status = runtime_service.status(self.project_id)
        return status.get("health") == "healthy"

    def get_logs(self) -> str:
        return runtime_service.logs(self.project_id)

    def get_status(self) -> dict[str, Any]:
        return runtime_service.status(self.project_id)


class ProjectProcessManager:
    """Owns generated-application process lifecycle. Frontend must not restart blindly."""

    def start(self, project_id: str, *, force: bool = False, run_id: str | None = None) -> dict[str, Any]:
        return runtime_service.start(project_id, force=force, run_id=run_id)

    def stop(self, project_id: str) -> dict[str, Any]:
        return runtime_service.stop(project_id)

    def restart(self, project_id: str) -> dict[str, Any]:
        return runtime_service.restart(project_id)

    def health_check(self, project_id: str) -> bool:
        return runtime_service.status(project_id).get("health") == "healthy"

    def get_logs(self, project_id: str) -> str:
        return runtime_service.logs(project_id)

    def get_status(self, project_id: str) -> dict[str, Any]:
        return runtime_service.status(project_id)


process_manager = ProjectProcessManager()
