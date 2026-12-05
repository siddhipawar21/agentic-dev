"""Regression tests for generated-code validation, pytest classification, and evaluation."""

from __future__ import annotations

import ast
import json
import subprocess

import pytest

from app.agents.coder import CoderAgent, order_paths, recover_leaked_json_tail
from app.agents.llm import parse_json_payload
from app.evaluation.feedback import build_feedback
from app.evaluation.harness import evaluation_harness
from app.graph.orchestrator import _finalize_fail
from app.services.sandbox import classify_pytest_result, execute_pytest
from app.services.workspace import workspace_service
from app.utils.security import redact_sensitive


VALID_TEST = 'def test_ok():\n    assert "héllo" == "héllo"\n'
BROKEN_TEST = 'def test_ok():\n    assert "héllo" == "héllo"\n"}],\n'
UNTERMINATED = 'def test_broken():\n    value = "unterminated\n'


class _ScriptedLLM:
    def __init__(self, responses: list[str]) -> None:
        self.responses = responses
        self.calls = 0
        self.name = "openai"

    def complete(self, system: str, user: str, max_output_tokens: int | None = None) -> tuple[str, dict]:
        del system, user, max_output_tokens
        index = min(self.calls, len(self.responses) - 1)
        self.calls += 1
        return self.responses[index], {"source": "test", "finish_reason": "stop"}


def _json_files(files: dict[str, str], notes: list[str] | None = None) -> str:
    return json.dumps(
        {
            "files": [{"path": path, "content": content} for path, content in files.items()],
            "notes": notes or [],
        }
    )


def _unwrap_json(raw: str) -> dict | None:
    text = raw.strip()
    if text.startswith("```"):
        body = text.split("\n", 1)[1] if "\n" in text else text
        closing = body.rfind("```")
        if closing >= 0:
            body = body[:closing]
        text = body.strip()
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        return None
    return data if isinstance(data, dict) else None


def _expand_legacy_bundle(raw_responses: list[str]) -> list[str]:
    """Turn an old one-shot files payload into a manifest plus one file per call."""
    if not raw_responses:
        return raw_responses
    first = _unwrap_json(raw_responses[0])
    files = (first or {}).get("files") if isinstance(first, dict) else None
    if not isinstance(files, list) or not files:
        return raw_responses
    if not all(isinstance(item, dict) and "content" in item and item.get("path") for item in files):
        return raw_responses
    paths = [str(item["path"]) for item in files]
    ordered = order_paths(paths)
    by_path = {str(item["path"]): item["content"] for item in files}
    manifest = {
        "files": [
            {
                "path": path,
                "purpose": "generated file",
                "depends_on": [],
                "syntax_validation": path.endswith(".py"),
                "required": True,
            }
            for path in ordered
        ]
    }
    expanded = [json.dumps(manifest)]
    expanded.extend(
        json.dumps({"path": path, "content": by_path[path], "complete": True}) for path in ordered
    )
    expanded.extend(raw_responses[1:])
    return expanded


def _run_coder(monkeypatch, project_id: str, raw_responses: list[str], **context):
    inst = _ScriptedLLM(_expand_legacy_bundle(raw_responses))
    monkeypatch.setattr("app.agents.coder.get_llm", lambda: inst)
    return CoderAgent().run(
        {
            "user_request": "Build a tested module",
            "project_id": project_id,
            "session_id": "pipeline-test",
            "plan": {"expected_output": "python tests"},
            **context,
        }
    )


def test_valid_generated_python_keeps_quotes_and_unicode(monkeypatch):
    result = _run_coder(monkeypatch, "valid-py", [_json_files({"src/app.py": VALID_TEST, "README.md": "# ok\n"})])
    assert result["generation_status"] == "ok"
    assert result["wrote_files"] is True
    text = workspace_service.read_file("valid-py", "src/app.py")
    assert '"héllo"' in text
    ast.parse(text)


