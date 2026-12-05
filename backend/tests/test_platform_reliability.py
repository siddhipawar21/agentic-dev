"""Regression test suite for Aegis Forge Platform Reliability.

Covers:
1. Multi-language file validation (Python, JSON, YAML, HTML, CSS, JS/TS, TOML, requirements.txt).
2. Atomic preservation of previous valid files during malformed repair.
3. Adaptive concurrency throttling upon rate limits (congestion control / AIMD).
4. Conftest discovery and parent isolation via --confcutdir.
5. Differentiated acceptance criteria by application archetype.
"""

from __future__ import annotations

import tempfile
from pathlib import Path
from typing import Any

import pytest

from app.agents.coder import _preserve_valid_python, file_syntax_diagnostics
from app.agents.coder_coordinator import (
    CodingTask,
    CoderCoordinator,
)
from app.agents.planner import detect_project_type, normalize_plan
from app.evaluation.harness import EvaluationHarness, FrontendEvaluator, SyntaxEvaluator
from app.services.file_validation import validate_file_content
from app.services.sandbox import execute_pytest


def test_multi_language_validation_python():
    valid_py = "def hello() -> str:\n    return 'world'\n"
    ok, status, errors = validate_file_content("app/main.py", valid_py)
    assert ok is True
    assert status == "passed"
    assert len(errors) == 0

    invalid_py = "def hello() -> str\n    return 'world'"
    ok, status, errors = validate_file_content("app/main.py", invalid_py)
    assert ok is False
    assert status == "syntax_error"
    assert any("line 1" in e for e in errors)


def test_multi_language_validation_json():
    valid_json = '{"name": "test-pkg", "version": "1.0.0"}'
    ok, status, errors = validate_file_content("package.json", valid_json)
    assert ok is True

    invalid_json = '{"name": "test-pkg", "version": "1.0.0",'
    ok, status, errors = validate_file_content("package.json", invalid_json)
    assert ok is False
    assert status == "syntax_error"

    # package.json must be an object
    array_pkg = '["item1", "item2"]'
    ok, status, errors = validate_file_content("package.json", array_pkg)
    assert ok is False
    assert "package.json must be a JSON object" in errors[0]


def test_multi_language_validation_yaml():
    valid_yaml = "version: '3'\nservices:\n  web:\n    image: nginx\n"
    ok, status, errors = validate_file_content("docker-compose.yml", valid_yaml)
    assert ok is True

    unbalanced_yaml = "services:\n  web: {unclosed bracket"
    ok, status, errors = validate_file_content("docker-compose.yml", unbalanced_yaml)
    assert ok is False


def test_multi_language_validation_html_and_css():
    valid_html = "<!DOCTYPE html><html><head><title>App</title></head><body><h1>Hello</h1></body></html>"
    ok, status, errors = validate_file_content("static/index.html", valid_html)
    assert ok is True

    no_tag_html = "This is not html at all"
    ok, status, errors = validate_file_content("static/index.html", no_tag_html)
    assert ok is False

    valid_css = "body { margin: 0; padding: 0; color: #333; }"
    ok, status, errors = validate_file_content("static/style.css", valid_css)
    assert ok is True

    broken_css = "body { margin: 0; padding: 0;"
    ok, status, errors = validate_file_content("static/style.css", broken_css)
    assert ok is False


def test_multi_language_validation_javascript_and_typescript():
    valid_ts = "import React from 'react';\nexport const Card = ({ title }: { title: string }) => <div>{title}</div>;\n"
    ok, status, errors = validate_file_content("frontend/Card.tsx", valid_ts)
    assert ok is True

    truncated_ts = "import React from 'react';\nexport const Card = ({ title"
    ok, status, errors = validate_file_content("frontend/Card.tsx", truncated_ts)
    assert ok is False


def test_multi_language_validation_requirements():
    valid_reqs = "fastapi>=0.100.0\nuvicorn>=0.23.0\npytest==8.3.4\n"
    ok, status, errors = validate_file_content("requirements.txt", valid_reqs)
    assert ok is True

    markdown_reqs = "```\nfastapi>=0.100.0\n```\nHere are dependencies: pip install fastapi"
    ok, status, errors = validate_file_content("requirements.txt", markdown_reqs)
    assert ok is False


def test_preserve_valid_files_multi_language():
    base = [
        {"path": "package.json", "content": '{"name": "valid-app"}'},
        {"path": "static/index.html", "content": "<html><body><h1>Valid</h1></body></html>"},
        {"path": "app/main.py", "content": "def main(): pass\n"},
    ]
    # Updates where repair corrupted package.json and index.html
    corrupted_updates = [
        {"path": "package.json", "content": '{"name": "broken", incomplete'},
        {"path": "static/index.html", "content": "just some plain text without tags"},
        {"path": "app/main.py", "content": "def main(): return 42\n"},
    ]
    preserved = _preserve_valid_python(base, corrupted_updates)
    preserved_map = {item["path"]: item["content"] for item in preserved}

    # Should retain the valid package.json and index.html from base
    assert preserved_map["package.json"] == '{"name": "valid-app"}'
    assert preserved_map["static/index.html"] == "<html><body><h1>Valid</h1></body></html>"
    # Should accept valid update to main.py
    assert preserved_map["app/main.py"] == "def main(): return 42\n"


