from __future__ import annotations

import os
import signal
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any

from app.runtime.base import ApplicationRunner
from app.services.sandbox import assert_inside_workspace, sandbox_env
from app.services.sandbox import run_pytest


class PythonRunner(ApplicationRunner):
    name = "python"

    def install(self, root: Path) -> dict[str, Any]:
        from app.services.dependency_manager import dependency_manager

        res = dependency_manager.ensure_project_dependencies(root)
        if not res.get("ok"):
            return {
                "ok": False,
                "log": res.get("log") or "Failed to install project dependencies.",
                "executed": True,
                "missing": res.get("missing", []),
            }
        installed = res.get("installed") or []
        log_msg = f"Autonomous dependencies satisfied. Newly installed: {installed}" if installed else "Required packages already available in the sandbox interpreter."
        return {"ok": True, "log": log_msg, "executed": True, "installed": installed}

    def test(self, root: Path) -> dict[str, Any]:
        log, code, executed = run_pytest(root)
        return {"ok": executed and code == 0, "log": log, "returncode": code, "executed": executed}

    def start(self, root: Path, port: int) -> dict[str, Any]:
        work = assert_inside_workspace(root)
        try:
            from app.services.precheck import apply_static_import_repairs

            apply_static_import_repairs(work)
        except Exception:
            pass
        app_target = _uvicorn_target(work)
        if not app_target:
            raise RuntimeError("No FastAPI/Flask entrypoint found")
        log_path = work / ".sandbox_home" / "runtime.log"
        log_path.parent.mkdir(exist_ok=True)
        log_path.write_text("", encoding="utf-8")
        from app.services.dependency_manager import dependency_manager

        interpreter = dependency_manager.get_project_interpreter(work)
        cmd = [
            interpreter,
            "-m",
            "uvicorn",
            app_target,
            "--host",
            "127.0.0.1",
            "--port",
            str(port),
            "--log-level",
            "info",
        ]
        handle_log: list[str] = []

        def _pump(stream) -> None:
            try:
                for line in iter(stream.readline, ""):
                    handle_log.append(line)
                    if len(handle_log) > 400:
                        del handle_log[:80]
                    with log_path.open("a", encoding="utf-8") as fh:
                        fh.write(line)
            except Exception:
                return

        popen_kwargs: dict[str, Any] = {}
        if os.name == "nt":
            # start_new_session calls setsid and raises on Windows.
            popen_kwargs["creationflags"] = subprocess.CREATE_NEW_PROCESS_GROUP
        else:
            popen_kwargs["start_new_session"] = True
        proc = subprocess.Popen(
            cmd,
            cwd=str(work),
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            env=sandbox_env(work),
            **popen_kwargs,
        )
        if proc.stdout:
            threading.Thread(target=_pump, args=(proc.stdout,), daemon=True).start()
        return {
            "pid": proc.pid,
            "port": port,
            "cmd": cmd,
            "log_path": str(log_path),
            "log_buffer": handle_log,
            "proc": proc,
            "isolation": "restricted-subprocess",
        }

    def stop(self, handle: dict[str, Any]) -> None:
        proc = handle.get("proc")
        pid = handle.get("pid")
        if proc is not None and proc.poll() is None:
            if os.name == "nt":
                _stop_windows(proc.pid, proc)
            else:
                try:
                    os.killpg(os.getpgid(proc.pid), signal.SIGTERM)
                except Exception:
                    proc.terminate()
                try:
                    proc.wait(timeout=5)
                except Exception:
                    try:
                        os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
                    except Exception:
                        proc.kill()
        elif pid and os.name == "nt":
            _stop_windows(int(pid), None)
        elif pid:
            try:
                os.kill(int(pid), signal.SIGTERM)
            except Exception:
                pass

    def health_check(self, port: int) -> bool:
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=0.6):
                return True
        except OSError:
            return False

    def logs(self, handle: dict[str, Any]) -> str:
        path = handle.get("log_path")
        buf = handle.get("log_buffer") or []
        disk = ""
        if path and Path(path).is_file():
            disk = Path(path).read_text(encoding="utf-8", errors="replace")[-8000:]
        joined = "".join(buf)[-8000:]
        return disk or joined


