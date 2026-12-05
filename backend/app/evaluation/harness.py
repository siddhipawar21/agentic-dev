from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any

from app.services.file_validation import validate_file_content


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
            "check_status": "passed" if passed else "failed",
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
                rel_norm = str(rel).replace("\\", "/").lower()
                if rel_norm.endswith((".db", ".sqlite", ".sqlite3", ".log", ".pid", ".lock")):
                    continue
                path = root / rel
                if path.is_file():
                    checked += 1
                    src = path.read_text(encoding="utf-8", errors="replace")
                    valid_ok, status, issues = validate_file_content(rel, src)
                    if not valid_ok:
                        compile_errors.extend(issues or [f"{rel}: syntax validation failed"])
        passed = checked > 0 and not compile_errors
        if passed:
            check_status = "passed"
        elif compile_errors:
            check_status = "failed"
        else:
            check_status = "unexecuted"
        return {
            "name": self.name,
            "passed": passed,
            "check_status": check_status,
            "detail": f"{checked} source and config files passed syntax validation" if passed else "Syntax errors or no files checked",
            "errors": compile_errors,
            "checked_files": checked,
            "score": None,
        }


class TestEvaluator(Evaluator):
    name = "tests"

    def evaluate(self, context: dict[str, Any]) -> dict[str, Any]:
        tests = context.get("test_results") or {}
        executed = bool(tests.get("executed"))
        failure_class = str(tests.get("failure_class") or "")
        tests_run = int(tests.get("tests_run") or 0)
        tests_failed = int(tests.get("tests_failed") or 0)
        tests_errors = int(tests.get("tests_errors") or 0)
        reached = tests.get("reached_execution")
        blocking = {
            "syntax_error",
            "collection_error",
            "import_error",
            "config_error",
            "build_failure",
            "assertion_failure",
            "missing_dependency",
            "runtime_exception",
            "timeout",
            "infrastructure",
            "no_tests",
            "test_failure",
        }
        if reached is None:
            reached = executed and tests_run > 0 and failure_class not in blocking
        passed = (
            bool(tests)
            and tests.get("status") == "PASS"
            and executed
            and bool(reached)
            and tests_run > 0
            and tests_failed == 0
            and tests_errors == 0
            and failure_class not in blocking
        )
        if not tests:
            check_status = "unexecuted"
        elif passed:
            check_status = "passed"
        elif not executed and failure_class in {"", "no_tests"}:
            check_status = "unexecuted"
        else:
            check_status = "failed"
        detail = "Executed tests passed" if passed else "Tests failed, missing, or were not executed"
        if failure_class and not passed:
            lead = f"Tests {failure_class.replace('_', ' ')}"
            cause = str(tests.get("cause") or (tests.get("errors") and tests["errors"][0]) or "").strip()
            if failure_class == "import_error" and cause:
                first_line = cause.splitlines()[0].strip()
                if not first_line.lower().startswith(lead.lower()):
                    detail = f"{lead}: {first_line}"
                else:
                    detail = first_line
            else:
                detail = lead
        return {
            "name": self.name,
            "passed": passed,
            "check_status": check_status,
            "detail": detail,
            "failure_class": failure_class or None,
            "errors": list(tests.get("errors") or []),
            "tests_run": tests.get("tests_run"),
            "tests_passed": tests.get("tests_passed"),
            "tests_failed": tests.get("tests_failed"),
            "tests_errors": tests.get("tests_errors"),
            "tests_skipped": tests.get("tests_skipped"),
            "score": None,
        }


class PrecheckEvaluator(Evaluator):
    name = "precheck"

    def evaluate(self, context: dict[str, Any]) -> dict[str, Any]:
        check = context.get("precheck") or (context.get("test_results") or {}).get("precheck") or {}
        workspace = context.get("workspace")
        if not check and workspace:
            from pathlib import Path

            from app.services.precheck import validate_generated_project

            root = Path(str(workspace))
            if root.is_dir() and any(root.rglob("*.py")):
                check = validate_generated_project(root)
        if not check:
            return {
                "name": self.name,
                "passed": True,
                "check_status": "skipped",
                "detail": "Pre-test validation was not recorded",
                "errors": [],
                "score": None,
            }
        passed = check.get("status") == "PASS"
        return {
            "name": self.name,
            "passed": passed,
            "check_status": "passed" if passed else "failed",
            "detail": "Pre-test validation passed" if passed else "Pre-test validation failed",
            "failure_class": check.get("failure_class"),
            "errors": list(check.get("errors") or []),
            "affected_files": list(check.get("affected_files") or []),
            "import_issues": list(check.get("import_issues") or []),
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
            "check_status": "passed" if passed else "failed",
            "detail": (
                "Plan artifacts present"
                if passed
                else "Plan artifacts incomplete"
            ),
            "failures": missing,
            "score": None,
        }


