"""Restricted subprocess execution for generated workspaces."""

from __future__ import annotations

import os
import re
import subprocess
import sys
from pathlib import Path
from typing import Any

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
    venv_dir = cwd / ".venv"
    if venv_dir.is_dir():
        scripts = venv_dir / ("Scripts" if os.name == "nt" else "bin")
        if scripts.is_dir():
            path = str(scripts) + os.pathsep + path
        for sp in venv_dir.glob("**/site-packages"):
            if sp.is_dir() and str(sp) not in pythonpath:
                pythonpath.append(str(sp))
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
        "USERPROFILE": str(home),
        "TMPDIR": str(home),
        "LANG": os.environ.get("LANG", "C.UTF-8"),
        "LC_ALL": os.environ.get("LC_ALL", "C.UTF-8"),
    }
    if os.name == "nt":
        anchor = home.anchor or "C:\\"
        drive = anchor.rstrip("\\") or "C:"
        tail = str(home)[len(home.anchor) :]
        env["HOMEDRIVE"] = drive
        env["HOMEPATH"] = tail if tail.startswith("\\") else "\\" + tail
    # Keep only Windows runtime/temp variables needed by Python and native modules.
    for key in ("SYSTEMROOT", "WINDIR", "TEMP", "TMP"):
        value = os.environ.get(key)
        if value:
            env[key] = value
    return env


def run_pytest(cwd: Path, timeout: int | None = None) -> tuple[str, int, bool]:
    """Run allowlisted pytest. Returns (log, returncode, executed)."""
    report = execute_pytest(cwd, timeout=timeout)
    return str(report["log"]), int(report["returncode"]), bool(report["executed"])


def execute_pytest(cwd: Path, timeout: int | None = None) -> dict[str, Any]:
    """Run pytest and classify the outcome. Does not use a shell."""
    limit = int(timeout if timeout is not None else get_settings().pytest_timeout)
    try:
        work = assert_inside_workspace(cwd)
    except (SandboxError, PathTraversalError) as exc:
        return _finished(
            f"ERROR: {exc}",
            1,
            executed=False,
            timed_out=False,
            interpreter=sys.executable,
        )
    target = "tests" if (work / "tests").exists() else "."
    project_ini = work / "pytest.ini"
    sandbox_home = work / ".sandbox_home"
    sandbox_home.mkdir(exist_ok=True)
    venv_py = work / ".venv" / ("Scripts" if os.name == "nt" else "bin") / ("python.exe" if os.name == "nt" else "python")
    interpreter = str(venv_py) if venv_py.is_file() else sys.executable
    # A config file inside this workspace stops pytest from walking up to the
    # platform pytest.ini, which puts backend/ on pythonpath.
    if project_ini.is_file():
        config_path = project_ini
    else:
        config_path = sandbox_home / "pytest.ini"
        config_path.write_text("[pytest]\n", encoding="utf-8")
    cmd = [
        interpreter,
        "-m",
        "pytest",
        target,
        "-q",
        "--tb=short",
        "--confcutdir",
        str(work),
        "-c",
        str(config_path),
        "--rootdir",
        str(work),
        "-p",
        "no:cacheprovider",
    ]
    try:
        proc = subprocess.run(
            cmd,
            cwd=str(work),
            capture_output=True,
            text=True,
            timeout=limit,
            env=sandbox_env(work),
            check=False,
        )
    except subprocess.TimeoutExpired:
        return _finished(
            f"ERROR: pytest timed out after {limit}s",
            124,
            executed=True,
            timed_out=True,
            workspace=work,
            interpreter=interpreter,
        )
    except OSError as exc:
        return _finished(
            f"ERROR: could not execute pytest: {exc}",
            1,
            executed=False,
            timed_out=False,
            workspace=work,
            interpreter=interpreter,
        )
    out = (proc.stdout or "") + ("\n" + proc.stderr if proc.stderr else "")
    return _finished(
        out.strip(),
        proc.returncode,
        executed=True,
        timed_out=False,
        workspace=work,
        interpreter=interpreter,
    )


