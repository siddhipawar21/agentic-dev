from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path
from typing import Any

from app.agents.base import BaseAgent
from app.services.workspace import workspace_service


ALLOWED_TEST_CMDS = (
    [sys.executable, "-m", "pytest", "tests", "-q", "--tb=short"],
)


class TesterAgent(BaseAgent):
    name = "tester"

    def run(self, context: dict[str, Any]) -> dict[str, Any]:
        project_id = context["project_id"]
        session_id = context.get("session_id", "")
        root = workspace_service.project_dir(project_id)
        tests_dir = root / "tests"
        structure = workspace_service.list_tree(project_id)

        if not tests_dir.exists():
            result = {
                "status": "FAIL",
                "tests_run": 0,
                "tests_passed": 0,
                "tests_failed": 0,
                "errors": ["No tests/ directory found in the generated workspace."],
                "recommendations": ["Coder should add pytest tests under tests/."],
                "log": "",
                "executed": False,
                "project_structure": structure,
                "agent": self.name,
            }
            self._remember(project_id, session_id, result)
            return result

        log, returncode = self._run_pytest(root)
        counts = _parse_pytest(log, returncode)
        status = "PASS" if returncode == 0 and counts["tests_failed"] == 0 and counts["tests_run"] > 0 else "FAIL"
        errors: list[str] = []
        if returncode != 0:
            errors.append("pytest exited with a non-zero status. See execution log.")
        if counts["tests_run"] == 0:
            errors.append("No tests were collected.")
        result = {
            "status": status,
            "tests_run": counts["tests_run"],
            "tests_passed": counts["tests_passed"],
            "tests_failed": counts["tests_failed"],
            "errors": errors,
            "recommendations": [] if status == "PASS" else ["Fix failing tests before evaluation can pass."],
            "log": log[-8000:],
            "executed": True,
            "project_structure": structure,
            "agent": self.name,
            "demo_simulated": False,
        }
        self._remember(project_id, session_id, result)
        return result

    def _run_pytest(self, cwd: Path) -> tuple[str, int]:
        env = {
            "PATH": os.environ.get("PATH", ""),
            "PYTHONPATH": str(cwd),
            "PYTHONDONTWRITEBYTECODE": "1",
            "HOME": os.environ.get("HOME", "/tmp"),
        }
        try:
            proc = subprocess.run(
                ALLOWED_TEST_CMDS[0],
                cwd=str(cwd),
                capture_output=True,
                text=True,
                timeout=45,
                env=env,
                check=False,
            )
        except subprocess.TimeoutExpired:
            return "ERROR: pytest timed out after 45s", 1
        except OSError as exc:
            return f"ERROR: could not execute pytest: {exc}", 1
        out = (proc.stdout or "") + ("\n" + proc.stderr if proc.stderr else "")
        return out.strip(), proc.returncode

    def _remember(self, project_id: str, session_id: str, result: dict[str, Any]) -> None:
        self.memory.store_memory(
            f"Test {result['status']}: run={result['tests_run']} passed={result['tests_passed']} failed={result['tests_failed']} errors={result['errors']}",
            project_id=project_id,
            session_id=session_id,
            agent=self.name,
            memory_type="test" if result["status"] == "PASS" else "failure",
        )


def _parse_pytest(log: str, returncode: int) -> dict[str, int]:
    passed = failed = 0
    import re

    m = re.search(r"(\d+) passed", log)
    if m:
        passed = int(m.group(1))
    m = re.search(r"(\d+) failed", log)
    if m:
        failed = int(m.group(1))
    if passed == 0 and failed == 0:
        if returncode == 0 and "passed" in log:
            passed = 1
    return {"tests_run": passed + failed, "tests_passed": passed, "tests_failed": failed}