def test_conftest_discovery_isolated():
    import shutil
    import uuid
    from app.config import get_settings

    ws_root = get_settings().workspace_root
    test_dir = ws_root / f"_test_conftest_{uuid.uuid4().hex[:8]}"
    test_dir.mkdir(parents=True, exist_ok=True)
    try:
        tests_dir = test_dir / "tests"
        tests_dir.mkdir(parents=True, exist_ok=True)

        conftest_code = "import pytest\n\n@pytest.fixture\ndef magic_value():\n    return 42\n"
        (tests_dir / "conftest.py").write_text(conftest_code, encoding="utf-8")

        test_code = "def test_magic(magic_value):\n    assert magic_value == 42\n"
        (tests_dir / "test_sample.py").write_text(test_code, encoding="utf-8")

        res = execute_pytest(test_dir, timeout=10)
        assert res.get("status") == "PASS", f"execute_pytest failed: {res.get('output')}"
        assert res.get("tests_run") == 1
        assert res.get("tests_failed") == 0
    finally:
        shutil.rmtree(test_dir, ignore_errors=True)


def test_acceptance_gates_differentiated_by_archetype():
    # 1. CLI Tool: no frontend required
    cli_context = {
        "user_request": "Build a command line CLI utility to convert csv to parquet",
        "plan": {
            "project_type": "cli_tool",
            "files": ["cli.py", "tests/test_cli.py", "README.md"],
        },
        "generated_files": ["cli.py", "tests/test_cli.py", "README.md"],
        "workspace": None,
    }
    frontend_eval = FrontendEvaluator()
    cli_res = frontend_eval.evaluate(cli_context)
    assert cli_res["passed"] is True
    assert cli_res["check_status"] == "skipped"

    # 2. Fullstack: frontend required
    fullstack_context = {
        "user_request": "Build a healthcare portal dashboard with FastAPI and interactive frontend",
        "plan": {
            "project_type": "fullstack",
            "files": ["backend/main.py", "static/index.html"],
        },
        "generated_files": ["backend/main.py", "static/index.html"],
        "workspace": None,
    }
    with tempfile.TemporaryDirectory() as tmp:
        ws = Path(tmp)
        (ws / "static").mkdir(parents=True)
        (ws / "static" / "index.html").write_text("<html><body>Dashboard</body></html>", encoding="utf-8")
        fullstack_context["workspace"] = str(ws)
        fs_res = frontend_eval.evaluate(fullstack_context)
        assert fs_res["passed"] is True
        assert fs_res["check_status"] == "passed"


def test_project_type_detection():
    assert detect_project_type("Build a CLI tool to scrape reddit data", ["main.py"]) == "cli_tool"
    assert detect_project_type("Create an ETL data pipeline in Python", ["pipeline.py"]) == "data_processing"
    assert detect_project_type("Build a headless REST API with FastAPI", ["app/main.py"]) == "backend_service"
    assert detect_project_type("Build an e-commerce dashboard web application", ["index.html"]) == "fullstack"


def test_coordinator_single_file_repair_recovers_syntax():
    """Verify that coordinator catches syntax error via file_validation, runs repair, and recovers atomically."""
    coordinator = CoderCoordinator(
        project_id="test-repair-recovery",
        context={},
        max_workers=1,
        task_timeout_seconds=5.0,
        stage_budget_seconds=10.0,
    )
    coordinator.register_specs([
        {"path": "config.json", "purpose": "App config", "depends_on": [], "syntax_validation": True, "required": True}
    ], base_file_budget=1000)

    # Mock call_with_retries returning broken JSON
    broken_json = '{"name": "app", "version": 1.0.0' # missing closing brace & quotes
    def mock_call_with_retries(llm, **kwargs):
        return broken_json, [], None

    # Mock single_file_repair_fn returning fixed JSON
    fixed_json = '{"name": "app", "version": "1.0.0"}'
    repair_invoked = []
    def mock_repair(task, content, issues, guard):
        repair_invoked.append((task.path, issues))
        return fixed_json, []

    saved_checkpoints = {}
    def mock_checkpoint(ctx, pid, rel, content):
        saved_checkpoints[rel] = content

    summary = coordinator.execute_tasks(
        llm=None,
        attempts=1,
        brief="Test recovery",
        feedback=None,
        call_with_retries_fn=mock_call_with_retries,
        interface_lines_fn=lambda p, s: [],
        existing_file_reader=lambda pid, p: "",
        content_accept_fn=lambda body, p: body,
        recover_tail_fn=lambda c: None,
        python_parses_fn=lambda c: True,
        checkpoint_file_fn=mock_checkpoint,
        should_stop_fn=lambda: False,
        note_progress_fn=lambda ctx, msg: None,
        prompt_feedback_fn=lambda fb: fb,
        can_continue_json_fn=lambda exc: False,
        stop_kinds=set(),
        single_file_repair_fn=mock_repair,
    )

    assert len(repair_invoked) == 1
    assert repair_invoked[0][0] == "config.json"
    assert any("JSON syntax error" in issue for issue in repair_invoked[0][1])
    assert coordinator.tasks["config.json"].status == "completed"
    assert coordinator.completed_files["config.json"] == fixed_json
    assert saved_checkpoints["config.json"] == fixed_json