def parse_pytest_counts(log: str) -> dict[str, int]:
    tail = (log or "")[-1500:]
    def grab(pattern: str) -> int:
        found = re.findall(pattern, tail)
        return int(found[-1]) if found else 0

    passed = grab(r"(\d+) passed\b")
    failed = grab(r"(\d+) failed\b")
    errors = grab(r"(\d+) errors?\b")
    skipped = grab(r"(\d+) skipped\b")
    return {
        "tests_passed": passed,
        "tests_failed": failed,
        "tests_errors": errors,
        "tests_skipped": skipped,
        "tests_run": passed + failed,
    }


_E_LINE = re.compile(r"(?m)^E\s+(?P<exc>[A-Za-z_][\w.]*)(?::\s*(?P<msg>.*))?$")
_NO_MODULE = re.compile(r"No module named ['\"]([^'\"]+)['\"]", re.I)
_FRAME = re.compile(
    r"(?m)^(?P<file>(?:[A-Za-z]:\\)?[^\n]+?):(?P<line>\d+): in [^\n]+\n[ \t]+(?P<stmt>[^\n]+)\nE[ \t]+(?P<exc>[A-Za-z_][\w.]*)(?::[ \t]*(?P<msg>[^\n]*))?"
)
_ANY_FRAME = re.compile(
    r"(?m)^(?P<file>(?:[A-Za-z]:[\\/])?[^\n:]+?):(?P<line>\d+): in [^\n]+\n[ \t]+(?P<stmt>[^\n]+)"
)
_IMPORT_FROM = re.compile(r"^\s*from\s+([A-Za-z_][\w.]*)\s+import\s+")
_IMPORT_NAME = re.compile(r"^\s*import\s+([A-Za-z_][\w.]*)")
_REQ_SPLIT = re.compile(r"[<>=!~;\s]")
_PYPROJECT_DEPS = re.compile(r"dependencies\s*=\s*\[(.*?)\]", re.S)
_QUOTED = re.compile(r"""['\"]([^'\"]+)['\"]""")
_THIRD_PARTY_KNOWN = {
    "fastapi",
    "flask",
    "django",
    "sqlalchemy",
    "pydantic",
    "uvicorn",
    "starlette",
    "pytest",
    "httpx",
    "requests",
    "numpy",
    "pandas",
    "jinja2",
    "chromadb",
}


def classify_pytest_result(
    log: str,
    returncode: int,
    *,
    executed: bool,
    timed_out: bool = False,
    workspace: Path | None = None,
    interpreter: str = "",
) -> dict[str, Any]:
    text = log or ""
    counts = parse_pytest_counts(text)
    failure_class = _failure_class(
        text,
        returncode,
        executed,
        timed_out,
        counts,
        workspace=workspace,
    )
    reached = failure_class in {"passed", "assertion_failure", "runtime_exception"}
    lower = text.lower()
    if (
        failure_class in {"missing_dependency", "import_error"}
        and "error collecting" not in lower
        and counts["tests_run"] > 0
    ):
        reached = True
    cause = _cause(failure_class, text, interpreter=interpreter)
    affected_files = _affected_files_from_log(text, workspace) if failure_class != "passed" else []
    return {
        "status": "PASS" if failure_class == "passed" else "FAIL",
        "returncode": returncode,
        "executed": executed,
        "timed_out": timed_out,
        "failure_class": failure_class,
        "reached_execution": bool(reached and executed),
        "cause": cause,
        "interpreter": interpreter,
        "affected_files": affected_files,
        **counts,
    }


def _finished(
    log: str,
    returncode: int,
    *,
    executed: bool,
    timed_out: bool,
    workspace: Path | None = None,
    interpreter: str = "",
) -> dict[str, Any]:
    report = classify_pytest_result(
        log,
        returncode,
        executed=executed,
        timed_out=timed_out,
        workspace=workspace,
        interpreter=interpreter,
    )
    report["log"] = log
    return report


