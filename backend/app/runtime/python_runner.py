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
        req = root / "requirements.txt"
        if not req.is_file():
            return {"ok": True, "log": "No requirements.txt; using sandbox interpreter packages.", "executed": False}
        text = req.read_text(encoding="utf-8", errors="replace")
        needed = [ln.strip().split("==")[0].split(">=")[0].strip().lower() for ln in text.splitlines() if ln.strip() and not ln.startswith("#")]
        missing = []
        mapping = {"fastapi": "fastapi", "uvicorn": "uvicorn", "pytest": "pytest", "flask": "flask", "pydantic": "pydantic"}
        for pkg in needed:
            key = mapping.get(pkg, pkg)
            try:
                __import__(key.replace("-", "_"))
            except Exception:
                missing.append(pkg)
        if missing:
            return {
                "ok": False,
                "log": f"Refusing host pip install of {missing}. Packages must already be present in the sandbox or a Docker image.",
                "executed": False,
                "missing": missing,
            }
        return {"ok": True, "log": "Required packages already available in the sandbox interpreter.", "executed": True}

    def test(self, root: Path) -> dict[str, Any]:
        log, code, executed = run_pytest(root)
        return {"ok": executed and code == 0, "log": log, "returncode": code, "executed": executed}

    def start(self, root: Path, port: int) -> dict[str, Any]:
        work = assert_inside_workspace(root)
        app_target = _uvicorn_target(work)
        if not app_target:
            raise RuntimeError("No FastAPI/Flask entrypoint found")
        log_path = work / ".sandbox_home" / "runtime.log"
        log_path.parent.mkdir(exist_ok=True)
        log_path.write_text("", encoding="utf-8")
        cmd = [
            sys.executable,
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

        proc = subprocess.Popen(
            cmd,
            cwd=str(work),
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            env=sandbox_env(work),
            start_new_session=True,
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
        ("src/api.py", "src.api:app"),
        ("app/main.py", "app.main:app"),
        ("main.py", "main:app"),
    ]
    for rel, target in candidates:
        if (root / rel).is_file() and "FastAPI" in (root / rel).read_text(encoding="utf-8", errors="ignore"):
            return target
    for p in root.rglob("*.py"):
        if ".git" in p.parts or "tests" in p.parts:
            continue
        text = p.read_text(encoding="utf-8", errors="ignore")
        if "FastAPI(" in text:
            mod = ".".join(p.relative_to(root).with_suffix("").parts)
            return f"{mod}:app"
    return ""
