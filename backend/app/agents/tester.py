from __future__ import annotations

from typing import Any

from app.agents.base import BaseAgent
from app.agents.coder import python_syntax_diagnostics
from app.config import get_settings
from app.services.precheck import validate_generated_project
from app.services.sandbox import execute_pytest, parse_pytest_counts
from app.services.workspace import workspace_service

_RECOMMENDATIONS = {
    "syntax_error": "Fix the reported Python syntax error and return the complete file before pytest runs.",
    "collection_error": "Pytest could not collect tests. Fix the test module before treating this as an assertion failure.",
    "import_error": "Fix the application import named in the traceback. Do not install a package that the project does not declare.",
    "config_error": "Fix the pytest configuration or arguments. This is not a test assertion failure.",
    "build_failure": "Fix the build or startup error in the traceback before treating this as an assertion failure.",
    "assertion_failure": "A test assertion failed. Update the implementation or the test to match the requested behavior.",
    "missing_dependency": "A required package is missing from the pytest interpreter. This is an environment problem, not an assertion failure.",
    "runtime_exception": "A test raised a runtime exception. Use the traceback to fix the failing code.",
    "timeout": "The test runner timed out before producing a result.",
    "infrastructure": "The test runner could not be started. This is an environment problem, not a code defect.",
    "no_tests": "No tests were collected. Add a pytest module under tests/.",
    "test_failure": "Pytest failed. Use the execution log to fix the generated project.",
}