def _failure_class(
    log: str,
    returncode: int,
    executed: bool,
    timed_out: bool,
    counts: dict[str, int],
    workspace: Path | None = None,
) -> str:
    lower = log.lower()
    if timed_out or "pytest timed out" in lower:
        return "timeout"
    if not executed or "could not execute pytest" in lower or "outside the generated-projects workspace" in lower:
        return "infrastructure"
    if "could not determine home directory" in lower:
        return "infrastructure"
    exceptions = _exception_lines(log)
    exc_types = {name.lower() for name, _msg in exceptions}
    if exc_types & {"syntaxerror", "indentationerror", "taberror"} or "unterminated string" in lower:
        return "syntax_error"
    if _is_config_error(lower, returncode) and not (exc_types & {"assertionerror", "modulenotfounderror", "importerror"}):
        return "config_error"
    if "modulenotfounderror" in exc_types or _NO_MODULE.search(log):
        return _missing_module_class(log, workspace)
    if "importerror" in exc_types or "circular import" in lower or "attempted relative import" in lower:
        return "import_error"
    if "assertionerror" in exc_types:
        return "assertion_failure"
    if _is_build_or_startup(lower):
        return "build_failure"
    if (
        "error collecting" in lower
        or "errors during collection" in lower
        or (returncode == 2 and counts["tests_run"] == 0)
    ):
        return "collection_error"
    if exc_types and counts["tests_run"] > 0:
        return "runtime_exception"
    if returncode != 0 and counts["tests_run"] > 0 and (
        "traceback" in lower or "exception" in lower or "error" in lower
    ):
        return "runtime_exception"
    if counts["tests_failed"] > 0:
        return "assertion_failure"
    if (
        returncode == 0
        and counts["tests_passed"] > 0
        and counts["tests_failed"] == 0
        and counts["tests_errors"] == 0
    ):
        return "passed"
    if counts["tests_run"] == 0:
        return "no_tests"
    return "test_failure"


def _exception_lines(log: str) -> list[tuple[str, str]]:
    found: list[tuple[str, str]] = []
    for match in _E_LINE.finditer(log or ""):
        found.append((match.group("exc"), (match.group("msg") or "").strip()))
    return found


def _frames(log: str) -> list[dict[str, str]]:
    frames: list[dict[str, str]] = []
    for match in _FRAME.finditer(log or ""):
        frames.append(
            {
                "file": match.group("file").strip().replace("\\", "/"),
                "line": match.group("line"),
                "stmt": match.group("stmt").strip(),
                "exc": match.group("exc"),
                "msg": (match.group("msg") or "").strip(),
            }
        )
    return frames


def _affected_files_from_log(log: str, workspace: Path | None) -> list[str]:
    files: list[str] = []
    root_str = ""
    if workspace is not None:
        try:
            root_str = str(workspace.resolve()).replace("\\", "/").rstrip("/") + "/"
        except OSError:
            root_str = ""
    for match in _ANY_FRAME.finditer(log or ""):
        raw = match.group("file").strip().replace("\\", "/")
        if not raw or raw.startswith("<"):
            continue
        if root_str and raw.lower().startswith(root_str.lower()):
            rel = raw[len(root_str) :].lstrip("/")
        elif not (raw.startswith("/") or raw.startswith("..") or (len(raw) > 2 and raw[1] == ":")):
            rel = raw.lstrip("./")
        else:
            continue
        parts = [p for p in rel.split("/") if p]
        if not rel or ".." in parts or ".venv" in parts or "site-packages" in parts:
            continue
        if workspace is not None and not (workspace / rel).is_file():
            continue
        if rel not in files:
            files.append(rel)
    return files


def _is_test_relpath(rel: str) -> bool:
    parts = [part.lower() for part in rel.replace("\\", "/").split("/") if part]
    if not parts:
        return False
    name = parts[-1]
    return "tests" in parts or name.startswith("test_") or name.endswith("_test.py")


