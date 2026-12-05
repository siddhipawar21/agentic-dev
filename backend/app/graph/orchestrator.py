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


def _halted(state: WorkflowState) -> bool:
    return bool(state.get("cancelled") or state.get("status") in {"failed", "cancelled", "timed_out", "interrupted"})


def _after_memory(state: WorkflowState) -> str:
    if _halted(state):
        return "end"
    target = state.get("skip_to") or state.get("reexecution_target") or "planner"
    if target in {"planner", "coder", "tester", "reviewer"}:
        return target
    return "planner"


def _after_planner(state: WorkflowState) -> str:
    if _halted(state):
        return "end"
    if state.get("plan_approved"):
        return "coder"
    return "await_approval"


def _after_coder(state: WorkflowState) -> str:
    if _halted(state):
        return "end"
    coder = state.get("coder_result") or {}
    if coder.get("generation_status") != "ok" or coder.get("missing_required_files"):
        return "end"
    return "tester"


def _after_tester(state: WorkflowState) -> str:
    if _halted(state):
        return "end"
    tests = state.get("test_results") or {}
    if tests.get("status") != "PASS":
        return "evaluation"
    return "reviewer"


def _after_eval(state: WorkflowState) -> Literal["pass", "feedback", "end"]:
    from app.evaluation.feedback import evaluation_should_repair

    return evaluation_should_repair(
        state.get("evaluation_result"),
        state.get("test_results"),
        iteration_count=int(state.get("iteration_count") or 0),
        max_iterations=int(state.get("max_iterations") or 3),
        identical_failure_count=int(state.get("identical_failure_count") or 0),
        cancelled=bool(state.get("cancelled")),
        status=str(state.get("status") or ""),
    )


def _preview_path(project_id: str | None) -> str | None:
    if not project_id:
        return None
    from app.runtime.detect import detect_app_type
    from app.services.workspace import workspace_service

    root = workspace_service.project_dir(project_id)
    detected = detect_app_type(root) if root.exists() else {}
    open_path = str(detected.get("preview_path") or "/docs")
    if not open_path.startswith("/"):
        open_path = f"/{open_path}"
    return f"/api/runtime/{project_id}/proxy{open_path}"


def _finalize_pass(state: WorkflowState) -> WorkflowState:
    from app.services.workspace import workspace_service
    from app.services.database_manager import database_manager

    project_id = state.get("project_id")
    on_disk = workspace_service.existing_files(project_id) if project_id else []
    tests = state.get("test_results") or {}
    coder = state.get("coder_result") or {}
    eval_passed = (state.get("evaluation_result") or {}).get("status") == "PASS"
    tests_passed = (
        tests.get("status") == "PASS"
        and bool(tests.get("executed"))
        and tests.get("reached_execution") is not False
        and int(tests.get("tests_run") or 0) > 0
        and int(tests.get("tests_failed") or 0) == 0
        and str(tests.get("failure_class") or "passed") == "passed"
    )

    # Preview and database assessment
    preview_path = _preview_path(project_id) if on_disk else None
    preview_status: dict[str, Any] = {}
    if project_id and on_disk:
        try:
            from app.runtime.service import assess_preview_project
            root = workspace_service.project_dir(project_id)
            eligible, category, reason = assess_preview_project(root)
            preview_status = {
                "eligible": eligible,
                "category": category,
                "reason": reason,
                "preview_path": preview_path,
            }
            identity = database_manager.derive_database_config(
                project_id, plan=state.get("plan"), user_request=state.get("user_request", "")
            )
            database_manager.verify_no_cross_contamination(root, identity.get("db_name", ""))
        except Exception:
            pass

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
            "reached_execution": tests.get("reached_execution"),
            "failure_class": tests.get("failure_class"),
            "tests_run": tests.get("tests_run"),
            "tests_passed": tests.get("tests_passed"),
            "tests_failed": tests.get("tests_failed"),
        },
        "review_results": state.get("review_results"),
        "repair_history": state.get("repair_history") or [],
        "iterations": state.get("iteration_count"),
        "demo_mode": state.get("demo_mode"),
        "demo_scenario": state.get("demo_scenario"),
        "artifact_available": bool(on_disk),
        "download_path": f"/api/workflow/{state.get('run_id')}/artifact" if on_disk else None,
        "preview_path": preview_path,
        "preview_status": preview_status,
        "plan_approved": True,
        "success": bool(on_disk and eval_passed and tests_passed),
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
        "repair_history": state.get("repair_history") or [],
        "test_results": state.get("test_results"),
        "demo_mode": state.get("demo_mode"),
        "demo_scenario": state.get("demo_scenario"),
        "generated_files": state.get("generated_files"),
        "success": False,
    }
    if state.get("cancelled") or state.get("status") == "cancelled":
        status = "cancelled"
        phase = phases.CANCELLED
    elif state.get("status") == "timed_out" or state.get("phase") == phases.TIMED_OUT:
        status = "timed_out"
        phase = phases.TIMED_OUT
    elif state.get("status") == "interrupted" or state.get("phase") == phases.INTERRUPTED:
        status = "interrupted"
        phase = phases.INTERRUPTED
    elif state.get("status") == "failed":
        status = "failed"
        phase = phases.FAILED
    else:
        status = "failed"
        phase = phases.FAILED
    repeated = int(state.get("identical_failure_count") or 0) > 1
    exhausted = int(state.get("iteration_count") or 0) >= int(state.get("max_iterations") or 3)
    if repeated and exhausted:
        final["stop_reason"] = "Stopped after the same failure repeated until the iteration limit."
        final["repeated_failure"] = True
    elif exhausted and (state.get("evaluation_result") or {}).get("status") == "FAIL":
        final["stop_reason"] = "Stopped because the configured repair attempts were exhausted."
        final["repeated_failure"] = repeated
    elif not state.get("last_error") and (state.get("evaluation_result") or {}).get("status") == "FAIL":
        from app.evaluation.feedback import evaluation_failure_text

        final["stop_reason"] = evaluation_failure_text(state.get("evaluation_result"))
    kind = str((state.get("test_results") or {}).get("failure_class") or "")
    if kind == "missing_dependency":
        final["stop_reason"] = (
            "Automatic repair was not started because this is a missing installed package, not an application-code defect. "
            + str(final.get("stop_reason") or state.get("last_error") or "")
        ).strip()
        final["unrecoverable"] = True
    elif kind == "infrastructure":
        final["stop_reason"] = (
            "Automatic repair was not started because the test runner environment failed. "
            + str(final.get("stop_reason") or state.get("last_error") or "")
        ).strip()
        final["unrecoverable"] = True
    if not final.get("last_error") and final.get("stop_reason"):
        final["last_error"] = final["stop_reason"]
    return {**state, "status": status, "phase": phase, "final_output": final, "last_error": final.get("last_error") or state.get("last_error")}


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
    g.add_conditional_edges(
        "coder",
        _after_coder,
        {
            "tester": "tester",
            "end": "finalize_fail",
        },
    )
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
