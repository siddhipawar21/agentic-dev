from __future__ import annotations

from typing import Any, Literal

from app.graph.scenarios import feedback_target, normalize_scenario

ReexecTarget = Literal["planner", "coder", "tester", "reviewer"]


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
    scenario = normalize_scenario(demo_scenario or evaluation.get("demo_scenario"))
    target, reason = feedback_target(scenario, test_status, review_status, joined)

    details = list(evaluation.get("feedback") or [])
    log = (test_results or {}).get("log")
    if log:
        details.append(str(log)[-2000:])

    return {
        "summary": "; ".join(str(f) for f in failures) or "Evaluation failed",
        "details": details,
        "test_status": test_status,
        "tests_executed": (test_results or {}).get("executed"),
        "reexecution_target": target,
        "reason": reason,
        "demo_simulated": True if scenario else False,
        "demo_scenario": scenario,
    }


def should_stop(iteration: int, max_iterations: int, evaluation_status: str, cancelled: bool) -> bool:
    if cancelled:
        return True
    if evaluation_status == "PASS":
        return True
    if iteration >= max_iterations:
        return True
    return False
