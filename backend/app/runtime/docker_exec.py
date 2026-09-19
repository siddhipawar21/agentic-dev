from __future__ import annotations

import shutil
import subprocess
from pathlib import Path
from typing import Any

from app.config import get_settings


def docker_available() -> bool:
    if not shutil.which("docker"):
        return False
    try:
        proc = subprocess.run(["docker", "info"], capture_output=True, text=True, timeout=8, check=False)
        return proc.returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def run_container(root: Path, port: int, image: str | None = None) -> dict[str, Any]:
    settings = get_settings()
    img = image or settings.docker_sandbox_image
    name = f"aegis-{root.name[:12]}-{port}"
    cmd = [
        "docker",
        "run",
        "-d",
        "--rm",
        "--name",
        name,
        "--memory",
        "256m",
        "--cpus",
        "0.5",
        "--pids-limit",
        "64",
        "-p",
        f"127.0.0.1:{port}:{port}",
        "-v",
        f"{root}:/work:ro",
        "-w",
        "/work",
        img,
        "python",
        "-m",
        "uvicorn",
        "src.api:app",
        "--host",
        "0.0.0.0",
        "--port",
        str(port),
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=60, check=False)
    if proc.returncode != 0:
        raise RuntimeError(proc.stderr or proc.stdout or "docker run failed")
    return {
        "container": proc.stdout.strip(),
        "name": name,
        "port": port,
        "isolation": "docker",
        "cmd": cmd,
        "log": proc.stdout + proc.stderr,
    }


def stop_container(handle: dict[str, Any]) -> None:
    name = handle.get("name") or handle.get("container")
    if not name:
        return
    subprocess.run(["docker", "rm", "-f", str(name)], capture_output=True, timeout=20, check=False)