def test_leaked_json_closer_is_removed_before_write(monkeypatch):
    recovered = recover_leaked_json_tail(BROKEN_TEST)
    assert recovered is not None
    ast.parse(recovered)
    assert '"}],' not in recovered
    assert '"héllo"' in recovered

    result = _run_coder(
        monkeypatch,
        "json-tail",
        [_json_files({"tests/test_main.py": BROKEN_TEST})],
        max_syntax_repairs=0,
    )
    assert result["repair_attempts"] == 0
    text = workspace_service.read_file("json-tail", "tests/test_main.py")
    ast.parse(text)
    assert not text.strip().endswith("}],")


def test_valid_python_containing_json_tokens_is_not_stripped(monkeypatch):
    content = "def test_token():\n    assert '\"}]' == '\"}]'\n"
    assert recover_leaked_json_tail(content) is None
    result = _run_coder(monkeypatch, "keep-tokens", [_json_files({"tests/test_main.py": content})])
    text = workspace_service.read_file("keep-tokens", "tests/test_main.py")
    assert "'\"}]'" in text
    ast.parse(text)
    assert result["generation_status"] == "ok"


def test_markdown_fence_is_unwrapped_without_dropping_string_contents(monkeypatch):
    content = 'def test_ok():\n    assert "keep" == "keep"\n'
    payload = _json_files({"tests/test_main.py": content})
    fenced = "```json\n" + payload + "\n```\n"
    assert parse_json_payload(fenced)["files"][0]["content"].count('"keep"') == 2
    manifest = json.dumps(
        {
            "files": [
                {
                    "path": "tests/test_main.py",
                    "purpose": "cover the module",
                    "depends_on": [],
                    "syntax_validation": True,
                    "required": True,
                }
            ]
        }
    )
    fenced_file = "```json\n" + json.dumps({"path": "tests/test_main.py", "content": content, "complete": True}) + "\n```\n"
    result = _run_coder(monkeypatch, "fenced-json", [manifest, fenced_file])
    text = workspace_service.read_file("fenced-json", "tests/test_main.py")
    assert '"keep"' in text
    ast.parse(text)
    assert result["wrote_files"] is True


def test_empty_and_missing_generated_files_are_failures(monkeypatch):
    empty = _run_coder(monkeypatch, "empty-file", [_json_files({"tests/test_main.py": "   \n"})])
    assert empty["wrote_files"] is False
    assert empty["generation_status"] == "failed"
    assert any("empty" in err.lower() for err in empty["errors"])
    assert "tests/test_main.py" not in workspace_service.existing_files("empty-file")

    missing = evaluation_harness.run(
        {
            "generated_files": [],
            "workspace": None,
            "plan": {"expected_output": "python tests"},
            "test_results": {},
            "review_results": {},
        }
    )
    assert missing["status"] == "FAIL"
    assert missing["score"] is None


def test_unterminated_string_is_repaired_then_validated(monkeypatch):
    fixed = "def test_broken():\n    value = \"closed\"\n    assert value == \"closed\"\n"
    result = _run_coder(
        monkeypatch,
        "repair-ok",
        [_json_files({"tests/test_main.py": UNTERMINATED}), _json_files({"tests/test_main.py": fixed})],
        max_syntax_repairs=2,
    )
    assert result["repair_attempts"] == 1
    assert result["generation_status"] == "ok"
    ast.parse(workspace_service.read_file("repair-ok", "tests/test_main.py"))


def test_identical_invalid_repair_stops_and_does_not_write(monkeypatch):
    result = _run_coder(
        monkeypatch,
        "repair-same",
        [_json_files({"tests/test_main.py": UNTERMINATED})],
        max_syntax_repairs=3,
    )
    assert result["repair_attempts"] == 1
    assert result["wrote_files"] is False
    assert result["generation_status"] == "failed"
    assert result["syntax_errors"]
    assert "tests/test_main.py" not in workspace_service.existing_files("repair-same")
    assert any("repeated" in note.lower() for note in result["notes"])