class TesterAgent(BaseAgent):
    name = "tester"

    def run(self, context: dict[str, Any]) -> dict[str, Any]:
        project_id = context["project_id"]
        session_id = context.get("session_id", "")
        root = workspace_service.project_dir(project_id)
        structure = workspace_service.list_tree(project_id)
        on_disk = workspace_service.existing_files(project_id)
        has_tests = (root / "tests").exists() or any(
            p.startswith("test_") or "/test_" in p or p.endswith("_test.py") for p in on_disk
        )

        if not on_disk:
            result = self._result(
                structure,
                status="FAIL",
                failure_class="no_tests",
                executed=False,
                reached_execution=False,
                errors=["No generated files exist on disk. Tests were not executed."],
                recommendations=["Coder must write files into generated_projects/<project_id>/."],
            )
            self._remember(project_id, session_id, result)
            return result

        if not has_tests:
            precheck = validate_generated_project(root)
            result = self._result(
                structure,
                status="FAIL",
                failure_class="no_tests",
                executed=False,
                reached_execution=False,
                errors=["No tests/ directory or test_*.py files found in the generated workspace."] + list(precheck.get("errors") or []),
                affected_files=list(precheck.get("affected_files") or []),
                precheck=precheck,
                recommendations=[_RECOMMENDATIONS["no_tests"]],
            )
            self._remember(project_id, session_id, result)
            return result

        syntax = _syntax_on_disk(project_id, on_disk)
        if syntax:
            result = self._result(
                structure,
                status="FAIL",
                failure_class="syntax_error",
                executed=False,
                reached_execution=False,
                errors=[item["text"] for item in syntax],
                affected_files=[item["path"] for item in syntax if item.get("path")],
                command="python -m py_compile",
                recommendations=[_RECOMMENDATIONS["syntax_error"]],
                log="\n".join(f"{item['text']}\n{item['excerpt']}".rstrip() for item in syntax)[-8000:],
            )
            self._remember(project_id, session_id, result)
            return result

        report = execute_pytest(root)
        precheck = validate_generated_project(root)

        # Autonomous dependency resolution and auto-heal
        if report.get("status") != "PASS" and report.get("failure_class") == "missing_dependency":
            from app.services.dependency_manager import dependency_manager

            install_res = dependency_manager.ensure_project_dependencies(root, error_log=str(report.get("log") or ""))
            if install_res.get("ok") and install_res.get("installed"):
                # Retest automatically after installing missing dependencies
                report = execute_pytest(root)
                precheck = validate_generated_project(root)
        affected_files: list[str] = []
        for path in list(report.get("affected_files") or []) + list(precheck.get("affected_files") or []):
            if path and path not in affected_files:
                affected_files.append(str(path))
        failure_class = str(report["failure_class"])
        errors: list[str] = []
        cause = str(report.get("cause") or "").strip()
        if cause:
            errors.append(cause)
        if not report["executed"]:
            errors.append("pytest was not executed.")
        elif failure_class == "timeout":
            errors.append(str(report["log"]))
        elif report["returncode"] != 0:
            errors.append(f"pytest exited with status {report['returncode']} ({failure_class}).")
        if report["executed"] and int(report["tests_run"]) == 0 and failure_class != "import_error":
            errors.append("No tests were collected or executed.")
        if failure_class == "import_error":
            errors.append("No tests were collected or executed. The failure is an application import, not a missing installed package.")
        if failure_class == "syntax_error":
            errors.append("Python syntax error during pytest collection. Tests were not executed.")
        result = self._result(
            structure,
            status=str(report["status"]),
            failure_class=failure_class,
            executed=bool(report["executed"]),
            reached_execution=bool(report["reached_execution"]),
            tests_run=int(report["tests_run"]),
            tests_passed=int(report["tests_passed"]),
            tests_failed=int(report["tests_failed"]),
            tests_errors=int(report["tests_errors"]),
            tests_skipped=int(report["tests_skipped"]),
            returncode=report["returncode"],
            timed_out=bool(report["timed_out"]),
            cause=cause,
            interpreter=str(report.get("interpreter") or ""),
            errors=errors,
            affected_files=affected_files,
            precheck=precheck,
            command="python -m pytest",
            recommendations=[] if report["status"] == "PASS" else [_RECOMMENDATIONS.get(failure_class, _RECOMMENDATIONS["test_failure"])],
            log=str(report["log"])[-get_settings().max_log_bytes :],
        )
        self._remember(project_id, session_id, result)
        return result

    def _result(self, structure: list[dict], **fields: Any) -> dict[str, Any]:
        result = {
            "status": "FAIL",
            "tests_run": 0,
            "tests_passed": 0,
            "tests_failed": 0,
            "tests_errors": 0,
            "tests_skipped": 0,
            "errors": [],
            "affected_files": [],
            "precheck": {},
            "command": "python -m pytest",
            "recommendations": [],
            "log": "",
            "executed": False,
            "reached_execution": False,
            "failure_class": "test_failure",
            "cause": "",
            "interpreter": "",
            "timed_out": False,
            "returncode": None,
            "project_structure": structure,
            "agent": self.name,
            "demo_simulated": False,
        }
        result.update(fields)
        return result

    def _remember(self, project_id: str, session_id: str, result: dict[str, Any]) -> None:
        self.memory.store_memory(
            f"Test {result['status']}: executed={result['executed']} run={result['tests_run']} passed={result['tests_passed']} failed={result['tests_failed']} errors={result['errors']}",
            project_id=project_id,
            session_id=session_id,
            agent=self.name,
            memory_type="test" if result["status"] == "PASS" else "failure",
        )


def _parse_pytest(log: str, returncode: int) -> dict[str, int]:
    del returncode
    counts = parse_pytest_counts(log)
    return {
        "tests_run": counts["tests_run"],
        "tests_passed": counts["tests_passed"],
        "tests_failed": counts["tests_failed"],
    }


def _syntax_on_disk(project_id: str, on_disk: list[str]) -> list[dict[str, Any]]:
    files: list[dict[str, str]] = []
    for rel in on_disk:
        if not rel.endswith(".py"):
            continue
        try:
            files.append({"path": rel, "content": workspace_service.read_file(project_id, rel)})
        except OSError as exc:
            return [
                {
                    "path": rel,
                    "line": None,
                    "message": str(exc),
                    "excerpt": "",
                    "text": f"{rel}: could not read file before pytest: {exc}",
                }
            ]
    return python_syntax_diagnostics(files)
