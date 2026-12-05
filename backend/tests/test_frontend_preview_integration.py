"""Automated tests for frontend detection, preview orchestration, and honest completion gates."""

from pathlib import Path
from unittest.mock import MagicMock
import pytest
from fastapi.testclient import TestClient

from app.evaluation.harness import FrontendEvaluator, EvaluationHarness
from app.runtime.detect import detect_app_type
from app.runtime.python_runner import frontend_page_ready
from app.runtime.service import RuntimeService, classify_preview_failure
from app.services.workspace import workspace_service


def test_detect_app_type_fullstack_vs_backend_only(tmp_path):
    """Detects whether a FastAPI project is fullstack or backend-only."""
    # 1. Backend-only setup
    backend_dir = tmp_path / "backend_only"
    backend_dir.mkdir()
    (backend_dir / "app").mkdir()
    (backend_dir / "app" / "main.py").write_text("from fastapi import FastAPI\napp = FastAPI()\n", encoding="utf-8")
    
    detected_backend = detect_app_type(backend_dir)
    assert detected_backend["app_type"] == "fastapi"
    assert detected_backend["has_frontend"] is False
    assert detected_backend["backend_only"] is True
    assert detected_backend["preview_path"] == "/docs"
    assert detected_backend["preview_target"] == "api"
    assert detected_backend["entry"] == "app/main.py"

    # 2. Full-stack setup with static/index.html
    fullstack_dir = tmp_path / "fullstack"
    fullstack_dir.mkdir()
    (fullstack_dir / "app").mkdir()
    (fullstack_dir / "app" / "main.py").write_text("from fastapi import FastAPI\napp = FastAPI()\n", encoding="utf-8")
    (fullstack_dir / "static").mkdir()
    (fullstack_dir / "static" / "index.html").write_text("<!doctype html><html><body><h1>App</h1></body></html>", encoding="utf-8")

    detected_fullstack = detect_app_type(fullstack_dir)
    assert detected_fullstack["app_type"] == "fastapi"
    assert detected_fullstack["has_frontend"] is True
    assert detected_fullstack["backend_only"] is False
    assert detected_fullstack["preview_path"] == "/"
    assert detected_fullstack["preview_target"] == "frontend"
    assert detected_fullstack["entry"] == "app/main.py"


def test_frontend_evaluator_gate_for_web_applications(tmp_path):
    """FrontendEvaluator fails when a web app has no frontend, and passes when present."""
    evaluator = FrontendEvaluator()

    # Web app request without frontend files on disk -> FAILS
    ws_empty = tmp_path / "ws_empty"
    ws_empty.mkdir()
    (ws_empty / "app.py").write_text("from fastapi import FastAPI\napp = FastAPI()\n", encoding="utf-8")
    
    ctx_missing = {
        "user_request": "Build an emergency disaster response dashboard and resource coordination platform",
        "workspace": str(ws_empty),
        "generated_files": ["app.py", "requirements.txt"],
        "plan": {"project_objective": "Build disaster response dashboard"},
    }
    result_missing = evaluator.evaluate(ctx_missing)
    assert result_missing["passed"] is False
    assert result_missing["check_status"] == "failed"
    assert "missing" in result_missing["detail"].lower()

    # Same request with static/index.html on disk -> PASSES
    (ws_empty / "static").mkdir()
    (ws_empty / "static" / "index.html").write_text("<!doctype html><html><body>Dashboard</body></html>", encoding="utf-8")
    
    ctx_present = {
        **ctx_missing,
        "generated_files": ["app.py", "static/index.html", "requirements.txt"],
    }
    result_present = evaluator.evaluate(ctx_present)
    assert result_present["passed"] is True
    assert result_present["check_status"] == "passed"


def test_frontend_evaluator_skips_pure_backend_or_library_requests(tmp_path):
    """FrontendEvaluator cleanly skips requests explicitly asking for backend or library only."""
    evaluator = FrontendEvaluator()
    ws = tmp_path / "ws_lib"
    ws.mkdir()
    (ws / "calc.py").write_text("def add(a, b): return a + b\n", encoding="utf-8")

    ctx_lib = {
        "user_request": "Build a python math utility library with unit tests",
        "workspace": str(ws),
        "generated_files": ["calc.py", "tests/test_calc.py", "README.md"],
        "plan": {"project_objective": "Build math calculation package"},
    }
    result_lib = evaluator.evaluate(ctx_lib)
    assert result_lib["passed"] is True
    assert result_lib["check_status"] == "skipped"
    assert "no frontend required" in result_lib["detail"]


def test_preview_failure_classification():
    """Verifies that frontend and backend failure categories are isolated accurately."""
    assert classify_preview_failure("The frontend did not become ready.") == "frontend_startup"
    assert classify_preview_failure("No module named 'uvicorn'") == "missing_dependency"
    assert classify_preview_failure("Port allocation failed: no preview port is available.") == "port_allocation"
    assert classify_preview_failure("The preview process exited before it became ready.", "Process exited with code 1") == "process_terminated"


def test_port_allocation_lifecycle():
    """Verifies nonconflicting port allocation and release."""
    service = RuntimeService()
    p1 = service._alloc_port()
    p2 = service._alloc_port()
    assert p1 != p2
    assert p1 in service._used_ports
    assert p2 in service._used_ports

    service._used_ports.discard(p1)
    service._used_ports.discard(p2)
    assert p1 not in service._used_ports
    assert p2 not in service._used_ports


def test_resqnet_real_http_frontend_and_api_integration():
    """Verify real HTTP serving of frontend dashboard and live backend endpoints for ResQNet AI."""
    import subprocess
    import sys

    resq_root = Path(__file__).resolve().parent.parent.parent / "generated_projects" / "0618e3d7-799b-4ef7-b157-4c8a4a4b0342"
    assert resq_root.is_dir()
    assert (resq_root / "static" / "index.html").is_file()
    assert (resq_root / "static" / "app.js").is_file()
    assert (resq_root / "static" / "style.css").is_file()
    assert (resq_root / "tests" / "test_frontend_integration.py").is_file()

    # Verify static content
    html_content = (resq_root / "static" / "index.html").read_text(encoding="utf-8")
    assert "ResQNet AI" in html_content
    assert "Disaster Response Command Center" in html_content
    assert "/static/app.js" in html_content
    assert "/static/style.css" in html_content

    # Run the real pytest integration test suite in the ResQNet AI project workspace
    proc = subprocess.run(
        [sys.executable, "-m", "pytest", "tests/test_frontend_integration.py", "-v"],
        cwd=str(resq_root),
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, f"ResQNet frontend integration test failed:\n{proc.stdout}\n{proc.stderr}"
    assert "test_root_serves_html_dashboard PASSED" in proc.stdout
    assert "test_static_assets_served PASSED" in proc.stdout
    assert "test_frontend_can_access_all_required_endpoints PASSED" in proc.stdout
