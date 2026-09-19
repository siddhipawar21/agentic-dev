from __future__ import annotations

import re
from typing import Any

from app.agents.base import BaseAgent
from app.services.sandbox import run_pytest
from app.services.workspace import workspace_service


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
            result = {
                "status": "FAIL",
                "tests_run": 0,
                "tests_passed": 0,
                "tests_failed": 0,
                "errors": ["No generated files exist on disk. Tests were not executed."],
                "recommendations": ["Coder must write files into generated_projects/<project_id>/."],
                "log": "",
                "executed": False,
                "project_structure": structure,
                "agent": self.name,
                "demo_simulated": False,
            }
            self._remember(project_id, session_id, result)
            return result

        if not has_tests:
            result = {
                "status": "FAIL",
                "tests_run": 0,
                "tests_passed": 0,
                "tests_failed": 0,
                "errors": ["No tests/ directory or test_*.py files found in the generated workspace."],
                "recommendations": ["Coder should add pytest tests under tests/."],
                "log": "",
                "executed": False,
                "project_structure": structure,
                "agent": self.name,
                "demo_simulated": False,
            }
            self._remember(project_id, session_id, result)
            return result

        log, returncode, executed = run_pytest(root)
        counts = _parse_pytest(log, returncode) if executed else {"tests_run": 0, "tests_passed": 0, "tests_failed": 0}
        status = "PASS" if executed and returncode == 0 and counts["tests_failed"] == 0 and counts["tests_run"] > 0 else "FAIL"
        errors: list[str] = []
        if not executed:
            errors.append("pytest was not executed.")
        elif returncode != 0:
            errors.append("pytest exited with a non-zero status. See execution log.")
        if executed and counts["tests_run"] == 0:
            errors.append("No tests were collected.")
        result = {
            "status": status,
            "tests_run": counts["tests_run"],
            "tests_passed": counts["tests_passed"],
            "tests_failed": counts["tests_failed"],
            "errors": errors,
            "recommendations": [] if status == "PASS" else ["Fix failing tests; failure log is attached for the Coder."],
            "log": log[-8000:],
            "executed": executed,
            "project_structure": structure,
            "agent": self.name,
            "demo_simulated": False,
        }
        self._remember(project_id, session_id, result)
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
    passed = failed = 0
    m = re.search(r"(\d+) passed", log)
    if m:
        passed = int(m.group(1))
    m = re.search(r"(\d+) failed", log)
    if m:
        failed = int(m.group(1))
    m = re.search(r"(\d+) error", log)
    if m and failed == 0 and returncode != 0:
        failed = int(m.group(1))
    return {"tests_run": passed + failed, "tests_passed": passed, "tests_failed": failed}