def test_repair_budget_exhausts_when_each_response_stays_invalid(monkeypatch):
    bodies = [
        'def test_a():\n    value = "one\n',
        'def test_b():\n    value = "two\n',
        'def test_c():\n    value = "three\n',
    ]
    result = _run_coder(
        monkeypatch,
        "repair-budget",
        [_json_files({"tests/test_main.py": body}) for body in bodies],
        max_syntax_repairs=2,
    )
    assert result["repair_attempts"] == 2
    assert result["wrote_files"] is False
    assert result["generation_status"] == "failed"
    assert workspace_service.existing_files("repair-budget") == []


def _project(project_id: str, files: dict[str, str]):
    for path, content in files.items():
        workspace_service.write_file(project_id, path, content)
    return workspace_service.project_dir(project_id)


def _passing_files() -> dict[str, str]:
    return {
        "src/__init__.py": "",
        "src/app.py": "def answer() -> int:\n    return 1\n",
        "tests/test_main.py": "from src.app import answer\n\ndef test_answer():\n    assert answer() == 1\n",
        "README.md": "# generated\n",
    }


def test_pytest_collection_syntax_error_is_not_a_pass():
    root = _project("collect-syntax", {"tests/test_main.py": UNTERMINATED, "README.md": "# x\n"})
    report = execute_pytest(root)
    assert report["executed"] is True
    assert report["status"] == "FAIL"
    assert report["failure_class"] == "syntax_error"
    assert report["reached_execution"] is False
    assert report["tests_run"] == 0
    assert report["returncode"] != 0


def test_assertion_failure_is_distinct_from_syntax_failure():
    files = _passing_files()
    files["tests/test_main.py"] = "from src.app import answer\n\ndef test_answer():\n    assert answer() == 2\n"
    report = execute_pytest(_project("assert-fail", files))
    assert report["failure_class"] == "assertion_failure"
    assert report["reached_execution"] is True
    assert report["tests_failed"] >= 1
    assert report["status"] == "FAIL"


def test_missing_dependency_is_not_an_assertion_failure():
    report = execute_pytest(
        _project(
            "missing-dep",
            {
                "tests/test_main.py": "import package_that_is_not_installed_zzqq\n\ndef test_import():\n    assert True\n",
            },
        )
    )
    assert report["failure_class"] == "missing_dependency"
    assert report["status"] == "FAIL"
    assert report["reached_execution"] is False


def test_runtime_exception_is_distinguished():
    report = execute_pytest(
        _project(
            "runtime-exc",
            {"tests/test_main.py": "def test_boom():\n    raise RuntimeError('boom')\n"},
        )
    )
    assert report["failure_class"] == "runtime_exception"
    assert report["reached_execution"] is True
    assert report["status"] == "FAIL"


def test_pytest_timeout_is_classified(monkeypatch):
    def raise_timeout(*args, **kwargs):
        del kwargs
        raise subprocess.TimeoutExpired(cmd=args[0], timeout=1)

    monkeypatch.setattr("app.services.sandbox.subprocess.run", raise_timeout)
    report = execute_pytest(_project("timeout-case", {"tests/test_main.py": VALID_TEST}), timeout=1)
    assert report["failure_class"] == "timeout"
    assert report["timed_out"] is True
    assert report["status"] == "FAIL"
    assert report["reached_execution"] is False
    assert report["executed"] is True


def test_pytest_infrastructure_failure_is_separate(tmp_path):
    report = execute_pytest(tmp_path)
    assert report["failure_class"] == "infrastructure"
    assert report["executed"] is False
    assert report["status"] == "FAIL"
    assert report["reached_execution"] is False


def test_successful_pytest_run_can_pass_evaluation():
    root = _project("eval-pass", _passing_files())
    report = execute_pytest(root)
    assert report["failure_class"] == "passed"
    assert report["status"] == "PASS"
    assert report["tests_run"] >= 1
    assert report["reached_execution"] is True
    evaluation = evaluation_harness.run(
        {
            "generated_files": list(_passing_files()),
            "workspace": str(root),
            "plan": {"expected_output": "python tests"},
            "test_results": report,
            "review_results": {"status": "PASS", "issues": []},
        }
    )
    assert evaluation["status"] == "PASS"
    names = {item["name"]: item.get("check_status") for item in evaluation["criteria"]}
    assert names["tests"] == "passed"
    assert names["syntax"] == "passed"


