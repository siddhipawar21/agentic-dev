"""Deterministic DEMO / SIMULATED workflow scenarios.

These still execute the real LangGraph graph, workspace writes, pytest, and
evaluation harness. Only LLM-authored text and scenario gates are simulated.
"""

from __future__ import annotations

from typing import Any

from app.agents.llm import DEMO_RECORDS_PY, DEMO_TESTS_PY, demo_coder_files
from app.memory.service import memory_service

SUCCESSFUL_RUN = "successful_run"
TEST_FAILURE = "test_failure"
REVIEWER_FAILURE = "reviewer_failure"
EVALUATION_FAILURE = "evaluation_failure"
MEMORY_RETRIEVAL = "memory_retrieval"

SCENARIO_IDS = (
    SUCCESSFUL_RUN,
    TEST_FAILURE,
    REVIEWER_FAILURE,
    EVALUATION_FAILURE,
    MEMORY_RETRIEVAL,
)

SCENARIO_META: dict[str, dict[str, str]] = {
    SUCCESSFUL_RUN: {
        "title": "Successful Run",
        "summary": "Planner → Coder → Tester → Reviewer → Evaluation PASS",
    },
    TEST_FAILURE: {
        "title": "Test Failure",
        "summary": "Tester FAIL → Evaluation FAIL → Coder/Tester re-execution → PASS",
    },
    REVIEWER_FAILURE: {
        "title": "Reviewer Failure",
        "summary": "Reviewer FAIL → Evaluation FAIL → Reviewer re-execution → PASS",
    },
    EVALUATION_FAILURE: {
        "title": "Evaluation Failure",
        "summary": "Evaluation FAIL → Feedback → Coder re-execution → Evaluation PASS",
    },
    MEMORY_RETRIEVAL: {
        "title": "Memory Retrieval",
        "summary": "Retrieve SQLite + ChromaDB memory, then complete a successful run",
    },
}

DEMO_TESTS_FAILING_PY = '''from src.records import Student, StudentStore
import pytest


def test_add_and_get():
    store = StudentStore()
    s = Student("s1", "Ada Lovelace", "ada@example.com")
    store.add(s)
    # DEMO / SIMULATED first-pass defect: assertion does not match stored name.
    assert store.get("s1").name == "WRONG NAME"


def test_duplicate_rejected():
    store = StudentStore()
    store.add(Student("s1", "Ada", "ada@example.com"))
    with pytest.raises(ValueError):
        store.add(Student("s1", "Ada", "ada@example.com"))


def test_invalid_email():
    with pytest.raises(ValueError):
        Student("s2", "Grace", "not-an-email")


def test_delete_missing():
    store = StudentStore()
    with pytest.raises(KeyError):
        store.delete("missing")
'''


def normalize_scenario(value: str | None) -> str:
    raw = (value or "").strip()
    if raw in SCENARIO_IDS:
        return raw
    return ""


def coder_files_for_scenario(scenario: str, iteration: int, user_request: str) -> dict[str, Any]:
    generated = demo_coder_files(user_request)
    files = list(generated["files"])
    notes = list(generated.get("notes") or [])
    notes.append(f"DEMO / SIMULATED scenario={scenario or 'none'} iteration={iteration}")

    if scenario == TEST_FAILURE and iteration == 0:
        files = [
            f if f["path"] != "tests/test_records.py" else {**f, "content": DEMO_TESTS_FAILING_PY}
            for f in files
        ]
        notes.append("DEMO / SIMULATED: first-pass tests include an intentional failing assertion.")
    elif scenario == TEST_FAILURE and iteration > 0:
        files = [
            f if f["path"] != "tests/test_records.py" else {**f, "content": DEMO_TESTS_PY}
            for f in files
        ]
        notes.append("DEMO / SIMULATED: re-execution writes corrected tests.")
    elif scenario == EVALUATION_FAILURE and iteration == 0:
        files = [f for f in files if f["path"] != "README.md"]
        notes.append("DEMO / SIMULATED: first-pass omits README.md so the requirements evaluator fails.")
    elif scenario == EVALUATION_FAILURE and iteration > 0:
        notes.append("DEMO / SIMULATED: re-execution restores README.md to satisfy evaluation.")

    if scenario == MEMORY_RETRIEVAL:
        notes.append("DEMO / SIMULATED: coder used retrieved StudentStore solution from semantic memory.")

    return {"files": files, "notes": notes, "demo_simulated": True}