def _stop_windows(pid: int, proc: subprocess.Popen | None) -> None:
    if proc is not None:
        proc.terminate()
        try:
            proc.wait(timeout=5)
            return
        except Exception:
            pass
    subprocess.run(
        ["taskkill", "/PID", str(pid), "/T", "/F"],
        check=False,
        capture_output=True,
    )
    if proc is not None:
        try:
            proc.wait(timeout=3)
        except Exception:
            proc.kill()


def frontend_page_ready(port: int, path: str = "/") -> bool:
    """True when the preview port returns a valid, non-blank interactive HTML document."""
    import urllib.request

    target = path if str(path).startswith("/") else f"/{path}"
    url = f"http://127.0.0.1:{port}{target}"
    try:
        with urllib.request.urlopen(url, timeout=2.0) as response:
            if getattr(response, "status", 200) != 200:
                return False
            raw_body = response.read(65536)
            body = raw_body.lower()
    except Exception:
        return False

    if b"<html" not in body and b"<!doctype" not in body:
        return False

    # Acceptance Gate 1: Reject empty or blank stub pages (< 400 bytes)
    if len(raw_body.strip()) < 400:
        return False

    # Acceptance Gate 2: Reject pages that are only raw prompts or stubs (e.g., <h1>Frontend Ready</h1> or <h1>Enhance...</h1>)
    if b"<h1>frontend ready</h1>" in body or b"<h1>app</h1>" in body:
        return False
    # If the page only has a single heading inside root and no stylesheets or buttons
    if (b"<div id='root'><h1>" in body or b'<div id="root"><h1>' in body) and b"<button" not in body and b"<input" not in body:
        return False

    # Acceptance Gate 3: Require presence of styles (Tailwind, <style>, or <link rel="stylesheet")
    has_styles = b"tailwindcss" in body or b"<style" in body or b'rel="stylesheet"' in body or b"rel='stylesheet'" in body or b"class=" in body
    if not has_styles:
        return False

    # Acceptance Gate 4: Require interactive or structural content (buttons, forms, cards, navigation)
    has_ui = any(token in body for token in (b"<button", b"<input", b"<form", b"<nav", b"<header", b"<section", b"class="))
    return has_ui


def wait_frontend(port: int, path: str = "/", timeout: float | None = None) -> bool:
    limit = 8.0 if timeout is None else timeout
    deadline = time.time() + limit
    while time.time() < deadline:
        if frontend_page_ready(port, path):
            return True
        time.sleep(0.15)
    return False


def wait_healthy(runner: PythonRunner, port: int, timeout: float | None = None) -> bool:
    from app.config import get_settings

    limit = timeout if timeout is not None else float(get_settings().preview_start_timeout)
    deadline = time.time() + limit
    while time.time() < deadline:
        if runner.health_check(port):
            return True
        time.sleep(0.15)
    return False


def _uvicorn_target(root: Path) -> str:
    candidates = [
        ("backend/app/main.py", "backend.app.main:app"),
        ("backend/main.py", "backend.main:app"),
        ("src/api.py", "src.api:app"),
        ("app/main.py", "app.main:app"),
        ("main.py", "main:app"),
        ("app.py", "app:app"),
    ]
    for rel, target in candidates:
        if (root / rel).is_file() and "FastAPI" in (root / rel).read_text(encoding="utf-8", errors="ignore"):
            return target
    for p in root.rglob("*.py"):
        if ".git" in p.parts or "tests" in p.parts or ".sandbox_home" in p.parts:
            continue
        text = p.read_text(encoding="utf-8", errors="ignore")
        if "FastAPI(" in text:
            mod = ".".join(p.relative_to(root).with_suffix("").parts)
            return f"{mod}:app"
    return ""