def test_failed_or_unexecuted_evaluation_cannot_pass():
    root = _project("eval-fail", {"tests/test_main.py": UNTERMINATED, "src/app.py": "x = 1\n", "README.md": "# x\n"})
    report = execute_pytest(root)
    evaluation = evaluation_harness.run(
        {
            "generated_files": ["tests/test_main.py", "src/app.py", "README.md"],
            "workspace": str(root),
            "plan": {"expected_output": "python tests"},
            "test_results": report,
            "review_results": {"status": "PASS", "issues": []},
        }
    )
    assert evaluation["status"] == "FAIL"
    assert report["failure_class"] == "syntax_error"

    spoofed = evaluation_harness.run(
        {
            "generated_files": ["tests/test_main.py", "src/app.py", "README.md"],
            "workspace": str(root),
            "plan": {"expected_output": "python tests"},
            "test_results": {
                "status": "PASS",
                "executed": True,
                "reached_execution": False,
                "failure_class": "collection_error",
                "tests_run": 1,
                "tests_passed": 1,
                "tests_failed": 0,
            },
            "review_results": {"status": "PASS", "issues": []},
        }
    )
    assert spoofed["status"] == "FAIL"

    unexecuted = evaluation_harness.run(
        {
            "generated_files": list(_passing_files()),
            "workspace": str(_project("eval-unrun", _passing_files())),
            "plan": {"expected_output": "python tests"},
            "test_results": {"status": "PASS", "executed": False, "tests_run": 0},
            "review_results": {},
        }
    )
    assert unexecuted["status"] == "FAIL"
    review = next(item for item in unexecuted["criteria"] if item["name"] == "review")
    assert review["check_status"] == "unexecuted"
    assert review["detail"] == "Reviewer did not run"


def test_feedback_routes_syntax_and_infrastructure_separately():
    syntax = build_feedback(
        {"status": "FAIL", "failures": ["Syntax errors"], "feedback": []},
        {"status": "FAIL", "executed": False, "failure_class": "syntax_error", "errors": ["tests/test_main.py: line 2"]},
        {"status": "PASS"},
    )
    assert syntax["reexecution_target"] == "coder"
    assert "CODE ERROR" in syntax["reason"]

    infra = build_feedback(
        {"status": "FAIL", "failures": ["runner"], "feedback": []},
        {"status": "FAIL", "failure_class": "infrastructure"},
        None,
    )
    assert infra["reexecution_target"] == "tester"

    final = _finalize_fail(
        {
            "status": "running",
            "iteration_count": 3,
            "max_iterations": 3,
            "evaluation_result": {"status": "FAIL", "failures": ["Syntax errors"]},
            "identical_failure_count": 2,
            "test_results": {"status": "FAIL", "failure_class": "syntax_error"},
        }
    )
    assert final["final_output"]["success"] is False
    assert final["status"] == "failed"
    assert "repeated" in final["final_output"]["stop_reason"].lower()


def test_classifier_does_not_treat_collection_summary_as_executed_tests():
    report = classify_pytest_result(
        "ERROR collecting tests/test_main.py\nE   SyntaxError: unterminated string literal (detected at line 2)\n1 error in 0.01s\n",
        2,
        executed=True,
    )
    assert report["failure_class"] == "syntax_error"
    assert report["tests_run"] == 0
    assert report["status"] == "FAIL"


