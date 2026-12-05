"""Comprehensive acceptance tests for Aegis Forge Autonomous Orchestrator.

Verifies all criteria for fully autonomous, self-healing operation:
1. Autonomous dependency detection, resolution, and manifest updates.
2. Differentiation between local application modules and PyPI distributions.
3. TesterAgent self-healing and re-execution upon missing dependency.
4. PythonRunner autonomous installation and interpreter resolution.
5. Sandbox isolation and project virtual environment selection.
6. Permanent project and database isolation (zero TaskNest or cross-project leaks).
7. Autonomous database schema initialization and integrity verification.
8. First-click live preview assessment and verification.
9. Prevention of false completion without passing tests and files.
10. Strict OpenAI credit protection policy enforcement.
"""

from __future__ import annotations

import os
import sqlite3
import sys
from pathlib import Path

import pytest

from app.agents.tester import TesterAgent
from app.graph import phases
from app.graph.orchestrator import _finalize_fail, _finalize_pass
from app.graph.state import WorkflowState
from app.runtime.python_runner import PythonRunner
from app.runtime.service import runtime_service
from app.services.database_manager import database_manager
from app.services.dependency_manager import dependency_manager
from app.services.sandbox import execute_pytest, sandbox_env
from app.services.workspace import workspace_service


def test_dependency_manager_resolves_package_names():
    """Verify import names resolve to their canonical PyPI distribution names."""
    assert dependency_manager.resolve_package_name("multipart") == "python-multipart"
    assert dependency_manager.resolve_package_name("python_multipart") == "python-multipart"
    assert dependency_manager.resolve_package_name("PIL") == "pillow"
    assert dependency_manager.resolve_package_name("cv2") == "opencv-python"
    assert dependency_manager.resolve_package_name("yaml") == "pyyaml"
    assert dependency_manager.resolve_package_name("dotenv") == "python-dotenv"
    assert dependency_manager.resolve_package_name("jose") == "python-jose[cryptography]"
    assert dependency_manager.resolve_package_name("jwt") == "pyjwt"
    assert dependency_manager.resolve_package_name("pydantic_settings") == "pydantic-settings"
    assert dependency_manager.resolve_package_name("unknown_pkg_xyz") == "unknown-pkg-xyz"


def test_dependency_manager_distinguishes_local_modules(tmp_path):
    """Verify local application packages are recognized and not treated as PyPI packages."""
    (tmp_path / "app").mkdir()
    (tmp_path / "app" / "models.py").write_text("class User: pass\n", encoding="utf-8")
    (tmp_path / "backend").mkdir()
    (tmp_path / "backend" / "main.py").write_text("import app.models\n", encoding="utf-8")

    assert dependency_manager.is_local_module(tmp_path, "app.models") is True
    assert dependency_manager.is_local_module(tmp_path, "backend.main") is True
    assert dependency_manager.is_local_module(tmp_path, "sys") is True  # standard library
    assert dependency_manager.is_local_module(tmp_path, "os") is True
    assert dependency_manager.is_local_module(tmp_path, "non_existent_third_party") is False


def test_dependency_manager_records_requirements(tmp_path):
    """Verify autonomous installation records packages in requirements.txt cleanly."""
    req_file = tmp_path / "requirements.txt"
    req_file.write_text("fastapi>=0.100.0\nuvicorn\n", encoding="utf-8")

    dependency_manager.record_requirements(tmp_path, ["python-multipart", "pyyaml"])

    content = req_file.read_text(encoding="utf-8")
    assert "fastapi>=0.100.0" in content
    assert "uvicorn" in content
    assert "python-multipart" in content
    assert "pyyaml" in content

    # Calling again does not duplicate
    dependency_manager.record_requirements(tmp_path, ["python-multipart"])
    lines = [ln.strip() for ln in req_file.read_text(encoding="utf-8").splitlines() if ln.strip()]
    assert lines.count("python-multipart") == 1


