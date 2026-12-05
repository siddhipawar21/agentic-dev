"""Workflow helpers that used to host simulated scenarios.

Scenario names no longer change planner, coder, reviewer, or evaluation
output. Feedback routing uses the actual test and review results.
"""

from __future__ import annotations

from typing import Any


def normalize_scenario(value: str | None) -> str:
    del value
    return ""


def feedback_target(
    scenario: str,
    test_status: str | None,
    review_status: str | None,
    joined: str,
    failure_class: str | None = None,
) -> tuple[str, str]:
    del scenario
    kind = (failure_class or "").lower()
    if kind in {"syntax_error", "collection_error", "import_error", "build_failure"}:
        return "coder", "CODE ERROR → Coder"
    if kind == "config_error":
        return "tester", "PYTEST CONFIGURATION → Tester"
    if kind == "missing_dependency":
        return "coder", "MISSING DEPENDENCY → Coder"
    if kind == "timeout":
        return "coder", "TEST TIMEOUT → Coder"
    if kind == "infrastructure":
        return "tester", "TEST RUNNER INFRASTRUCTURE → Tester"
    if test_status and test_status != "PASS":
        return "coder", "TEST FAILURE → Coder + Tester"
    if review_status and review_status != "PASS":
        return "reviewer", "REVIEW ISSUE → Reviewer"
    if "requirement" in joined or "plan artifacts" in joined:
        return "planner", "REQUIREMENT ISSUE → Planner + Coder"
    if "syntax" in joined:
        return "coder", "CODE ERROR → Coder"
    return "coder", "EVALUATION FAIL → Coder"


def annotate_plan_with_memory(plan: dict[str, Any], retrieved: dict[str, Any] | None) -> dict[str, Any]:
    notes = list(plan.get("technical_notes") or [])
    semantic = (retrieved or {}).get("semantic") or []
    episodic = (retrieved or {}).get("episodic") or []
    if semantic:
        notes.append("Planner used semantic memory hits:")
        for item in semantic[:4]:
            content = item.get("content") if isinstance(item, dict) else str(item)
            notes.append(f"- {str(content)[:180]}")
    if episodic:
        notes.append(f"Planner saw {len(episodic)} episodic event(s) from SQLite.")
    if not semantic and not episodic:
        notes.append("No prior memory was available for this project.")
    plan["technical_notes"] = notes
    plan["retrieved_memory_used"] = {"semantic": len(semantic), "episodic": len(episodic)}
    return plan
