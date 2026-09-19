from __future__ import annotations

from typing import Any, Literal

from langgraph.graph import END, START, StateGraph

from app.graph.nodes import (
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
    final = {
        "status": "completed",
        "evaluation": state.get("evaluation_result"),
        "plan": state.get("plan"),
        "generated_files": state.get("generated_files"),
        "test_results": state.get("test_results"),
        "review_results": state.get("review_results"),
        "iterations": state.get("iteration_count"),
        "demo_mode": state.get("demo_mode"),
        "demo_scenario": state.get("demo_scenario"),
    }
    return {**state, "status": "completed", "final_output": final}


def _finalize_fail(state: WorkflowState) -> WorkflowState:
    final = {
        "status": "failed" if state.get("status") == "failed" else "completed_with_failures",
        "evaluation": state.get("evaluation_result"),
        "last_error": state.get("last_error"),
        "feedback": state.get("feedback"),
        "iterations": state.get("iteration_count"),
        "demo_mode": state.get("demo_mode"),
        "demo_scenario": state.get("demo_scenario"),
        "generated_files": state.get("generated_files"),
    }
    status = "cancelled" if state.get("cancelled") else ("failed" if state.get("status") == "failed" else "completed")
    return {**state, "status": status, "final_output": final}


def build_graph():
    g = StateGraph(WorkflowState)
    g.add_node("retrieve_memory", retrieve_memory_node)
    g.add_node("planner", planner_node)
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
    g.add_edge("planner", "coder")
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