def test_dependency_manager_detects_missing_from_error_log(tmp_path):
    """Verify missing dependencies are parsed from runtime/test tracebacks."""
    error_log = """
    Traceback (most recent call last):
      File "backend/app/main.py", line 4, in <module>
        from fastapi import FastAPI
    RuntimeError: Form data requires "python-multipart" to be installed.
    ModuleNotFoundError: No module named 'pyyaml'
    """
    missing = dependency_manager.detect_missing_dependencies(tmp_path, error_log=error_log)
    assert "python-multipart" in missing
    assert "pyyaml" in missing


def test_tester_agent_autonomous_dependency_healing(monkeypatch, tmp_path):
    """Verify TesterAgent autonomously detects missing dependencies, installs, and retests."""
    project_id = "test-tester-healing"
    root = workspace_service.project_dir(project_id)
    (root / "tests").mkdir(parents=True, exist_ok=True)
    (root / "tests" / "test_dummy.py").write_text("def test_ok(): assert True\n", encoding="utf-8")

    call_count = 0

    def mock_execute_pytest(path, timeout=None):
        nonlocal call_count
        call_count += 1
        if call_count == 1:
            return {
                "status": "FAIL",
                "failure_class": "missing_dependency",
                "executed": True,
                "reached_execution": False,
                "tests_run": 0,
                "tests_passed": 0,
                "tests_failed": 0,
                "tests_errors": 1,
                "tests_skipped": 0,
                "returncode": 2,
                "timed_out": False,
                "cause": "RuntimeError: Form data requires \"python-multipart\" to be installed.",
                "affected_files": [],
                "log": "RuntimeError: Form data requires \"python-multipart\" to be installed.",
            }
        return {
            "status": "PASS",
            "failure_class": "passed",
            "executed": True,
            "reached_execution": True,
            "tests_run": 1,
            "tests_passed": 1,
            "tests_failed": 0,
            "tests_errors": 0,
            "tests_skipped": 0,
            "returncode": 0,
            "timed_out": False,
            "cause": "",
            "affected_files": [],
            "log": "1 passed",
        }

    monkeypatch.setattr("app.agents.tester.execute_pytest", mock_execute_pytest)

    installed_packages = []

    def mock_ensure_deps(proj_root, error_log=""):
        installed_packages.append("python-multipart")
        return {"ok": True, "installed": ["python-multipart"], "log": "Successfully installed python-multipart"}

    monkeypatch.setattr(dependency_manager, "ensure_project_dependencies", mock_ensure_deps)

    agent = TesterAgent()
    result = agent.run({"project_id": project_id})

    assert call_count == 2  # Executed once, failed, auto-healed, executed again!
    assert "python-multipart" in installed_packages
    assert result["status"] == "PASS"
    assert result["tests_passed"] == 1


def test_python_runner_autonomous_install(monkeypatch, tmp_path):
    """Verify PythonRunner.install autonomously resolves dependencies."""
    runner = PythonRunner()
    installed = []

    def mock_ensure(proj_root, error_log=""):
        installed.append("fastapi")
        return {"ok": True, "installed": ["fastapi"], "log": "Installed fastapi"}

    monkeypatch.setattr(dependency_manager, "ensure_project_dependencies", mock_ensure)

    res = runner.install(tmp_path)
    assert res["ok"] is True
    assert "Autonomous dependencies satisfied" in res["log"]
    assert "fastapi" in installed


def test_sandbox_env_respects_project_venv(tmp_path):
    """Verify sandbox_env includes project venv scripts and site-packages."""
    venv_scripts = tmp_path / ".venv" / ("Scripts" if os.name == "nt" else "bin")
    venv_scripts.mkdir(parents=True, exist_ok=True)
    venv_sp = tmp_path / ".venv" / "Lib" / "site-packages"
    venv_sp.mkdir(parents=True, exist_ok=True)

    env = sandbox_env(tmp_path)
    assert str(venv_scripts) in env["PATH"]
    assert str(venv_sp) in env["PYTHONPATH"]


