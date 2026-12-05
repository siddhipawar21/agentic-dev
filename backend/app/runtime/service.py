from __future__ import annotations

import socket
import threading
from datetime import datetime, timezone
from typing import Any

from app.config import get_settings
from app.runtime.detect import detect_app_type
from app.runtime.docker_exec import docker_available, run_container, stop_container
from app.runtime.node_runner import NodeRunner
from app.runtime.python_runner import PythonRunner, wait_frontend, wait_healthy
from app.runtime.static_runner import StaticRunner
from app.services.workspace import workspace_service
from app.utils.security import redact_sensitive

_PORT_MIN = 46100
_PORT_MAX = 46249
_lock = threading.Lock()


class PreviewStartError(RuntimeError):
    def __init__(self, category: str, message: str) -> None:
        super().__init__(message)
        self.category = category


def assess_preview_project(root) -> tuple[bool, str, str]:
    """Return whether a generated project can be started, plus a category and message."""
    if not root.exists():
        return False, "invalid_project", "The project directory does not exist."
    detected = detect_app_type(root)
    if not detected.get("files"):
        return False, "invalid_project", "No generated files exist on disk."
    app_type = str(detected.get("app_type") or "unknown")
    if detected.get("package_valid") is False and app_type in {"unknown", "node", "nextjs", "vite"}:
        return False, "invalid_package", "package.json is not valid JSON."
    if app_type == "unknown":
        return False, "unsupported_runtime", "This project does not have a supported application entry point."
    entry = str(detected.get("entry") or "")
    if entry and not (root / entry).is_file():
        return False, "missing_entry", f"Missing entry point: {entry} was not generated."
    return True, "", ""


def _service_fields(sess: dict[str, Any], *, health: str, port: Any, app_url: str | None, state: str) -> dict[str, Any]:
    has_frontend = bool(sess.get("has_frontend"))
    target = str(sess.get("preview_target") or ("frontend" if has_frontend else "api"))
    app_type = str(sess.get("app_type") or "")
    backendish = app_type in {"fastapi", "flask", "python"}
    ready = health == "healthy" and state in {"RUNNING", "STARTING"}
    frontend_url = app_url if has_frontend and ready and app_url else None
    backend_url = None
    if backendish and port and ready:
        backend_url = f"http://127.0.0.1:{int(port)}/docs" if app_type == "fastapi" else f"http://127.0.0.1:{int(port)}"
    if app_type == "static" and ready:
        frontend_status = "healthy"
    elif has_frontend:
        frontend_status = sess.get("frontend_status") or ("healthy" if ready else ("failed" if state == "FAILED" else "starting" if state == "STARTING" else "stopped"))
    else:
        frontend_status = "unavailable"
    if backendish:
        backend_status = "healthy" if ready else ("failed" if state == "FAILED" else "starting" if state == "STARTING" else "stopped")
    else:
        backend_status = "unavailable"
    return {
        "preview_target": target,
        "has_frontend": has_frontend or app_type == "static",
        "frontend_url": frontend_url,
        "backend_url": backend_url,
        "frontend_status": frontend_status,
        "backend_status": backend_status,
    }


def classify_preview_failure(message: str, logs: str = "") -> str:
    blob = f"{message}\n{logs}".lower()
    if "frontend" in blob:
        return "frontend_startup"
    if "no module named" in blob or "modulenotfounderror" in blob or "refusing host pip install" in blob:
        return "missing_dependency"
    if "importerror" in blob or "cannot import" in blob or "invalid application import" in blob:
        return "invalid_import"
    if "entrypoint" in blob or "entry point" in blob:
        return "missing_entry"
    if "port allocation" in blob or "no preview port" in blob or "address already in use" in blob:
        return "port_allocation"
    if "health check" in blob or "timed out" in blob:
        return "health_timeout"
    if "exited" in blob or "terminated" in blob:
        return "process_terminated"
    if "unsupported" in blob:
        return "unsupported_runtime"
    if "no generated files" in blob or "project directory" in blob:
        return "invalid_project"
    return "infrastructure"

_PORT_MIN = 46100
_PORT_MAX = 46249
_lock = threading.Lock()