def reviewer_override(scenario: str, iteration: int) -> dict[str, Any] | None:
    if scenario != REVIEWER_FAILURE:
        return None
    if iteration == 0:
        return {
            "status": "FAIL",
            "code_quality": "DEMO / SIMULATED review: missing explicit error-contract documentation.",
            "issues": [
                "DEMO / SIMULATED: public methods should document KeyError vs ValueError contracts.",
            ],
            "recommendations": ["Add error-contract notes to README and module docstrings."],
            "follows_plan": True,
            "demo_simulated": True,
        }
    return {
        "status": "PASS",
        "code_quality": "DEMO / SIMULATED review after re-execution: error contracts are acceptable.",
        "issues": [],
        "recommendations": ["Keep documenting exception contracts in future iterations."],
        "follows_plan": True,
        "demo_simulated": True,
    }


def feedback_target(scenario: str, test_status: str | None, review_status: str | None, joined: str) -> tuple[str, str]:
    if scenario == TEST_FAILURE or (test_status and test_status != "PASS"):
        return "coder", "TEST FAILURE → Coder + Tester"
    if scenario == REVIEWER_FAILURE or (review_status and review_status != "PASS"):
        return "reviewer", "REVIEW ISSUE → Reviewer"
    if scenario == EVALUATION_FAILURE:
        return "coder", "EVALUATION FAIL → Coder"
    if "requirement" in joined or "plan artifacts" in joined:
        return "planner", "REQUIREMENT ISSUE → Planner + Coder"
    if "syntax" in joined:
        return "coder", "CODE ERROR → Coder"
    return "coder", "EVALUATION FAIL → Coder"


def seed_memory_scenario(project_id: str, session_id: str, user_request: str) -> list[str]:
    ids = [
        memory_service.store_memory(
            "Previous requirement: student records must support add, get, list, and delete with validation.",
            project_id=project_id,
            session_id=session_id,
            agent="planner",
            memory_type="requirement",
        ),
        memory_service.store_memory(
            "Successful solution: implement StudentStore in src/records.py and cover it with pytest under tests/.",
            project_id=project_id,
            session_id=session_id,
            agent="coder",
            memory_type="successful_solution",
        ),
        memory_service.store_memory(
            "Previous failure: missing README.md caused the requirements evaluator to fail.",
            project_id=project_id,
            session_id=session_id,
            agent="evaluation",
            memory_type="failure",
        ),
        memory_service.store_memory(
            f"Current request context: {user_request[:400]}",
            project_id=project_id,
            session_id=session_id,
            agent="system",
            memory_type="project_knowledge",
        ),
    ]
    return ids


def annotate_plan_with_memory(plan: dict[str, Any], retrieved: dict[str, Any] | None) -> dict[str, Any]:
    notes = list(plan.get("technical_notes") or [])
    semantic = (retrieved or {}).get("semantic") or []
    episodic = (retrieved or {}).get("episodic") or []
    if semantic:
        notes.append("DEMO / SIMULATED: planner used semantic memory hits:")
        for item in semantic[:4]:
            content = item.get("content") if isinstance(item, dict) else str(item)
            notes.append(f"- {str(content)[:180]}")
    if episodic:
        notes.append(f"DEMO / SIMULATED: planner saw {len(episodic)} episodic event(s) from SQLite.")
    if not semantic and not episodic:
        notes.append("No prior memory was available for this project.")
    plan["technical_notes"] = notes
    plan["retrieved_memory_used"] = {"semantic": len(semantic), "episodic": len(episodic)}
    return plan