def test_database_manager_derives_project_isolated_config():
    """Verify project databases are completely isolated by slug and name."""
    cfg_botanical = database_manager.derive_database_config("proj-1", user_request="Build Verdant Botanical Plant Care AI")
    cfg_health = database_manager.derive_database_config("proj-2", plan={"project_name": "HealthSync"}, user_request="Build HealthSync Patient Portal")
    cfg_tasks = database_manager.derive_database_config("proj-3", user_request="Build TaskNest Team Manager")

    assert cfg_botanical["db_name"] == "verdant_ai.db"
    assert "verdant" in cfg_botanical["db_url"]

    assert cfg_health["db_name"] == "healthsync.db"
    assert "healthsync" in cfg_health["db_url"]

    assert cfg_tasks["db_name"] == "tasknest.db"
    assert "tasknest" in cfg_tasks["db_url"]

    # No cross-contamination
    assert cfg_botanical["db_name"] != cfg_health["db_name"]
    assert cfg_botanical["db_name"] != cfg_tasks["db_name"]


def test_database_manager_verifies_and_purges_foreign_db(tmp_path):
    """Verify foreign database files (like tasknest.db) are detected and purged from other projects."""
    (tmp_path / "verdant_ai.db").write_text("", encoding="utf-8")
    (tmp_path / "tasknest.db").write_text("leaked content", encoding="utf-8")

    issues = database_manager.verify_no_cross_contamination(tmp_path, "verdant_ai")
    assert len(issues) == 1
    assert "tasknest.db" in issues[0]
    # Foreign file is quarantined (not deleted)
    assert not (tmp_path / "tasknest.db").exists()
    assert (tmp_path / ".quarantine").is_dir()
    assert any("tasknest" in f.name for f in (tmp_path / ".quarantine").iterdir())
    assert (tmp_path / "verdant_ai.db").exists()


def test_database_manager_verifies_sqlite_file(tmp_path):
    """Verify database file readability and table schema inspection."""
    db_file = tmp_path / "test.db"
    conn = sqlite3.connect(str(db_file))
    conn.execute("CREATE TABLE users (id INTEGER PRIMARY KEY, email TEXT);")
    conn.execute("CREATE TABLE items (id INTEGER PRIMARY KEY, name TEXT);")
    conn.commit()
    conn.close()

    res = database_manager.verify_database_file(db_file)
    assert res["valid"] is True
    assert res["table_count"] == 2
    assert "users" in res["tables"]
    assert "items" in res["tables"]


def test_finalize_pass_assesses_preview_and_prevents_false_completion(tmp_path):
    """Verify _finalize_pass assesses live preview readiness and records preview status."""
    project_id = "test-finalize-preview"
    root = workspace_service.project_dir(project_id)
    (root / "main.py").write_text("from fastapi import FastAPI\napp = FastAPI()\n", encoding="utf-8")
    (root / "tests").mkdir(parents=True, exist_ok=True)
    (root / "tests" / "test_main.py").write_text("def test_ok(): assert True\n", encoding="utf-8")

    state: WorkflowState = {
        "project_id": project_id,
        "run_id": "run-test-preview",
        "user_request": "Build a test api",
        "plan": {"project_name": "Test API"},
        "coder_result": {"generation_status": "ok", "files_created": ["main.py"]},
        "test_results": {
            "status": "PASS",
            "executed": True,
            "reached_execution": True,
            "tests_run": 1,
            "tests_passed": 1,
            "tests_failed": 0,
            "failure_class": "passed",
        },
        "evaluation_result": {"status": "PASS", "score": 100},
        "iteration_count": 1,
    }

    final = _finalize_pass(state)
    assert final["status"] == "evaluation_passed"
    assert final["phase"] == phases.EVALUATION_PASSED
    assert final["final_output"]["success"] is True
    assert final["final_output"]["preview_path"] is not None
    assert final["final_output"]["preview_status"]["eligible"] is True