def test_memory_redacts_secrets_and_stays_on_the_project():
    from app.memory.service import memory_service

    assert "super-secret" not in redact_sensitive("api_key=super-secret")
    stored = memory_service.store_memory(
        "api_key=super-secret-value should not be stored raw",
        project_id="pipeline-secret",
        session_id="s",
        agent="coder",
        memory_type="code",
    )
    got = memory_service.retrieve_memory(stored)
    assert got is not None
    assert "super-secret-value" not in got["content"]
    other = memory_service.store_memory(
        "unrelated task from another project",
        project_id="pipeline-other",
        session_id="s",
        agent="coder",
        memory_type="code",
    )
    hits = memory_service.search_semantic_memory("unrelated task", project_id="pipeline-secret")
    assert all(hit["id"] != other for hit in hits)
    memory_service.delete_memory(stored)
    memory_service.delete_memory(other)


def test_tester_reports_syntax_before_pytest(monkeypatch):
    from app.agents.tester import TesterAgent

    _project("tester-syntax", {"tests/test_main.py": UNTERMINATED})

    def fail_if_called(*args, **kwargs):
        del args, kwargs
        raise AssertionError("pytest should not run when syntax validation already failed")

    monkeypatch.setattr("app.agents.tester.execute_pytest", fail_if_called)
    result = TesterAgent().run({"project_id": "tester-syntax", "session_id": "s"})
    assert result["status"] == "FAIL"
    assert result["failure_class"] == "syntax_error"
    assert result["executed"] is False
    assert result["reached_execution"] is False
    assert result["tests_run"] == 0
    assert "test_main.py" in result["errors"][0]


def test_home_directory_failure_is_an_environment_error_not_an_assertion():
    report = classify_pytest_result(
        "\n".join(
            [
                "E   RuntimeError: Could not determine home directory.",
                "E   ImportError: cannot import name 'create_app' from 'app'",
                "ERROR tests/test_api.py",
            ]
        ),
        2,
        executed=True,
    )
    assert report["failure_class"] == "infrastructure"
    assert report["status"] == "FAIL"
    assert report["reached_execution"] is False
    assert report["tests_run"] == 0


def test_pytest_exit_code_2_is_not_automatically_a_missing_dependency():
    report = classify_pytest_result(
        "\n".join(
            [
                "ERROR collecting tests/test_api.py",
                "E   ValueError: bad fixture",
                "!!!!!!!!!!!!!!!!!!! Interrupted: 1 error during collection !!!!!!!!!!!!!!!!!!!",
                "1 error in 0.01s",
            ]
        ),
        2,
        executed=True,
    )
    assert report["failure_class"] == "collection_error"
    assert report["status"] == "FAIL"
    assert report["reached_execution"] is False
    assert "ValueError: bad fixture" in report["cause"]


def test_assertion_text_that_mentions_pip_is_still_an_assertion_failure():
    report = classify_pytest_result(
        "E   AssertionError: run pip install fastapi\n1 failed in 0.01s\n",
        1,
        executed=True,
    )
    assert report["failure_class"] == "assertion_failure"
    assert report["status"] == "FAIL"
    assert report["reached_execution"] is True
    assert "AssertionError: run pip install fastapi" in report["cause"]
    assert report["failure_class"] != "missing_dependency"


def test_pytest_configuration_error_is_not_a_missing_dependency():
    report = classify_pytest_result(
        "ERROR: file or directory not found: tests\n",
        4,
        executed=True,
    )
    assert report["failure_class"] == "config_error"
    assert report["status"] == "FAIL"
    assert report["reached_execution"] is False


def test_startup_failure_is_not_an_assertion_or_a_pass():
    report = classify_pytest_result(
        "E   RuntimeError: Application startup failed\n1 error in 0.2s\n",
        1,
        executed=True,
    )
    assert report["failure_class"] == "build_failure"
    assert report["status"] == "FAIL"
    assert report["reached_execution"] is False
    assert "Application startup failed" in report["cause"]


