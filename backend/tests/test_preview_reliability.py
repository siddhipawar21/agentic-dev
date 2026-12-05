"""Preview startup checks. Runners are mocked and no server process is launched."""

from __future__ import annotations

import pytest

from app.runtime.service import PreviewStartError, RuntimeService, classify_preview_failure
from app.services.workspace import workspace_service


class _Proc:
    def __init__(self, code: int | None = None) -> None:
        self.code = code

    def poll(self):
        return self.code


class _Runner:
    def __init__(self) -> None:
        self.started = 0
        self.install_result = {"ok": True, "log": "packages already available"}
        self.start_error: Exception | None = None
        self.proc = _Proc(None)
        self.healthy = True
        self.log_text = ""

    def install(self, root):
        del root
        return self.install_result

    def start(self, root, port):
        del root
        self.started += 1
        if self.start_error:
            raise self.start_error
        return {
            "pid": 4242,
            "port": port,
            "cmd": ["python", "-m", "uvicorn", "src.api:app"],
            "proc": self.proc,
            "isolation": "restricted-subprocess",
            "log_buffer": [self.log_text],
        }

    def health_check(self, port):
        del port
        return self.healthy

    def stop(self, handle):
        del handle

    def logs(self, handle):
        del handle
        return self.log_text


def _service(monkeypatch) -> tuple[RuntimeService, _Runner]:
    monkeypatch.setattr("app.runtime.service.docker_available", lambda: False)
    monkeypatch.setattr("app.runtime.service.wait_healthy", lambda runner, port, timeout=None: runner.health_check(port))
    service = RuntimeService()
    runner = _Runner()
    service.python = runner
    return service, runner


def _fastapi(project_id: str) -> None:
    workspace_service.write_file(
        project_id,
        "src/api.py",
        "from fastapi import FastAPI\napp = FastAPI()\n",
    )
    workspace_service.write_file(project_id, "requirements.txt", "fastapi\nuvicorn\n")


def test_successful_preview_exposes_a_url_only_after_health(monkeypatch):
    service, runner = _service(monkeypatch)
    _fastapi("preview-ok")
    status = service.start("preview-ok", run_id="run-preview-ok")
    assert runner.started == 1
    assert status["state"] == "RUNNING"
    assert status["health"] == "healthy"
    assert status["pid"] == 4242
    assert status["port"]
    assert status["preview_url"] == "/api/runtime/preview-ok/proxy/docs"
    again = service.status("preview-ok")
    assert again["preview_url"] == status["preview_url"]
    assert again["state"] == "RUNNING"
    service.stop("preview-ok")


def test_missing_files_block_preview_startup(monkeypatch):
    service, runner = _service(monkeypatch)
    with pytest.raises(FileNotFoundError):
        service.start("preview-empty")
    assert runner.started == 0


def test_missing_entry_point_is_reported(monkeypatch):
    service, runner = _service(monkeypatch)
    workspace_service.write_file("preview-no-entry", "README.md", "notes\n")
    with pytest.raises(PreviewStartError) as caught:
        service.start("preview-no-entry")
    assert caught.value.category == "unsupported_runtime"
    assert runner.started == 0


def test_invalid_import_is_not_marked_ready(monkeypatch):
    service, runner = _service(monkeypatch)
    _fastapi("preview-import")
    runner.start_error = RuntimeError("ImportError: cannot import name app")
    status = service.start("preview-import")
    assert status["state"] == "FAILED"
    assert status["health"] != "healthy"
    assert status["preview_url"] is None
    assert status["failure_category"] == "invalid_import"
    assert "import" in status["error"].lower()


def test_missing_dependency_does_not_launch_the_process(monkeypatch):
    service, runner = _service(monkeypatch)
    _fastapi("preview-deps")
    runner.install_result = {"ok": False, "log": "Refusing host pip install of ['fastapi']"}
    status = service.start("preview-deps")
    assert runner.started == 0
    assert status["state"] == "FAILED"
    assert status["failure_category"] == "missing_dependency"
    assert status["preview_url"] is None


def test_port_allocation_failure(monkeypatch):
    service, _runner = _service(monkeypatch)
    _fastapi("preview-ports")
    service._used_ports = set(range(46100, 46250))
    with pytest.raises(PreviewStartError) as caught:
        service.start("preview-ports")
    assert caught.value.category == "port_allocation"


def test_health_timeout_does_not_publish_a_url(monkeypatch):
    service, runner = _service(monkeypatch)
    _fastapi("preview-timeout")
    runner.healthy = False
    status = service.start("preview-timeout")
    assert status["state"] == "FAILED"
    assert status["failure_category"] == "health_timeout"
    assert status["preview_url"] is None
    assert "health check" in status["error"].lower()


def test_process_exit_is_distinct_from_a_timeout(monkeypatch):
    service, runner = _service(monkeypatch)
    _fastapi("preview-exit")
    runner.healthy = False
    runner.proc = _Proc(1)
    runner.log_text = "process exited\n"
    status = service.start("preview-exit")
    assert status["failure_category"] == "process_terminated"
    assert status["preview_url"] is None