class RuntimeService:
    def __init__(self) -> None:
        self._sessions: dict[str, dict[str, Any]] = {}
        self._used_ports: set[int] = set()
        self.python = PythonRunner()
        self.node = NodeRunner()
        self.static = StaticRunner()

    def runner_for(self, app_type: str):
        if app_type in {"fastapi", "flask", "python"}:
            return self.python
        if app_type in {"node", "nextjs", "vite"}:
            return self.node
        if app_type == "static":
            return self.static
        return self.python

    def status(self, project_id: str) -> dict[str, Any]:
        with _lock:
            sess = self._sessions.get(project_id)
        root = workspace_service.project_dir(project_id)
        blob = ""
        try:
            main_p = root / "backend" / "main.py"
            if not main_p.is_file():
                main_p = root / "main.py"
            if main_p.is_file():
                blob = main_p.read_text(encoding="utf-8", errors="ignore")[:2000]
        except Exception:
            pass
        from app.services.file_contracts import _derive_project_identity
        ident = _derive_project_identity(None, blob or project_id)
        clean_title = ident["title"]

        if not sess:
            detected = detect_app_type(root) if any(root.iterdir()) else {"app_type": "unknown", "files": []}
            return {
                "project_id": project_id,
                "title": clean_title,
                "service": clean_title,
                "project_name": clean_title,
                "state": "IDLE",
                "app_type": detected.get("app_type"),
                "port": None,
                "health": "stopped",
                "preview_url": None,
                "open_path": detected.get("preview_path") or "/",
                "preview_target": detected.get("preview_target") or "api",
                "has_frontend": bool(detected.get("has_frontend")),
                "frontend_url": None,
                "backend_url": None,
                "frontend_status": "unavailable" if not detected.get("has_frontend") else "stopped",
                "backend_status": "stopped",
                "isolation": None,
                "logs": "",
                "last_updated": None,
                "error": "",
                "failure_category": "",
                "docker_available": docker_available(),
                "demo_simulated": False,
            }
        healthy = False
        port = sess.get("port")
        if port:
            healthy = self.python.health_check(int(port))
        elif sess.get("app_type") == "static":
            healthy = True
        state = sess.get("state") or "RUNNING"
        if state == "RUNNING" and port and not healthy:
            state = "FAILED"
        preview = f"/api/runtime/{project_id}/proxy{sess.get('open_path') or '/'}" if state in {"RUNNING", "STARTING"} and healthy else None
        if state in {"RUNNING", "STARTING"} and not healthy and port:
            preview = None
        health = "healthy" if healthy else ("starting" if state == "STARTING" else "unhealthy")
        if sess.get("lifecycle") == "FAILED" or state == "FAILED":
            health = "unhealthy"
        open_path = sess.get("open_path") or "/"
        app_url = None
        if health == "healthy" and port:
            suffix = open_path if str(open_path).startswith("/") else f"/{open_path}"
            app_url = f"http://127.0.0.1:{int(port)}{suffix}"
        return {
            "project_id": project_id,
            "title": clean_title,
            "service": clean_title,
            "project_name": clean_title,
            "run_id": sess.get("run_id"),
            "state": state,
            "lifecycle": sess.get("lifecycle") or state,
            "app_type": sess.get("app_type"),
            "port": port,
            "pid": sess.get("pid") or (sess.get("handle") or {}).get("pid"),
            "health": health,
            "preview_url": preview if health == "healthy" else None,
            "app_url": app_url,
            "open_path": open_path,
            **_service_fields(sess, health=health, port=port, app_url=app_url, state=state),
            "isolation": sess.get("isolation"),
            "logs": self._logs_locked(sess),
            "last_updated": sess.get("last_updated"),
            "error": sess.get("error") or "",
            "failure_category": sess.get("failure_category") or "",
            "docker_available": docker_available(),
            "execution_mode": "DOCKER_MODE" if sess.get("isolation") == "docker" else "RESTRICTED_LOCAL_MODE",
            "cmd": sess.get("cmd"),
            "demo_simulated": False,
        }

    def restart(self, project_id: str) -> dict[str, Any]:
        self.stop(project_id)
        return self.start(project_id, force=True)

    def start(self, project_id: str, *, force: bool = False, run_id: str | None = None) -> dict[str, Any]:
        logger = __import__("logging").getLogger(__name__)
        if not force:
            reused = self._reuse_if_healthy(project_id)
            if reused:
                logger.info("preview reuse project_id=%s port=%s pid=%s", project_id, reused.get("port"), reused.get("pid"))
                return reused
        elif self._sessions.get(project_id):
            self.stop(project_id)
        root = workspace_service.project_dir(project_id)
        eligible, category, reason = assess_preview_project(root)
        if not eligible:
            if category == "invalid_project":
                raise FileNotFoundError(reason)
            raise PreviewStartError(category, reason)
        detected = detect_app_type(root)
        try:
            port = self._alloc_port()
        except RuntimeError as exc:
            raise PreviewStartError("port_allocation", "Port allocation failed: no preview port is available.") from exc
        logger.info(
            "preview start project_id=%s run_id=%s app_type=%s port=%s timeout=%s",
            project_id,
            run_id,
            detected.get("app_type"),
            port,
            get_settings().preview_start_timeout,
        )
        now = datetime.now(timezone.utc).isoformat()
        with _lock:
            self._sessions[project_id] = {
                "state": "STARTING",
                "lifecycle": "STARTING",
                "app_type": detected["app_type"],
                "port": port,
                "run_id": run_id,
                "open_path": detected.get("preview_path") or "/",
                "preview_target": detected.get("preview_target") or "api",
                "has_frontend": bool(detected.get("has_frontend")),
                "last_updated": now,
                "error": "",
                "isolation": None,
                "log": f"$ detect {detected['app_type']}\n",
            }
        runner = self.runner_for(detected["app_type"])
        try:
            from app.services.precheck import apply_static_import_repairs

            apply_static_import_repairs(root)
        except Exception as repair_exc:
            logger.debug("Autonomous precheck repair before start: %s", repair_exc)
        install = runner.install(root)
        with _lock:
            sess = self._sessions[project_id]
            sess["state"] = "STARTING"
            sess["lifecycle"] = "STARTING"
            sess["log"] = (sess.get("log") or "") + f"$ install\n{install.get('log')}\n"
            sess["last_updated"] = datetime.now(timezone.utc).isoformat()
        if detected["app_type"] in {"node", "nextjs", "vite"}:
            self._fail(project_id, "Node runners require Docker isolation, which is not active.", "unsupported_runtime")
            return self.status(project_id)
        if detected["app_type"] == "static":
            handle = runner.start(root, port)
            with _lock:
                sess = self._sessions[project_id]
                sess.update(handle)
                sess["state"] = "RUNNING"
                sess["lifecycle"] = "HEALTHY"
                sess["isolation"] = "static-proxy"
                sess["port"] = None
                self._used_ports.discard(port)
            return self.status(project_id)
        settings = get_settings()
        handle: dict[str, Any]
        isolation = "restricted-subprocess"
        try:
            if docker_available() and settings.prefer_docker:
                try:
                    handle = run_container(root, port)
                    isolation = "docker"
                except Exception as docker_exc:  # noqa: BLE001
                    if not install.get("ok"):
                        raise RuntimeError(f"Docker start failed ({docker_exc}); sandbox install also failed") from docker_exc
                    handle = runner.start(root, port)
                    isolation = handle.get("isolation") or "restricted-subprocess"
                    handle["log"] = f"Docker unavailable/failed ({docker_exc}); using restricted local sandbox.\n" + str(handle.get("log") or "")
            else:
                if not install.get("ok"):
                    raise RuntimeError(install.get("log") or "install failed")
                handle = runner.start(root, port)
                isolation = handle.get("isolation") or "restricted-subprocess"
            with _lock:
                sess = self._sessions[project_id]
                sess.update({k: v for k, v in handle.items() if k != "proc" or True})
                sess["handle"] = handle
                sess["isolation"] = isolation
                sess["port"] = port
                sess["pid"] = handle.get("pid")
                sess["cmd"] = handle.get("cmd")
                sess["lifecycle"] = "PROCESS_STARTED"
                sess["log"] = (sess.get("log") or "") + f"$ process started pid={handle.get('pid')} port={port}\n"
            logger.info("preview process_started project_id=%s pid=%s port=%s cmd=%s", project_id, handle.get("pid"), port, handle.get("cmd"))
            with _lock:
                self._sessions[project_id]["lifecycle"] = "WAITING_FOR_HEALTH"
            ok = wait_healthy(self.python, port)
            frontend_failed = False
            if ok and detected.get("preview_target") == "frontend":
                if not wait_frontend(port, str(detected.get("preview_path") or "/")):
                    ok = False
                    frontend_failed = True
            with _lock:
                sess = self._sessions[project_id]
                logs = self._logs_locked(sess)
                proc = (sess.get("handle") or {}).get("proc")
                exited = proc is not None and getattr(proc, "poll", lambda: None)() is not None
                if ok and not exited:
                    sess["state"] = "RUNNING"
                    sess["lifecycle"] = "HEALTHY"
                    sess["error"] = ""
                    sess["failure_category"] = ""
                    sess["frontend_status"] = "healthy" if detected.get("has_frontend") else "unavailable"
                    sess["log"] = (sess.get("log") or "") + f"$ start {isolation} 127.0.0.1:{port}\nApplication started.\n"
                    logger.info("preview healthy project_id=%s port=%s", project_id, port)
                else:
                    if frontend_failed:
                        message = "The frontend did not become ready."
                        failure = "frontend_startup"
                        sess["frontend_status"] = "failed"
                    elif exited:
                        message = "The preview process exited before it became ready."
                        failure = classify_preview_failure(message, logs)
                        if failure == "infrastructure":
                            failure = "process_terminated"
                        sess["frontend_status"] = "failed" if detected.get("has_frontend") else "unavailable"
                    else:
                        message = "The preview process started, but the health check timed out."
                        failure = classify_preview_failure(logs, "")
                        if failure == "infrastructure":
                            failure = "health_timeout"
                        sess["frontend_status"] = "failed" if detected.get("has_frontend") else "unavailable"
                    sess["state"] = "FAILED"
                    sess["lifecycle"] = "FAILED"
                    sess["failure_category"] = failure
                    sess["error"] = redact_sensitive(message)
                    sess["log"] = (sess.get("log") or "") + f"HEALTH CHECK FAILED\n{logs[-2000:]}\n"
                    logger.warning("preview health failed project_id=%s port=%s category=%s", project_id, port, failure)
                sess["last_updated"] = datetime.now(timezone.utc).isoformat()
        except Exception as exc:  # noqa: BLE001
            category = getattr(exc, "category", None) or classify_preview_failure(str(exc))
            self._fail(project_id, str(exc), category)
            if port:
                self._used_ports.discard(port)
        return self.status(project_id)

    def stop(self, project_id: str) -> dict[str, Any]:
        with _lock:
            sess = self._sessions.pop(project_id, None)
        if not sess:
            return self.status(project_id)
        handle = sess.get("handle") or sess
        if sess.get("isolation") == "docker":
            stop_container(handle)
        else:
            try:
                self.python.stop(handle)
            except Exception:
                pass
        port = sess.get("port")
        if port:
            with _lock:
                self._used_ports.discard(int(port))
        return self.status(project_id)

    def stop_all(self) -> None:
        for pid in list(self._sessions):
            self.stop(pid)

    def logs(self, project_id: str) -> str:
        with _lock:
            sess = self._sessions.get(project_id)
            if not sess:
                return ""
            return self._logs_locked(sess)

    def session(self, project_id: str) -> dict[str, Any] | None:
        with _lock:
            return self._sessions.get(project_id)

    def registered_port(self, project_id: str) -> int | None:
        with _lock:
            sess = self._sessions.get(project_id)
            if not sess or sess.get("state") not in {"RUNNING", "STARTING"}:
                return None
            port = sess.get("port")
            return int(port) if port else None

    def static_root(self, project_id: str) -> str | None:
        with _lock:
            sess = self._sessions.get(project_id)
            if sess and sess.get("app_type") == "static":
                return sess.get("static_root")
        return None

    def _logs_locked(self, sess: dict[str, Any]) -> str:
        handle = sess.get("handle") or sess
        extra = ""
        try:
            extra = self.python.logs(handle)
        except Exception:
            extra = ""
        return ((sess.get("log") or "") + extra)[-12000:]

    def _fail(self, project_id: str, error: str, category: str = "infrastructure") -> None:
        with _lock:
            sess = self._sessions.get(project_id)
            if not sess:
                return
            sess["state"] = "FAILED"
            sess["lifecycle"] = "FAILED"
            sess["failure_category"] = category or classify_preview_failure(error)
            sess["error"] = redact_sensitive(error)
            sess["log"] = (sess.get("log") or "") + f"ERROR: {sess['error']}\n"
            sess["last_updated"] = datetime.now(timezone.utc).isoformat()

    def _reuse_if_healthy(self, project_id: str) -> dict[str, Any] | None:
        with _lock:
            sess = self._sessions.get(project_id)
        if not sess:
            return None
        handle = sess.get("handle") or {}
        proc = handle.get("proc")
        alive = proc is not None and getattr(proc, "poll", lambda: 0)() is None
        port = sess.get("port")
        if sess.get("state") in {"STARTING", "BUILDING"}:
            return self.status(project_id)
        if alive and port and self.python.health_check(int(port)):
            with _lock:
                sess["state"] = "RUNNING"
                sess["lifecycle"] = "HEALTHY"
                sess["error"] = ""
            return self.status(project_id)
        if sess.get("app_type") == "static" and sess.get("state") == "RUNNING":
            return self.status(project_id)
        self.stop(project_id)
        return None

    def _alloc_port(self) -> int:
        with _lock:
            for port in range(_PORT_MIN, _PORT_MAX + 1):
                if port in self._used_ports:
                    continue
                with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
                    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                    try:
                        sock.bind(("127.0.0.1", port))
                    except OSError:
                        continue
                self._used_ports.add(port)
                return port
        raise PreviewStartError("port_allocation", "Port allocation failed: no preview port is available.")


runtime_service = RuntimeService()
