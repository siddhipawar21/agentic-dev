from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any


class Evaluator(ABC):
    name: str = "evaluator"

    @abstractmethod
    def evaluate(self, context: dict[str, Any]) -> dict[str, Any]:
        raise NotImplementedError


class WorkspaceEvaluator(Evaluator):
    name = "workspace"

    def evaluate(self, context: dict[str, Any]) -> dict[str, Any]:
        from pathlib import Path

        workspace = context.get("workspace")
        files: list[str] = []
        if workspace:
            root = Path(workspace)
            if root.is_dir():
                files = [
                    str(p.relative_to(root))
                    for p in root.rglob("*")
                    if p.is_file() and ".git" not in p.parts and ".sandbox_home" not in p.parts and "__pycache__" not in p.parts
                ]
        named = context.get("generated_files") or []
        missing = [rel for rel in named if workspace and not (Path(workspace) / rel).is_file()]
        passed = len(files) > 0 and not missing
        return {
            "name": self.name,
            "passed": passed,
            "detail": f"{len(files)} files exist on disk" if passed else "Generated project files are missing on disk",
            "failures": missing or ([] if files else ["No files on disk"]),
            "score": None,
        }


class SyntaxEvaluator(Evaluator):
    name = "syntax"

    def evaluate(self, context: dict[str, Any]) -> dict[str, Any]:
        files = context.get("generated_files") or []
        workspace = context.get("workspace")
        compile_errors: list[str] = []
        checked = 0
        if workspace:
            from pathlib import Path

            root = Path(workspace)
            for rel in files:
                path = root / rel
                if path.suffix == ".py" and path.is_file():
                    checked += 1
                    src = path.read_text(encoding="utf-8", errors="replace")
                    try:
                        compile(src, rel, "exec")
                    except SyntaxError as exc:
                        compile_errors.append(f"{rel}: {exc.msg} (line {exc.lineno})")
        passed = checked > 0 and not compile_errors
        return {
            "name": self.name,
            "passed": passed,
            "detail": "Python files compiled" if passed else "Syntax errors or no Python files",
            "errors": compile_errors,
            "checked_files": checked,
            "score": None,
        }


class TestEvaluator(Evaluator):
    name = "tests"

    def evaluate(self, context: dict[str, Any]) -> dict[str, Any]:
        tests = context.get("test_results") or {}
        executed = bool(tests.get("executed"))
        passed = tests.get("status") == "PASS" and executed and int(tests.get("tests_run") or 0) > 0
        return {
            "name": self.name,
            "passed": passed,
            "detail": "Executed tests passed" if passed else "Tests failed, missing, or were not executed",
            "tests_run": tests.get("tests_run"),
            "tests_passed": tests.get("tests_passed"),
            "tests_failed": tests.get("tests_failed"),
            "score": None,
        }


class RequirementEvaluator(Evaluator):
    name = "requirements"

    def evaluate(self, context: dict[str, Any]) -> dict[str, Any]:
        from pathlib import PurePosixPath

        plan = context.get("plan") or {}
        files = context.get("generated_files") or []

        normalized_files = [
            str(f).replace("\\", "/").lstrip("./")
            for f in files
        ]

        expected = str(plan.get("expected_output") or "").lower()

        has_tests = any(
            PurePosixPath(f).name.lower().startswith("test_")
            or PurePosixPath(f).name.lower().endswith("_test.py")
            or "tests" in PurePosixPath(f).parts
            for f in normalized_files
        )

        has_readme = any(
            PurePosixPath(f).name.lower() == "readme.md"
            for f in normalized_files
        )

        has_src = any(
            PurePosixPath(f).parts[0].lower() in {"src", "app"}
            for f in normalized_files
            if PurePosixPath(f).parts
        )

        has_python = any(
            PurePosixPath(f).suffix.lower() == ".py"
            for f in normalized_files
        )

        # Accept common Python project layouts, including projects
        # whose Python files are located at the repository root.
        has_implementation = has_src or has_python or "python" in expected

        missing = []

        if not has_implementation:
            missing.append("No implementation files")

        if not has_tests:
            missing.append("No test files")

        if not has_readme:
            missing.append("No README.md")

        passed = not missing and bool(normalized_files)

        return {
            "name": self.name,
            "passed": passed,
            "detail": (
                "Plan artifacts present"
                if passed
                else "Plan artifacts incomplete"
            ),
            "failures": missing,
            "score": None,
        }


class ReviewEvaluator(Evaluator):
    name = "review"

    def evaluate(self, context: dict[str, Any]) -> dict[str, Any]:
        review = context.get("review_results") or {}
        passed = review.get("status") == "PASS"
        return {
            "name": self.name,
            "passed": passed,
            "detail": "Reviewer approved" if passed else "Reviewer reported issues",
            "issues": review.get("issues") or [],
            "score": None,
        }


class OverallEvaluator(Evaluator):
    name = "overall"

    def evaluate(self, context: dict[str, Any]) -> dict[str, Any]:
        parts = context.get("criterion_results") or []
        failed = [p for p in parts if not p.get("passed")]
        return {
            "name": self.name,
            "passed": not failed,
            "detail": "All criteria passed" if not failed else f"{len(failed)} criterion group(s) failed",
            "score": None,
        }


class EvaluationHarness:
    def __init__(self, evaluators: list[Evaluator] | None = None) -> None:
        self.evaluators = evaluators or [
            WorkspaceEvaluator(),
            SyntaxEvaluator(),
            TestEvaluator(),
            RequirementEvaluator(),
            ReviewEvaluator(),
            OverallEvaluator(),
        ]

    def run(self, context: dict[str, Any]) -> dict[str, Any]:
        criteria: list[dict[str, Any]] = []
        failures: list[str] = []
        feedback: list[str] = []
        overall: Evaluator | None = None
        for ev in self.evaluators:
            if ev.name == "overall":
                overall = ev
                continue
            result = ev.evaluate(context)
            criteria.append(result)
            if not result.get("passed"):
                failures.append(result.get("detail") or ev.name)
                if result.get("errors"):
                    feedback.extend(str(x) for x in result["errors"])
                if result.get("failures"):
                    feedback.extend(str(x) for x in result["failures"])
                if result.get("issues"):
                    feedback.extend(str(x) for x in result["issues"])
        context = {**context, "criterion_results": criteria}
        overall_result = overall.evaluate(context) if overall else {"passed": not failures, "score": None}
        status = "PASS" if overall_result.get("passed") else "FAIL"
        if not feedback and status == "FAIL":
            feedback = list(failures)
        return {
            "status": status,
            "score": overall_result.get("score"),
            "criteria": criteria,
            "failures": failures,
            "feedback": feedback,
            "demo_simulated": False,
        }


evaluation_harness = EvaluationHarness()