def _workspace_has_app_python(workspace: Path | None) -> bool:
    if workspace is None or not workspace.is_dir():
        return False
    skip = {".git", ".sandbox_home", "__pycache__", ".pytest_cache", "node_modules", ".venv", "venv"}
    for path in workspace.rglob("*.py"):
        if any(part in skip for part in path.parts):
            continue
        try:
            rel = str(path.relative_to(workspace)).replace("\\", "/")
        except ValueError:
            continue
        if not _is_test_relpath(rel):
            return True
    return False


def _imported_module(statement: str) -> str:
    text = (statement or "").strip()
    found = _IMPORT_FROM.match(text) or _IMPORT_NAME.match(text)
    return found.group(1) if found else ""


def _dependency_names(workspace: Path | None) -> set[str]:
    names: set[str] = set()
    if workspace is None:
        return names
    for relative in ("requirements.txt", "requirements-dev.txt"):
        path = workspace / relative
        if not path.is_file():
            continue
        try:
            lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError:
            continue
        for raw in lines:
            line = raw.split("#", 1)[0].strip()
            if not line or line.startswith("-"):
                continue
            token = line.split("[", 1)[0]
            token = _REQ_SPLIT.split(token, maxsplit=1)[0].strip()
            if token:
                names.add(token.lower().replace("-", "_"))
    pyproject = workspace / "pyproject.toml"
    if pyproject.is_file():
        try:
            text = pyproject.read_text(encoding="utf-8", errors="replace")
        except OSError:
            text = ""
        for block in _PYPROJECT_DEPS.finditer(text):
            for match in _QUOTED.finditer(block.group(1)):
                token = match.group(1).split("[", 1)[0]
                token = _REQ_SPLIT.split(token, maxsplit=1)[0].strip()
                if token:
                    names.add(token.lower().replace("-", "_"))
    return names


def _top_level_source(workspace: Path | None, name: str) -> bool:
    if workspace is None or not name or name in {".", ".."}:
        return False
    for root in (workspace, workspace / "src"):
        if (root / name).is_dir() or (root / f"{name}.py").is_file():
            return True
    return False


def _invalid_package_prefix(imported: str, workspace: Path | None, declared: set[str]) -> bool:
    """True when an import uses a package prefix the project never created.

    `from app.main import app` is this case when `main.py` exists and `app/` does not,
    and `app` is not named in the project's dependency manifest.
    """
    parts = [part for part in (imported or "").split(".") if part]
    if len(parts) < 2 or workspace is None:
        return False
    top = parts[0]
    if top.lower().replace("-", "_") in declared or _top_level_source(workspace, top):
        return False
    return any(_top_level_source(workspace, part) for part in parts[1:])


def _module_is_application_code(
    module: str,
    imported: list[str],
    workspace: Path | None,
    declared: set[str],
    *,
    log: str = "",
) -> bool:
    top = module.split(".", 1)[0]
    norm = top.lower().replace("-", "_")
    if norm in declared:
        return False
    if _top_level_source(workspace, top):
        return True
    for item in imported:
        item_top = item.split(".", 1)[0]
        if item_top != top and item != module:
            continue
        if _invalid_package_prefix(item, workspace, declared):
            return True
    if norm not in _THIRD_PARTY_KNOWN and log:
        affected = _affected_files_from_log(log, workspace)
        if any(rel.endswith(".py") and not _is_test_relpath(rel) for rel in affected):
            return True
        if _workspace_has_app_python(workspace) and any(
            _IMPORT_FROM.match(frame["stmt"]) for frame in _frames(log)
        ):
            return True
    return False


def _missing_module_class(log: str, workspace: Path | None) -> str:
    declared = _dependency_names(workspace)
    modules = _NO_MODULE.findall(log or "")
    imported = [name for name in (_imported_module(frame["stmt"]) for frame in _frames(log)) if name]
    if not modules:
        return "missing_dependency"
    application = False
    dependency = False
    for module in modules:
        if _module_is_application_code(module, imported, workspace, declared, log=log):
            application = True
        else:
            dependency = True
    if application and not dependency:
        return "import_error"
    return "missing_dependency"