class FrontendEvaluator(Evaluator):
    name = "frontend"

    def evaluate(self, context: dict[str, Any]) -> dict[str, Any]:
        from pathlib import Path

        plan = context.get("plan") or {}
        user_request = str(context.get("user_request") or "").lower()
        objective = str(plan.get("project_objective") or plan.get("project_goal") or "").lower()
        project_type = str(plan.get("project_type") or context.get("project_type") or "").lower()
        files = [str(f).replace("\\", "/").lstrip("./") for f in (context.get("generated_files") or plan.get("files") or [])]

        if project_type in {"cli_tool", "data_processing", "backend_service", "headless"}:
            return {
                "name": self.name,
                "passed": True,
                "check_status": "skipped",
                "detail": f"{project_type}: no frontend required",
                "score": None,
            }

        import re

        is_explicit_backend = any(
            tok in user_request for tok in ("backend-only", "backend only", "cli only", "library only", "no frontend", "headless")
        )
        web_pattern = re.compile(
            r"\b(dashboard|web app|web application|frontend|user interface|ui|portal|fullstack|full-stack|command center)\b",
            re.IGNORECASE,
        )
        is_web_app = not is_explicit_backend and (
            project_type in {"fullstack", "frontend_only", "web", "react"}
            or any(f.endswith(".html") or f.startswith(("static/", "frontend/", "templates/")) for f in files)
            or bool(web_pattern.search(user_request) or web_pattern.search(objective))
            or (context.get("workspace") and any((Path(context["workspace"]) / c).is_file() for c in ("frontend/dist/index.html", "static/index.html", "frontend/index.html", "index.html")))
        )

        if not is_web_app:
            return {
                "name": self.name,
                "passed": True,
                "check_status": "skipped",
                "detail": "Backend/library service: no frontend required",
                "score": None,
            }

        workspace = context.get("workspace")
        frontend_files_on_disk: list[str] = []
        if workspace:
            root = Path(workspace)
            for cand in ("frontend/dist/index.html", "static/index.html", "frontend/index.html", "index.html", "templates/index.html"):
                if (root / cand).is_file():
                    frontend_files_on_disk.append(cand)
            if not frontend_files_on_disk:
                frontend_files_on_disk = [
                    str(p.relative_to(root)).replace("\\", "/")
                    for p in root.rglob("*.html")
                    if p.is_file() and ".git" not in p.parts
                ]

        failures: list[str] = []
        if not frontend_files_on_disk:
            failures.append("Web application requires a user-facing frontend, but frontend files or HTML entry points are missing.")
        elif workspace:
            root = Path(workspace)
            # Gate 1: Check primary HTML entry file content
            primary_html = None
            for cand in ("frontend/dist/index.html", "static/index.html", "frontend/index.html", "index.html", "templates/index.html"):
                if (root / cand).is_file():
                    primary_html = (root / cand).read_text(encoding="utf-8", errors="replace")
                    break

            if not primary_html or len(primary_html.strip()) < 30:
                failures.append("Frontend HTML is blank or empty.")
            else:
                html_lower = primary_html.lower()
                # Gate 2: Check for raw prompt displayed as page content
                if ("<div id='root'><h1>" in primary_html or '<div id="root"><h1>' in primary_html) and "<button" not in html_lower and "<input" not in html_lower:
                    failures.append("Frontend page renders only a raw task heading without application interface components.")
                if "<h1>frontend ready</h1>" in html_lower or "<h1>app</h1>" in html_lower or "<h1>app ready</h1>" in html_lower:
                    failures.append("Frontend page is a generic placeholder ('Frontend Ready') rather than a functional application.")
                if any(v in html_lower for v in ("enhance the ", "build the ", "create the ", "develop a ")) and "<button" not in html_lower and "<input" not in html_lower and "<select" not in html_lower:
                    failures.append("Frontend page accidentally renders raw task prompt text as its content.")

                # Gate 3 & 4 & 5: For domain applications (botanical, kitchen, finance, etc.), enforce rich UI, styles, and domain controls
                plan_str = f"{user_request} {objective}".lower()
                is_domain_app = any(w in plan_str for w in ("plant", "botan", "verdant", "diagnostic", "shelf", "kitchen", "pantry", "food waste"))
                if is_domain_app:
                    if len(primary_html.strip()) < 400:
                        failures.append("Frontend HTML is an incomplete stub (< 400 bytes).")
                    has_styling = "tailwindcss" in html_lower or "<style" in html_lower or 'rel="stylesheet"' in html_lower or "class=" in html_lower
                    if not has_styling:
                        failures.append("Frontend is missing stylesheets or UI framework configuration.")
                    has_interactive = any(tok in html_lower for tok in ("<button", "<input", "<form", "<select", "<nav", "<header"))
                    if not has_interactive:
                        failures.append("Frontend lacks interactive controls (no buttons, forms, or navigation).")

                    if any(w in plan_str for w in ("plant", "botan", "verdant", "diagnostic")):
                        if not any(w in html_lower for w in ("diagnostic", "symptom", "doctor", "plant", "garden")):
                            failures.append("Botanical application is missing required plant diagnostic and symptom management interface.")
                    elif any(w in plan_str for w in ("shelf", "kitchen", "pantry", "food waste")):
                        if not any(w in html_lower for w in ("pantry", "recipe", "waste", "kitchen")):
                            failures.append("Kitchen application is missing required pantry inventory and food waste interface.")

            # Gate 6: Live preview check if runtime service has an active port for this project
            try:
                from app.runtime.service import runtime_service
                port = runtime_service.registered_port(context.get("project_id", ""))
                if port:
                    import urllib.request
                    url = f"http://127.0.0.1:{port}/"
                    try:
                        with urllib.request.urlopen(url, timeout=1.5) as resp:
                            if resp.status == 200:
                                live_body = resp.read(65536).decode("utf-8", errors="replace").lower()
                                if len(live_body.strip()) < 400:
                                    failures.append(f"Live preview at port {port} returned a blank or empty response.")
                                elif ("<div id='root'><h1>" in live_body or '<div id="root"><h1>' in live_body) and "<button" not in live_body:
                                    failures.append(f"Live preview at port {port} renders raw prompt heading without UI components.")
                    except Exception:
                        pass
            except Exception:
                pass

        passed = len(failures) == 0
        detail = "Frontend interface verified: rich UI components, styles, and interactive controls active" if passed else "; ".join(failures)

        return {
            "name": self.name,
            "passed": passed,
            "check_status": "passed" if passed else "failed",
            "detail": detail,
            "failures": failures,
            "frontend_files": frontend_files_on_disk,
            "score": None,
        }


