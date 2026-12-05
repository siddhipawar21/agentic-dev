"""Regression tests for circular imports, user_request resolution, package.json integrity, and evaluation diagnostics."""

import json
import tempfile
from pathlib import Path
from unittest.mock import MagicMock

import pytest

from app.services.file_validation import validate_file_content
from app.agents.coder_coordinator import validate_module_contracts
from app.services.precheck import (
    validate_generated_project,
    apply_static_import_repairs,
    _static_import_issues,
)
from app.evaluation.harness import TestEvaluator
from app.services.workflow import resolve_user_request


def test_resolve_user_request_no_attribute_on_project():
    """Ensure resolve_user_request handles Project models without a user_request attribute."""
    # A dummy Project object that mimics the SQLAlchemy model (has requirements, name, description, but no user_request)
    class DummyProject:
        requirements = "Build an emergency medical response coordination system"
        name = "ResQNet AI"
        description = "A medical response system"

    project = DummyProject()
    assert not hasattr(project, "user_request")

    # 1. From direct argument
    res = resolve_user_request(project, user_request="Explicit request")
    assert res == "Explicit request"

    # 2. From state dictionary
    res_state = resolve_user_request(project, state={"user_request": "From state"})
    assert res_state == "From state"

    # 3. From project.requirements fallback
    res_fallback = resolve_user_request(project)
    assert res_fallback == "Build an emergency medical response coordination system"


def test_package_json_validation_and_preservation():
    """Ensure malformed package.json is rejected and existing valid package manifests are not blindly overwritten."""
    malformed = '{\n  name: "bad-json"\n}'
    is_valid, status, errs = validate_file_content("frontend/package.json", malformed)
    assert not is_valid
    assert status == "syntax_error"
    assert any("JSON syntax error" in e for e in errs)

    valid_json = '{\n  "name": "valid-app",\n  "dependencies": {"react": "^18.0.0"}\n}'
    is_valid_ok, status_ok, errs_ok = validate_file_content("frontend/package.json", valid_json)
    assert is_valid_ok
    assert status_ok == "passed"
    assert not errs_ok


def test_validate_module_contracts_detects_self_imports_and_collisions():
    """validate_module_contracts must catch self-imports and package-module collisions."""
    # 1. Self import in backend/main.py
    main_code = """
from backend.main import router
app = None
"""
    issues = validate_module_contracts("backend/main.py", main_code, {})
    assert any("self-import detected" in issue for issue in issues)

    # 2. Self import in tests/conftest.py
    conftest_code = """
from tests.conftest import models
"""
    issues_conf = validate_module_contracts("tests/conftest.py", conftest_code, {})
    assert any("self-import detected" in issue for issue in issues_conf)

    # 3. Collision: backend/routers.py when backend/routers/analytics.py is completed
    routers_code = "from backend.routers.analytics import router"
    issues_coll = validate_module_contracts(
        "backend/routers.py",
        routers_code,
        {"backend/routers/analytics.py": "router = None"},
    )
    assert any("collides with existing package directory" in issue for issue in issues_coll)


def test_static_import_issues_and_repairs(monkeypatch):
    """precheck static import analysis must detect self-imports, collisions, and repair them cleanly."""
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        monkeypatch.setattr("app.services.precheck.assert_inside_workspace", lambda p: p)
        backend = root / "backend"
        backend.mkdir(parents=True)
        routers_dir = backend / "routers"
        routers_dir.mkdir(parents=True)

        # Create models.py
        models_py = backend / "models.py"
        models_py.write_text(
            "from backend.database import Base\n\nclass Patient(Base):\n    id = 1\n",
            encoding="utf-8",
        )

        # Create database.py with circular Base import
        db_py = backend / "database.py"
        db_py.write_text(
            "import os\nfrom .models import Base\n\ndef get_session(): pass\n",
            encoding="utf-8",
        )

        # Create backend/routers.py (colliding with backend/routers/)
        routers_py = backend / "routers.py"
        routers_py.write_text(
            "from backend.routers import analytics\n",
            encoding="utf-8",
        )

        # Create backend/routers/analytics.py with a self-import of Patient
        analytics_py = routers_dir / "analytics.py"
        analytics_py.write_text(
            "from backend.routers.analytics import Patient\n\nrouter = None\n",
            encoding="utf-8",
        )

        # Create tests/conftest.py with self-import
        tests_dir = root / "tests"
        tests_dir.mkdir()
        conftest_py = tests_dir / "conftest.py"
        conftest_py.write_text(
            "from backend.models import Patient\n",
            encoding="utf-8",
        )

        # 1. Verify precheck detects collision & self-import
        report = validate_generated_project(root)
        assert report["status"] == "FAIL"
        assert report["failure_class"] == "import_error"
        all_errs = " ".join(report["errors"])
        assert "self-import" in all_errs or "collides" in all_errs

        # 2. Run static import repairs
        repairs = apply_static_import_repairs(root)
        assert repairs["changed"]

        # Check collision repair: backend/routers.py should be migrated to routers/__init__.py or removed
        assert not routers_py.is_file()
        assert (routers_dir / "__init__.py").is_file()

        # Check database.py: DeclarativeBase injected
        db_content = db_py.read_text(encoding="utf-8")
        assert "DeclarativeBase" in db_content
        assert "from .models import Base" not in db_content

        # Check analytics.py: Patient imported from backend.models, not backend.routers.analytics
        an_content = analytics_py.read_text(encoding="utf-8")
        assert "from backend.models import Patient" in an_content
        assert "from backend.routers.analytics import Patient" not in an_content


def test_test_evaluator_diagnostics_detail():
    """TestEvaluator must surface specific failure causes instead of generic 'Tests import error'."""
    evaluator = TestEvaluator()
    cause_msg = "cannot import name 'patient' from partially initialized module 'backend.routers' (most likely due to a circular import)"
    context = {
        "test_results": {
            "status": "FAIL",
            "executed": True,
            "failure_class": "import_error",
            "cause": cause_msg,
            "errors": [cause_msg],
        }
    }
    result = evaluator.evaluate(context)
    assert not result["passed"]
    assert result["check_status"] == "failed"
    # Detail should include the specific cause, not just "Tests import error"
    assert "circular import" in result["detail"]
    assert "cannot import name 'patient'" in result["detail"]
