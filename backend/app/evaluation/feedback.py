from __future__ import annotations

from typing import Any, Literal

from app.graph.scenarios import feedback_target, normalize_scenario
from app.utils.security import redact_sensitive

ReexecTarget = Literal["planner", "coder", "tester", "reviewer"]

_UNRECOVERABLE = {"missing_dependency", "infrastructure"}
_APPLICATION = {
    "syntax_error",
    "collection_error",
    "import_error",
    "build_failure",
    "assertion_failure",
    "runtime_exception",
    "no_tests",
    "test_failure",
    "config_error",
}


def build_failure_context(
    evaluation: dict[str, Any] | None,
    test_results: dict[str, Any] | None,
    review_results: dict[str, Any] | None = None,
    precheck: dict[str, Any] | None = None,
) -> dict[str, Any]:
    tests = test_results or {}
    result = evaluation or {}
    check = precheck or tests.get("precheck") or {}
    if not check and isinstance(result.get("criteria"), list):
        check = next(
            (item for item in result["criteria"] if isinstance(item, dict) and item.get("name") == "precheck"),
            {},
        )
    failure_class = str(tests.get("failure_class") or check.get("failure_class") or "")
    category = str(check.get("category") or _category_for(failure_class))
    log = redact_sensitive(str(tests.get("log") or "")[-6000:])
    errors = [redact_sensitive(str(item)) for item in (tests.get("errors") or [])]
    errors.extend(redact_sensitive(str(item)) for item in (check.get("errors") or []) if str(item) not in errors)
    affected: list[str] = []
    for path in list(check.get("affected_files") or []) + list(tests.get("affected_files") or []):
        if path and str(path) not in affected:
            affected.append(str(path))
    for item in (check.get("import_issues") or []):
        for key in ("path", "module_path"):
            path = str(item.get(key) or "")
            if path and path not in affected:
                affected.append(path)
    for msg in errors + list(result.get("feedback") or []) + list(result.get("failures") or []):
        msg_str = str(msg or "").strip()
        if ":" in msg_str:
            prefix = msg_str.split(":", 1)[0].strip().replace("\\", "/")
            if (
                prefix
                and " " not in prefix
                and prefix.endswith((".py", ".ts", ".tsx", ".js", ".jsx", ".json", ".html", ".css", ".md"))
                and prefix not in affected
            ):
                affected.append(prefix)
    command = str(tests.get("command") or check.get("command") or "python -m pytest tests -q")
    return {
        "error": evaluation_failure_text(result) or redact_sensitive(str(tests.get("cause") or "")),
        "traceback": log,
        "failing_command": command,
        "exit_code": tests.get("returncode"),
        "test_output": log[-2000:],
        "errors": errors,
        "affected_files": affected,
        "failure_class": failure_class,
        "category": category,
        "repairable": failure_class in _APPLICATION and category not in _UNRECOVERABLE,
        "precheck": {key: check.get(key) for key in ("status", "failure_class", "errors", "import_issues", "affected_files") if check},
        "review_status": (review_results or {}).get("status"),
        "tests_run": tests.get("tests_run"),
        "tests_failed": tests.get("tests_failed"),
        "interpreter": tests.get("interpreter") or "",
    }


def _category_for(failure_class: str) -> str:
    if failure_class in {"missing_dependency"}:
        return "missing_dependency"
    if failure_class in {"infrastructure", "timeout"}:
        return "infrastructure"
    if failure_class == "config_error":
        return "configuration"
    return "application_code"


def evaluation_should_repair(
    evaluation: dict[str, Any] | None,
    test_results: dict[str, Any] | None,
    *,
    iteration_count: int,
    max_iterations: int,
    identical_failure_count: int,
    cancelled: bool = False,
    status: str = "",
) -> str:
    """Return pass, feedback, or end for the evaluation node."""
    if cancelled or status in {"failed", "cancelled", "timed_out", "interrupted"}:
        return "end"
    result = evaluation or {}
    if result.get("status") == "PASS":
        return "pass"
    tests = test_results or {}
    kind = str(tests.get("failure_class") or "")
    if kind in _UNRECOVERABLE:
        return "end"
    if not evaluation_can_repair(result):
        return "end"
    if int(iteration_count or 0) >= int(max_iterations or 3):
        return "end"
    if int(identical_failure_count or 0) >= 2:
        return "end"
    return "feedback"


def build_feedback(
    evaluation: dict[str, Any],
    test_results: dict[str, Any] | None,
    review_results: dict[str, Any] | None,
    demo_scenario: str | None = None,
) -> dict[str, Any]:
    failures = evaluation.get("failures") or []
    joined = " ".join(str(f).lower() for f in failures)
    test_status = (test_results or {}).get("status")
    review_status = (review_results or {}).get("status")
    failure_class = (test_results or {}).get("failure_class")
    scenario = normalize_scenario(demo_scenario or evaluation.get("demo_scenario"))
    target, reason = feedback_target(
        scenario,
        test_status,
        review_status,
        joined,
        failure_class=str(failure_class) if failure_class else None,
    )
    context = build_failure_context(evaluation, test_results, review_results)

    details = list(evaluation.get("feedback") or [])
    for err in context.get("errors") or []:
        details.append(str(err))
    if context.get("traceback"):
        details.append(str(context["traceback"])[-2000:])

    return {
        "summary": "; ".join(str(f) for f in failures) or "Evaluation failed",
        "details": details,
        "test_status": test_status,
        "tests_executed": (test_results or {}).get("executed"),
        "failure_class": failure_class,
        "reached_execution": (test_results or {}).get("reached_execution"),
        "reexecution_target": target,
        "reason": reason,
        "demo_simulated": True if scenario else False,
        "demo_scenario": scenario,
        "failure_context": context,
        "affected_files": context.get("affected_files") or [],
        "repairable": context.get("repairable"),
        "category": context.get("category"),
    }


_NOISE = {"reviewer did not run", "evaluation failed", "reviewer skipped because tests failed"}


def evaluation_failure_text(evaluation: dict[str, Any] | None) -> str:
    result = evaluation or {}
    failures = [str(item).strip() for item in (result.get("failures") or []) if str(item).strip()]
    details = [str(item).strip() for item in (result.get("feedback") or []) if str(item).strip()]
    head = "; ".join(failures) or "Evaluation failed"
    extra = next((item for item in details if item not in failures), "")
    text = f"{head}. {extra}" if extra else head
    return text[:2000]


def evaluation_can_repair(evaluation: dict[str, Any] | None) -> bool:
    """A repair needs a concrete failure. A skipped reviewer is not one."""
    result = evaluation or {}
    failures = [str(item).strip() for item in (result.get("failures") or []) if str(item).strip()]
    details = [str(item).strip() for item in (result.get("feedback") or []) if str(item).strip()]
    if not failures and not details:
        return True
    useful = [item for item in failures + details if item.lower() not in _NOISE]
    return bool(useful)


def should_stop(iteration: int, max_iterations: int, evaluation_status: str, cancelled: bool) -> bool:
    if cancelled:
        return True
    if evaluation_status == "PASS":
        return True
    if iteration >= max_iterations:
        return True
    return False
