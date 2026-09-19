from __future__ import annotations

from typing import Literal

from langgraph.graph import END, START, StateGraph

from app.graph import phases
from app.graph.nodes import (
    await_approval_node,
    coder_node,
    evaluation_node,
    feedback_node,
    planner_node,
    retrieve_memory_node,
    reviewer_node,
    tester_node,
)
from app.graph.state import WorkflowState


def _after_memory(state: WorkflowState) -> str:
    if state.get("cancelled") or state.get("status") == "failed":
        return "end"
    target = state.get("skip_to") or state.get("reexecution_target") or "planner"
    if target in {"planner", "coder", "tester", "reviewer"}:
        return target
    return "planner"


def _after_planner(state: WorkflowState) -> str:
    if state.get("cancelled") or state.get("status") == "failed":
        return "end"
    if state.get("plan_approved"):
        return "coder"
    return "await_approval"


def _after_tester(state: WorkflowState) -> str:
    if state.get("cancelled") or state.get("status") == "failed":
        return "end"
    tests = state.get("test_results") or {}
    if tests.get("status") != "PASS":
        return "evaluation"
    return "reviewer"


def _after_eval(state: WorkflowState) -> Literal["pass", "feedback", "end"]:
    if state.get("cancelled") or state.get("status") == "failed":
        return "end"
    evaluation = state.get("evaluation_result") or {}
    if evaluation.get("status") == "PASS":
        return "pass"
    if int(state.get("iteration_count") or 0) >= int(state.get("max_iterations") or 3):
        return "end"
    return "feedback"


def _finalize_pass(state: WorkflowState) -> WorkflowState:
    from app.services.workspace import workspace_service

    on_disk = workspace_service.existing_files(state["project_id"]) if state.get("project_id") else []
    tests = state.get("test_results") or {}
    coder = state.get("coder_result") or {}
    final = {
        "status": "evaluation_passed",
        "phase": phases.EVALUATION_PASSED,
        "evaluation": state.get("evaluation_result"),
        "plan": state.get("plan"),
        "generated_files": on_disk,
        "files_created": bool(on_disk),
        "coder": {
            "files_created": coder.get("files_created"),
            "files_modified": coder.get("files_modified"),
            "project_path": coder.get("project_path"),
            "entrypoint": coder.get("entrypoint"),
            "run_command": coder.get("run_command"),
            "test_command": coder.get("test_command"),
            "project_type": coder.get("project_type"),
        },
        "test_results": {
            "status": tests.get("status"),
            "executed": tests.get("executed"),
            "tests_run": tests.get("tests_run"),
            "tests_passed": tests.get("tests_passed"),
            "tests_failed": tests.get("tests_failed"),
        },
        "review_results": state.get("review_results"),
        "iterations": state.get("iteration_count"),
        "demo_mode": state.get("demo_mode"),
        "demo_scenario": state.get("demo_scenario"),
        "artifact_available": bool(on_disk),
        "download_path": f"/api/workflow/{state.get('run_id')}/artifact" if on_disk else None,
        "preview_path": f"/api/runtime/{state.get('project_id')}/proxy/docs" if on_disk else None,
        "plan_approved": True,
        "success": False,
    }
    return {
        **state,
        "status": "evaluation_passed",
        "phase": phases.EVALUATION_PASSED,
        "final_output": final,
    }


def _finalize_fail(state: WorkflowState) -> WorkflowState:
    if state.get("status") == "awaiting_plan_approval":
        return state
    final = {
        "status": "failed" if state.get("status") == "failed" else "completed_with_failures",
        "evaluation": state.get("evaluation_result"),
        "last_error": state.get("last_error"),
        "feedback": state.get("feedback"),
        "iterations": state.get("iteration_count"),
        "demo_mode": state.get("demo_mode"),
        "demo_scenario": state.get("demo_scenario"),
        "generated_files": state.get("generated_files"),
        "success": False,
    }
    if state.get("cancelled"):
        status = "cancelled"
        phase = phases.CANCELLED
    elif state.get("status") == "failed":
        status = "failed"
        phase = phases.FAILED
    else:
        status = "failed"
        phase = phases.FAILED
    return {**state, "status": status, "phase": phase, "final_output": final}


def build_graph():
    g = StateGraph(WorkflowState)
    g.add_node("retrieve_memory", retrieve_memory_node)
    g.add_node("planner", planner_node)
    g.add_node("await_approval", await_approval_node)
    g.add_node("coder", coder_node)
    g.add_node("tester", tester_node)
    g.add_node("reviewer", reviewer_node)
    g.add_node("evaluation", evaluation_node)
    g.add_node("generate_feedback", feedback_node)
    g.add_node("finalize_pass", _finalize_pass)
    g.add_node("finalize_fail", _finalize_fail)

    g.add_edge(START, "retrieve_memory")
    g.add_conditional_edges(
        "retrieve_memory",
        _after_memory,
        {
            "planner": "planner",
            "coder": "coder",
            "tester": "tester",
            "reviewer": "reviewer",
            "end": "finalize_fail",
        },
    )
    g.add_conditional_edges(
        "planner",
        _after_planner,
        {
            "coder": "coder",
            "await_approval": "await_approval",
            "end": "finalize_fail",
        },
    )
    g.add_edge("await_approval", END)
    g.add_edge("coder", "tester")
    g.add_conditional_edges(
        "tester",
        _after_tester,
        {
            "reviewer": "reviewer",
            "evaluation": "evaluation",
            "end": "finalize_fail",
        },
    )
    g.add_edge("reviewer", "evaluation")
    g.add_conditional_edges(
        "evaluation",
        _after_eval,
        {
            "pass": "finalize_pass",
            "feedback": "generate_feedback",
            "end": "finalize_fail",
        },
    )
    g.add_edge("generate_feedback", "retrieve_memory")
    g.add_edge("finalize_pass", END)
    g.add_edge("finalize_fail", END)
    return g.compile()


orchestrator = build_graph()