def test_local_package_import_is_an_application_error_not_a_missing_dependency():
    report = execute_pytest(
        _project(
            "app-import-defect",
            {
                "main.py": "value = 1\n",
                "requirements.txt": "fastapi>=0.100.0\npytest>=7.4.0\n",
                "tests/test_api.py": "from app.main import app\n\ndef test_app():\n    assert app is not None\n",
            },
        )
    )
    assert report["failure_class"] == "import_error"
    assert report["status"] == "FAIL"
    assert report["reached_execution"] is False
    assert report["tests_run"] == 0
    assert "ModuleNotFoundError: No module named 'app'" in report["log"]
    assert "from app.main import app" in report["log"]
    assert "No module named 'app'" in report["cause"]
    assert "from app.main import app" in report["cause"]
    assert "application import" in report["cause"]
    assert report["interpreter"]
    evaluation = evaluation_harness.run(
        {
            "generated_files": ["main.py", "requirements.txt", "tests/test_api.py"],
            "workspace": str(_project("app-import-defect", {})),
            "plan": {"expected_output": "python tests"},
            "test_results": report,
            "review_results": {"status": "PASS", "issues": []},
        }
    )
    assert evaluation["status"] == "FAIL"


def test_cannot_import_name_is_an_application_import_error():
    report = execute_pytest(
        _project(
            "cannot-import-name",
            {
                "app/__init__.py": "",
                "tests/test_api.py": "from app import create_app\n\ndef test_app():\n    assert create_app() is not None\n",
            },
        )
    )
    assert report["failure_class"] == "import_error"
    assert report["status"] == "FAIL"
    assert "cannot import name 'create_app'" in report["log"]
    assert "cannot import name 'create_app'" in report["cause"]
    assert report["failure_class"] != "missing_dependency"


def test_declared_missing_package_stays_a_dependency_error():
    report = execute_pytest(
        _project(
            "declared-missing-dep",
            {
                "requirements.txt": "package_that_is_not_installed_zzqq==1.0.0\n",
                "tests/test_main.py": "import package_that_is_not_installed_zzqq\n\ndef test_import():\n    assert True\n",
            },
        )
    )
    assert report["failure_class"] == "missing_dependency"
    assert report["status"] == "FAIL"
    assert report["reached_execution"] is False
    assert "No module named 'package_that_is_not_installed_zzqq'" in report["log"]
    assert "No module named 'package_that_is_not_installed_zzqq'" in report["cause"]
    assert "environment error" in report["cause"]


def test_diagnosis_names_the_application_import():
    from app.services.diagnosis import _infer_cause

    root = _project(
        "diagnosis-app-import",
        {
            "main.py": "value = 1\n",
            "requirements.txt": "pytest>=7.4.0\n",
            "tests/test_api.py": "from app.main import app\n\ndef test_app():\n    assert app\n",
        },
    )
    report = execute_pytest(root)
    cause, suggestions = _infer_cause(
        report["log"],
        {"failure_class": "missing_dependency", "executed": True, "returncode": 2},
        {},
        None,
        classified=report,
    )
    assert report["failure_class"] == "import_error"
    assert "No module named 'app'" in cause
    assert "application import" in cause.lower()
    assert suggestions
    assert "passing test" in " ".join(suggestions).lower()


def test_generated_pytest_does_not_import_the_platform_package():
    report = execute_pytest(
        _project(
            "platform-import-leak",
            {
                "tests/test_api.py": "import app.main\n\ndef test_import():\n    assert app.main is not None\n",
            },
        )
    )
    log = report["log"].replace("/", "\\")
    assert "backend\\app\\main.py" not in log
    assert "Could not determine home directory" not in report["log"]
    assert "chromadb" not in report["log"].lower()
    assert report["failure_class"] == "missing_dependency"
    assert report["reached_execution"] is False
    assert report["status"] == "FAIL"


def test_sandbox_provides_a_home_directory_for_pytest():
    report = execute_pytest(
        _project(
            "sandbox-home",
            {"tests/test_home.py": "from pathlib import Path\n\ndef test_home():\n    assert Path.home().is_dir()\n"},
        )
    )
    assert report["failure_class"] == "passed", report["log"]
    assert report["reached_execution"] is True
