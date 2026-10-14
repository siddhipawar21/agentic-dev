"""Restricted subprocess execution for generated workspaces."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

from app.config import get_settings
from app.utils.paths import PathTraversalError


class SandboxError(RuntimeError):
    pass


def assert_inside_workspace(path: Path) -> Path:
    root = get_settings().workspace_root.resolve()
    resolved = path.resolve()
    try:
        resolved.relative_to(root)
    except ValueError as exc:
        raise SandboxError("Execution path is outside the generated-projects workspace") from exc
    return resolved


def _host_pytest_path() -> str:
    """Directory that contains the pytest package so -m pytest works without leaking the full user env."""
    try:
        import pytest as pytest_mod

        return str(Path(pytest_mod.__file__).resolve().parent.parent)
    except Exception:
        return ""


def sandbox_env(cwd: Path) -> dict[str, str]:
    home = cwd / ".sandbox_home"
    home.mkdir(exist_ok=True)
    path = os.environ.get("PATH", "/usr/bin:/bin")
    pythonpath = [str(cwd)]
    pytest_site = _host_pytest_path()
    if pytest_site:
        pythonpath.append(pytest_site)
    env = {
        "PATH": path,
        "PYTHONPATH": os.pathsep.join(pythonpath),
        "PYTHONDONTWRITEBYTECODE": "1",
        "PYTHONNOUSERSITE": "1",
        "PYTHONSAFEPATH": "1",
        "PYTEST_DISABLE_PLUGIN_AUTOLOAD": "1",
        "HOME": str(home),
        "TMPDIR": str(home),
        "LANG": os.environ.get("LANG", "C.UTF-8"),
        "LC_ALL": os.environ.get("LC_ALL", "C.UTF-8"),
    }
    # Keep only Windows runtime/temp variables needed by Python and native modules.
    for key in ("SYSTEMROOT", "WINDIR", "TEMP", "TMP"):
        value = os.environ.get(key)
        if value:
            env[key] = value
    return env


def run_pytest(cwd: Path, timeout: int = 45) -> tuple[str, int, bool]:
    """Run allowlisted pytest. Returns (log, returncode, executed)."""
    try:
        work = assert_inside_workspace(cwd)
    except (SandboxError, PathTraversalError) as exc:
        return f"ERROR: {exc}", 1, False
    target = "tests" if (work / "tests").exists() else "."
    ini = work / "pytest.ini"
    cmd = [
        sys.executable,
        "-m",
        "pytest",
        target,
        "-q",
        "--tb=short",
        "--noconftest",
    ]
    # Do not pass os.devnull as a config file: on Windows it is "nul", which
    # pytest interprets as a filesystem root (\\.\nul) and scans outside
    # the generated project. Anchor config/discovery to this workspace instead.
    if ini.is_file():
        cmd.extend(["-c", str(ini)])
    else:
        cmd.extend(["--rootdir", str(work)])
    cmd.extend(["-p", "no:cacheprovider"])
    try:
        proc = subprocess.run(
            cmd,
            cwd=str(work),
            capture_output=True,
            text=True,
            timeout=timeout,
            env=sandbox_env(work),
            check=False,
        )
    except subprocess.TimeoutExpired:
        return f"ERROR: pytest timed out after {timeout}s", 1, True
    except OSError as exc:
        return f"ERROR: could not execute pytest: {exc}", 1, False
    out = (proc.stdout or "") + ("\n" + proc.stderr if proc.stderr else "")
    return out.strip(), proc.returncode, True