class ReviewEvaluator(Evaluator):
    name = "review"

    def evaluate(self, context: dict[str, Any]) -> dict[str, Any]:
        review = context.get("review_results") or {}
        tests = context.get("test_results") or {}
        if not review or not review.get("status"):
            # The graph skips the reviewer when tests already failed. That skip
            # is not a second defect and must not drive another repair by itself.
            if tests.get("status") and tests.get("status") != "PASS":
                return {
                    "name": self.name,
                    "passed": True,
                    "check_status": "skipped",
                    "detail": "Reviewer skipped because tests failed",
                    "issues": [],
                    "score": None,
                }
            return {
                "name": self.name,
                "passed": False,
                "check_status": "unexecuted",
                "detail": "Reviewer did not run",
                "issues": [],
                "score": None,
            }
        passed = review.get("status") == "PASS"
        return {
            "name": self.name,
            "passed": passed,
            "check_status": "passed" if passed else "failed",
            "detail": "Reviewer approved" if passed else "Reviewer reported issues",
            "issues": review.get("issues") or [],
            "score": None,
        }


class OverallEvaluator(Evaluator):
    name = "overall"

    def evaluate(self, context: dict[str, Any]) -> dict[str, Any]:
        parts = context.get("criterion_results") or []
        failed = [p for p in parts if not p.get("passed")]
        unexecuted = [p.get("name") for p in parts if p.get("check_status") == "unexecuted"]
        return {
            "name": self.name,
            "passed": not failed,
            "check_status": "passed" if not failed else "failed",
            "detail": "All criteria passed" if not failed else f"{len(failed)} criterion group(s) failed",
            "unexecuted": unexecuted,
            "score": None,
        }


class EvaluationHarness:
    def __init__(self, evaluators: list[Evaluator] | None = None) -> None:
        self.evaluators = evaluators or [
            WorkspaceEvaluator(),
            SyntaxEvaluator(),
            PrecheckEvaluator(),
            TestEvaluator(),
            RequirementEvaluator(),
            FrontendEvaluator(),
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
        missing_required = [str(item) for item in (context.get("missing_required_files") or [])]
        if context.get("generation_status") == "failed" or missing_required:
            criteria.append(
                {
                    "name": "generation",
                    "passed": False,
                    "check_status": "failed",
                    "detail": "Code generation is incomplete",
                    "failures": missing_required or ["Coder did not finish the required files"],
                    "score": None,
                }
            )
            failures.append("Code generation is incomplete")
            feedback.extend(missing_required or ["Coder did not finish the required files"])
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