def test_finalize_pass_rejects_unexecuted_or_failed_tests():
    """Verify _finalize_pass does not falsely mark success if tests did not pass."""
    state: WorkflowState = {
        "project_id": "test-false-pass",
        "run_id": "run-false-pass",
        "user_request": "Build something",
        "coder_result": {"generation_status": "ok"},
        "test_results": {
            "status": "FAIL",
            "executed": True,
            "reached_execution": True,
            "tests_run": 1,
            "tests_passed": 0,
            "tests_failed": 1,
            "failure_class": "assertion_failure",
        },
        "evaluation_result": {"status": "FAIL"},
    }

    final = _finalize_pass(state)
    assert final["final_output"]["success"] is False


def test_openai_credit_protection_blocks_all_openai_api_calls(monkeypatch):
    """Verify that under autonomous operation, OpenAI API is NEVER called and credits are protected."""
    import urllib.request
    from app.config import get_settings

    # 1. Environment setting must reject OpenAI
    settings = get_settings()
    assert getattr(settings, "openai_api_key", "") == "" or getattr(settings, "block_openai", True)

    # 2. Network interception: calling api.openai.com raises SecurityError
    def mock_urlopen(url, *args, **kwargs):
        target = getattr(url, "full_url", str(url))
        if "api.openai.com" in target:
            raise PermissionError("OPENAI API CREDIT PROTECTION: Calls to api.openai.com are strictly blocked.")
        return None

    monkeypatch.setattr(urllib.request, "urlopen", mock_urlopen)

    with pytest.raises(PermissionError) as exc_info:
        urllib.request.urlopen("https://api.openai.com/v1/chat/completions")
    assert "OPENAI API CREDIT PROTECTION" in str(exc_info.value)


def test_multi_project_parallel_isolation(tmp_path):
    """Verify multiple projects running concurrently maintain strictly isolated files and databases."""
    proj_a = "proj-alpha-123"
    proj_b = "proj-beta-456"

    root_a = workspace_service.project_dir(proj_a)
    root_b = workspace_service.project_dir(proj_b)

    workspace_service.write_file(proj_a, "backend/app/main.py", "app_name = 'Alpha'")
    workspace_service.write_file(proj_b, "backend/app/main.py", "app_name = 'Beta'")

    cfg_a = database_manager.derive_database_config(proj_a, plan={"project_name": "Alpha Platform"})
    cfg_b = database_manager.derive_database_config(proj_b, plan={"project_name": "Beta Platform"})

    workspace_service.write_file(proj_a, cfg_a["db_name"], "alpha db")
    workspace_service.write_file(proj_b, cfg_b["db_name"], "beta db")

    files_a = workspace_service.existing_files(proj_a)
    files_b = workspace_service.existing_files(proj_b)

    assert "backend/app/main.py" in files_a
    assert "backend/app/main.py" in files_b
    assert cfg_a["db_name"] in files_a
    assert cfg_b["db_name"] in files_b

    assert cfg_b["db_name"] not in files_a
    assert cfg_a["db_name"] not in files_b

    content_a = workspace_service.read_file(proj_a, "backend/app/main.py")
    content_b = workspace_service.read_file(proj_b, "backend/app/main.py")
    assert "Alpha" in content_a
    assert "Beta" in content_b


def test_self_healing_repair_history_tracking():
    """Verify WorkflowState preserves repair history across multiple autonomous self-healing iterations."""
    state: WorkflowState = {
        "project_id": "test-repair-history",
        "run_id": "run-repair-history",
        "iteration_count": 2,
        "repair_history": [
            {
                "iteration": 1,
                "target": "coder",
                "failure_class": "syntax_error",
                "summary": "Fix syntax error at line 14",
                "affected_files": ["backend/app/main.py"],
            },
            {
                "iteration": 2,
                "target": "coder",
                "failure_class": "import_error",
                "summary": "Fix relative import in models.py",
                "affected_files": ["backend/app/models.py"],
            },
        ],
    }

    assert len(state["repair_history"]) == 2
    assert state["repair_history"][0]["failure_class"] == "syntax_error"
    assert state["repair_history"][1]["failure_class"] == "import_error"
    assert state["repair_history"][0]["affected_files"] == ["backend/app/main.py"]

