from __future__ import annotations

import socket
import threading
from datetime import datetime, timezone
from typing import Any

from app.config import get_settings
from app.runtime.detect import detect_app_type
from app.runtime.docker_exec import docker_available, run_container, stop_container
from app.runtime.node_runner import NodeRunner
from app.runtime.python_runner import PythonRunner, wait_healthy
from app.runtime.static_runner import StaticRunner
from app.services.workspace import workspace_service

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
        if not sess:
            root = workspace_service.project_dir(project_id)
            detected = detect_app_type(root) if any(root.iterdir()) else {"app_type": "unknown", "files": []}
            return {
                "project_id": project_id,
                "state": "IDLE",
                "app_type": detected.get("app_type"),
                "port": None,
                "health": "stopped",
                "preview_url": None,
                "open_path": detected.get("preview_path") or "/",
                "isolation": None,
                "logs": "",
                "last_updated": None,
                "error": "",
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
        preview = f"/api/runtime/{project_id}/proxy{sess.get('open_path') or '/'}" if state in {"RUNNING", "STARTING"} else None
        return {
            "project_id": project_id,
            "state": state,
            "app_type": sess.get("app_type"),
            "port": port,
            "health": "healthy" if healthy else ("starting" if state == "STARTING" else "unhealthy"),
            "preview_url": preview,
            "open_path": sess.get("open_path") or "/",
            "isolation": sess.get("isolation"),
            "logs": self._logs_locked(sess),
            "last_updated": sess.get("last_updated"),
            "error": sess.get("error") or "",
            "docker_available": docker_available(),
            "cmd": sess.get("cmd"),
            "demo_simulated": False,
        }

    def start(self, project_id: str) -> dict[str, Any]:
        root = workspace_service.project_dir(project_id)
        detected = detect_app_type(root)
        if not detected.get("files"):
            raise FileNotFoundError("No generated files exist on disk")
        self.stop(project_id)
        port = self._alloc_port()
        now = datetime.now(timezone.utc).isoformat()
        with _lock:
            self._sessions[project_id] = {
                "state": "BUILDING",
                "app_type": detected["app_type"],
                "port": port,
                "open_path": detected.get("preview_path") or "/",
                "last_updated": now,
                "error": "",
                "isolation": None,
                "log": f"$ detect {detected['app_type']}\n",
            }
        runner = self.runner_for(detected["app_type"])
        install = runner.install(root)
        with _lock:
            sess = self._sessions[project_id]
            sess["state"] = "STARTING"
            sess["log"] = (sess.get("log") or "") + f"$ install\n{install.get('log')}\n"
            sess["last_updated"] = datetime.now(timezone.utc).isoformat()
        if detected["app_type"] in {"node", "nextjs", "vite"}:
            self._fail(project_id, "Node runners require Docker isolation, which is not active.")
            return self.status(project_id)
        if detected["app_type"] == "static":
            handle = runner.start(root, port)
            with _lock:
                sess = self._sessions[project_id]
                sess.update(handle)
                sess["state"] = "RUNNING"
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
            ok = wait_healthy(self.python, port)
            with _lock:
                sess = self._sessions[project_id]
                sess.update({k: v for k, v in handle.items() if k != "proc" or True})
                sess["handle"] = handle
                sess["isolation"] = isolation
                sess["port"] = port
                sess["cmd"] = handle.get("cmd")
                if ok:
                    sess["state"] = "RUNNING"
                    sess["error"] = ""
                    sess["log"] = (sess.get("log") or "") + f"$ start {isolation} 127.0.0.1:{port}\nApplication started.\n"
                else:
                    sess["state"] = "FAILED"
                    sess["error"] = "Process started but health check on 127.0.0.1 failed."
                sess["last_updated"] = datetime.now(timezone.utc).isoformat()
        except Exception as exc:  # noqa: BLE001
            self._fail(project_id, str(exc))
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

    def _fail(self, project_id: str, error: str) -> None:
        with _lock:
            sess = self._sessions.get(project_id)
            if not sess:
                return
            sess["state"] = "FAILED"
            sess["error"] = error
            sess["log"] = (sess.get("log") or "") + f"ERROR: {error}\n"
            sess["last_updated"] = datetime.now(timezone.utc).isoformat()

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
        raise RuntimeError("No preview ports remaining in the allocated range")


runtime_service = RuntimeService()
