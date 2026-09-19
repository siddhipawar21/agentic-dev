from __future__ import annotations

from typing import Any, Literal

ReexecTarget = Literal["planner", "coder", "tester", "reviewer"]


def build_feedback(
    evaluation: dict[str, Any],
    test_results: dict[str, Any] | None,
    review_results: dict[str, Any] | None,
) -> dict[str, Any]:
    failures = evaluation.get("failures") or []
    joined = " ".join(str(f).lower() for f in failures)
    test_status = (test_results or {}).get("status")
    review_status = (review_results or {}).get("status")

    target: ReexecTarget = "coder"
    if "requirement" in joined or "plan artifacts" in joined:
        target = "planner"
    elif test_status != "PASS":
        target = "coder"
    elif "syntax" in joined:
        target = "coder"
    elif review_status != "PASS":
        target = "coder"
    else:
        target = "coder"

    return {
        "summary": "; ".join(failures) or "Evaluation failed",
        "details": evaluation.get("feedback") or [],
        "reexecution_target": target,
        "reason": _reason(target, test_status, review_status, joined),
    }


def _reason(target: str, test_status: Any, review_status: Any, joined: str) -> str:
    if target == "planner":
        return "REQUIREMENT ISSUE → Planner + Coder"
    if test_status != "PASS":
        return "TEST FAILURE → Coder + Tester"
    if "syntax" in joined:
        return "CODE ERROR → Coder"
    if review_status != "PASS":
        return "REVIEW ISSUE → Coder + Reviewer"
    return "EVALUATION FAIL → Coder"


def should_stop(iteration: int, max_iterations: int, evaluation_status: str, cancelled: bool) -> bool:
    if cancelled:
        return True
    if evaluation_status == "PASS":
        return True
    if iteration >= max_iterations:
        return True
    return False