def _is_config_error(lower: str, returncode: int) -> bool:
    if returncode == 4:
        return True
    markers = (
        "unrecognized arguments",
        "file or directory not found",
        "usage: pytest",
        "error: config file",
        "error reading config",
    )
    return any(marker in lower for marker in markers)


def _is_build_or_startup(lower: str) -> bool:
    markers = (
        "failed building wheel",
        "subprocess-exited-with-error",
        "application startup failed",
        "error loading asgi app",
        "error loading wsgi app",
    )
    return any(marker in lower for marker in markers)


def _cause(failure_class: str, log: str, *, interpreter: str) -> str:
    if failure_class == "passed":
        return ""
    exceptions = _exception_lines(log)
    frames = _frames(log)
    exc_type, exc_msg = exceptions[0] if exceptions else ("", "")
    frame = next((item for item in frames if item["exc"] == exc_type), frames[-1] if frames else None)
    location = ""
    statement = ""
    if frame:
        location = f"{frame['file']}:{frame['line']}"
        statement = frame["stmt"]
        if not exc_type:
            exc_type = frame["exc"]
            exc_msg = frame["msg"]
    detail = f"{exc_type}: {exc_msg}".strip(": ").strip()
    where = f" at {location}" if location else ""
    sites: list[str] = []
    for item in frames:
        if exc_type and item["exc"] != exc_type:
            continue
        if not item["stmt"]:
            continue
        label = f"{item['file']}:{item['line']} `{item['stmt']}`"
        if label not in sites:
            sites.append(label)
    if sites:
        imported = " Imports: " + "; ".join(sites[:4]) + "."
    else:
        imported = f" Import `{statement}`." if statement else ""
    runtime = f" Pytest ran with {interpreter}." if interpreter else ""
    if failure_class == "import_error":
        lead = detail or "ImportError"
        return (
            f"{lead}{where}.{imported} "
            "The generated project import failed. This is an application import error, not a missing installed package."
            f"{runtime}"
        ).strip()
    if failure_class == "missing_dependency":
        lead = detail or "A required package is not installed"
        return (
            f"{lead}{where}.{imported} "
            "The package is missing from the pytest interpreter. This is an environment error, not an assertion failure."
            f"{runtime}"
        ).strip()
    if failure_class == "config_error":
        lead = detail or "Pytest configuration or arguments are invalid"
        return f"{lead}.{runtime} This is a pytest configuration error, not an assertion failure.".strip()
    if failure_class == "build_failure":
        lead = detail or "The project failed to build or start"
        return f"{lead}{where}.{runtime} This is a build or startup failure, not an assertion failure.".strip()
    if failure_class == "syntax_error":
        lead = detail or "Python syntax error"
        return f"{lead}{where}. Pytest did not execute the tests.".strip()
    if failure_class == "collection_error":
        lead = detail or "Pytest could not collect tests"
        return f"{lead}{where}.{imported} Collection failed before any test ran.{runtime}".strip()
    if failure_class == "assertion_failure":
        lead = detail or "A test assertion failed"
        return f"{lead}{where}. This is a test assertion failure.{runtime}".strip()
    if failure_class == "runtime_exception":
        lead = detail or "A test raised an exception"
        return f"{lead}{where}. This is a runtime exception, not a passing test.{runtime}".strip()
    if failure_class == "timeout":
        return "The test runner timed out before producing a result."
    if failure_class == "infrastructure":
        lead = detail or "The test runner could not be started"
        return f"{lead}.{runtime} This is an environment problem, not an assertion failure.".strip()
    if failure_class == "no_tests":
        return "No tests were collected."
    if detail:
        return f"{detail}{where}.{runtime}".strip()
    return ""