def test_healthy_preview_is_not_started_twice(monkeypatch):
    service, runner = _service(monkeypatch)
    _fastapi("preview-once")
    first = service.start("preview-once")
    second = service.start("preview-once")
    assert runner.started == 1
    assert second["port"] == first["port"]
    assert second["preview_url"] == first["preview_url"]
    service.stop("preview-once")


def test_failure_categories_stay_specific():
    assert classify_preview_failure("No FastAPI/Flask entrypoint found") == "missing_entry"
    assert classify_preview_failure("Refusing host pip install of fastapi") == "missing_dependency"
    assert classify_preview_failure("", "ModuleNotFoundError: No module named fastapi") == "missing_dependency"
    assert classify_preview_failure("Address already in use") == "port_allocation"


def test_backend_only_preview_keeps_the_api_explorer(monkeypatch):
    service, _runner = _service(monkeypatch)
    _fastapi("preview-api-only")
    status = service.start("preview-api-only")
    assert status["state"] == "RUNNING"
    assert status["preview_target"] == "api"
    assert status["has_frontend"] is False
    assert status["preview_url"].endswith("/docs")
    assert status["frontend_status"] == "unavailable"
    assert status["backend_status"] == "healthy"
    assert status["backend_url"].endswith("/docs")
    service.stop("preview-api-only")


def test_missing_frontend_files_do_not_pretend_to_be_a_page(monkeypatch):
    service, _runner = _service(monkeypatch)
    _fastapi("preview-no-page")
    status = service.start("preview-no-page")
    assert status["preview_target"] == "api"
    assert "/docs" in status["preview_url"]
    service.stop("preview-no-page")


def test_frontend_only_preview_serves_the_page(monkeypatch):
    service, _runner = _service(monkeypatch)
    workspace_service.write_file("preview-html", "index.html", "<!doctype html><html><body>Hello</body></html>\n")
    status = service.start("preview-html")
    assert status["app_type"] == "static"
    assert status["state"] == "RUNNING"
    assert status["preview_target"] == "frontend"
    assert status["frontend_status"] == "healthy"
    assert status["preview_url"].endswith("/proxy/")
    assert "/docs" not in status["preview_url"]
    service.stop("preview-html")


def test_fullstack_preview_selects_the_frontend_and_keeps_api_docs(monkeypatch):
    monkeypatch.setattr("app.runtime.service.wait_frontend", lambda port, path="/", timeout=None: True)
    service, runner = _service(monkeypatch)
    _fastapi("preview-stack")
    workspace_service.write_file(
        "preview-stack",
        "static/index.html",
        "<!doctype html><html><body>Dashboard</body></html>\n",
    )
    status = service.start("preview-stack")
    assert runner.started == 1
    assert status["state"] == "RUNNING"
    assert status["preview_target"] == "frontend"
    assert status["preview_url"].endswith("/proxy/")
    assert "/docs" not in status["preview_url"]
    assert status["frontend_url"].endswith("/")
    assert status["backend_url"].endswith("/docs")
    assert status["frontend_status"] == "healthy"
    assert status["backend_status"] == "healthy"
    service.stop("preview-stack")


def test_invalid_package_json_does_not_start(monkeypatch):
    service, runner = _service(monkeypatch)
    workspace_service.write_file("preview-bad-package", "package.json", "{not json")
    with pytest.raises(PreviewStartError) as caught:
        service.start("preview-bad-package")
    assert caught.value.category == "invalid_package"
    assert runner.started == 0


def test_frontend_startup_failure_is_not_marked_running(monkeypatch):
    monkeypatch.setattr("app.runtime.service.wait_frontend", lambda port, path="/", timeout=None: False)
    service, _runner = _service(monkeypatch)
    _fastapi("preview-front-fail")
    workspace_service.write_file("preview-front-fail", "static/index.html", "<!doctype html><html></html>\n")
    status = service.start("preview-front-fail")
    assert status["state"] == "FAILED"
    assert status["failure_category"] == "frontend_startup"
    assert status["preview_url"] is None
    assert status["frontend_status"] == "failed"
    service.stop("preview-front-fail")


def test_preview_restart_starts_a_new_process(monkeypatch):
    service, runner = _service(monkeypatch)
    _fastapi("preview-restart")
    service.start("preview-restart")
    again = service.restart("preview-restart")
    assert runner.started == 2
    assert again["state"] == "RUNNING"
    service.stop("preview-restart")


def test_preview_stop_clears_the_session_and_port(monkeypatch):
    service, _runner = _service(monkeypatch)
    _fastapi("preview-stop")
    started = service.start("preview-stop")
    port = started["port"]
    stopped = service.stop("preview-stop")
    assert stopped["state"] == "IDLE"
    assert port not in service._used_ports
    assert service.session("preview-stop") is None
