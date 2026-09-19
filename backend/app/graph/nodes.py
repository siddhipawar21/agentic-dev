from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any

from app.agents.coder import CoderAgent
from app.agents.planner import PlannerAgent
from app.agents.reviewer import ReviewerAgent
from app.agents.tester import TesterAgent
from app.evaluation.feedback import build_feedback
from app.evaluation.harness import evaluation_harness
from app.graph import phases
from app.graph.state import WorkflowState
from app.logging_config import log_event
from app.memory.episodic import episodic_memory
from app.memory.service import memory_service
from app.models.db import AgentOutput, WorkflowRun, get_db
from app.services.events import event_bus
from app.services.workspace import workspace_service

logger = logging.getLogger(__name__)

planner_agent = PlannerAgent()
coder_agent = CoderAgent()
tester_agent = TesterAgent()
reviewer_agent = ReviewerAgent()


async def emit(state: WorkflowState, event: str, agent: str = "system", payload: dict[str, Any] | None = None, status: str = "") -> None:
    body = {
        "event": event,
        "agent": agent,
        "status": status,
        "iteration": state.get("iteration_count", 0),
        "run_id": state.get("run_id"),
        "project_id": state.get("project_id"),
        "session_id": state.get("session_id"),
        "payload": payload or {},
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "demo_mode": bool(state.get("demo_mode")),
        "demo_scenario": state.get("demo_scenario") or "",
        "demo_simulated": bool(state.get("demo_scenario") or state.get("demo_mode")),
    }
    episodic_memory.record_event(
        run_id=state["run_id"],
        session_id=state["session_id"],
        project_id=state["project_id"],
        agent=agent,
        event=event,
        status=status,
        iteration=state.get("iteration_count", 0),
        payload=payload,
    )
    log_event(
        logger,
        event,
        project_id=state.get("project_id"),
        run_id=state.get("run_id"),
        session_id=state.get("session_id"),
        agent=agent,
        status=status,
    )
    await event_bus.publish(state["run_id"], body)


def _cancelled(state: WorkflowState) -> bool:
    db = get_db()
    try:
        run = db.get(WorkflowRun, state["run_id"])
        return bool(run and run.cancel_requested)
    finally:
        db.close()


def _save_output(run_id: str, agent: str, iteration: int, output: dict[str, Any]) -> None:
    db = get_db()
    try:
        db.add(AgentOutput(run_id=run_id, agent=agent, iteration=iteration, output=output))
        db.commit()
    finally:
        db.close()


def persist_run(run_id: str, **fields: Any) -> None:
    db = get_db()
    try:
        run = db.get(WorkflowRun, run_id)
        if not run:
            return
        for key, value in fields.items():
            if hasattr(run, key):
                setattr(run, key, value)
        db.commit()
    finally:
        db.close()


async def retrieve_memory_node(state: WorkflowState) -> WorkflowState:
    if _cancelled(state):
        return {**state, "cancelled": True, "status": "cancelled"}
    persist_run(state["run_id"], phase=phases.MEMORY_RETRIEVED, status="running")
    await emit(state, "memory.retrieved", "memory", status="RUNNING")
    mem = memory_service.retrieve_for_agents(
        project_id=state["project_id"],
        user_request=state.get("user_request", ""),
        session_id=state.get("session_id", ""),
    )
    payload = {
        "counts": {"episodic": len(mem.get("episodic") or []), "semantic": len(mem.get("semantic") or [])},
        "sqlite": (mem.get("episodic") or [])[:8],
        "chromadb": [
            {
                "content": (item.get("content") if isinstance(item, dict) else str(item))[:240],
                "relevance": item.get("relevance") if isinstance(item, dict) else None,
                "memory_type": (item.get("metadata") or {}).get("memory_type") if isinstance(item, dict) else None,
            }
            for item in (mem.get("semantic") or [])[:6]
        ],
        "semantic_preview": [
            {
                "content": (item.get("content") if isinstance(item, dict) else str(item))[:240],
                "relevance": item.get("relevance") if isinstance(item, dict) else None,
                "memory_type": (item.get("metadata") or {}).get("memory_type") if isinstance(item, dict) else None,
            }
            for item in (mem.get("semantic") or [])[:6]
        ],
        "demo_simulated": bool(state.get("demo_scenario")),
    }
    await emit(state, "memory.retrieved", "memory", payload=payload, status="COMPLETED")
    await emit(state, "memory_retrieved", "memory", payload=payload, status="COMPLETED")
    return {**state, "retrieved_memory": mem, "phase": phases.MEMORY_RETRIEVED}


async def planner_node(state: WorkflowState) -> WorkflowState:
    if _cancelled(state):
        return {**state, "cancelled": True, "status": "cancelled"}
    persist_run(state["run_id"], phase=phases.PLANNING, status="running")
    await emit(state, "planner.started", "planner", status="RUNNING")
    await emit(state, "planner_started", "planner", status="RUNNING")
    try:
        plan = planner_agent.run(state)
        _save_output(state["run_id"], "planner", state.get("iteration_count", 0), plan)
        persist_run(state["run_id"], plan=plan, phase=phases.PLANNING)
        payload = {"project_goal": plan.get("project_goal"), "demo_simulated": plan.get("demo_simulated"), "apis": plan.get("apis"), "files": plan.get("files")}
        await emit(state, "planner.completed", "planner", payload=payload, status="COMPLETED")
        await emit(state, "planner_completed", "planner", payload=payload, status="COMPLETED")
        return {**state, "plan": plan, "last_error": "", "phase": phases.PLANNING}
    except Exception as exc:  # noqa: BLE001
        persist_run(state["run_id"], phase=phases.FAILED, status="failed", error_message=str(exc))
        await emit(state, "planner.failed", "planner", payload={"error": str(exc)}, status="FAILED")
        return {**state, "last_error": f"Planner failed: {exc}", "status": "failed", "phase": phases.FAILED}


async def coder_node(state: WorkflowState) -> WorkflowState:
    if _cancelled(state) or state.get("status") == "failed":
        return state
    persist_run(state["run_id"], phase=phases.CODING, status="running")
    await emit(state, "coder.started", "coder", status="RUNNING")
    await emit(state, "coder_started", "coder", status="RUNNING")
    try:
        result = coder_agent.run(state)
        _save_output(state["run_id"], "coder", state.get("iteration_count", 0), result)
        for f in result.get("generated_files") or []:
            await emit(state, "files.created", "coder", payload={"path": f, "on_disk": True}, status="COMPLETED")
            await emit(state, "file_created", "coder", payload={"path": f, "on_disk": True}, status="COMPLETED")
        payload = {
            "files": result.get("generated_files"),
            "files_created": result.get("files_created"),
            "files_modified": result.get("files_modified"),
            "project_path": result.get("project_path"),
            "entrypoint": result.get("entrypoint"),
            "run_command": result.get("run_command"),
            "test_command": result.get("test_command"),
            "project_type": result.get("project_type"),
            "files_on_disk": result.get("files_on_disk"),
            "demo_simulated": result.get("demo_simulated"),
        }
        ok = bool(result.get("wrote_files") or result.get("generated_files"))
        persist_run(state["run_id"], phase=phases.CODE_GENERATED if ok else phases.FAILED)
        await emit(state, "coder.completed", "coder", payload=payload, status="COMPLETED" if ok else "FAILED")
        await emit(state, "coder_completed", "coder", payload=payload, status="COMPLETED" if ok else "FAILED")
        return {**state, "coder_result": result, "generated_files": result.get("generated_files") or [], "phase": phases.CODE_GENERATED if ok else phases.FAILED}
    except Exception as exc:  # noqa: BLE001
        await emit(state, "coder.failed", "coder", payload={"error": str(exc)}, status="FAILED")
        persist_run(state["run_id"], phase=phases.FAILED, status="failed", error_message=str(exc))
        return {**state, "last_error": f"Coder failed: {exc}", "status": "failed", "phase": phases.FAILED}


async def tester_node(state: WorkflowState) -> WorkflowState:
    if _cancelled(state) or state.get("status") == "failed":
        return state
    persist_run(state["run_id"], phase=phases.TESTING, status="running")
    await emit(state, "tester.started", "tester", status="RUNNING")
    await emit(state, "tester_started", "tester", status="RUNNING")
    await emit(state, "test.started", "tester", status="RUNNING")
    try:
        result = tester_agent.run(state)
        _save_output(state["run_id"], "tester", state.get("iteration_count", 0), result)
        persist_run(state["run_id"], phase=phases.TESTED)
        payload = {
            "status": result.get("status"),
            "tests_run": result.get("tests_run"),
            "tests_passed": result.get("tests_passed"),
            "tests_failed": result.get("tests_failed"),
            "executed": result.get("executed"),
            "errors": result.get("errors"),
        }
        st = "COMPLETED" if result.get("status") == "PASS" else "FAILED"
        await emit(state, "test.completed", "tester", payload=payload, status=st)
        await emit(state, "test_completed", "tester", payload=payload, status=st)
        return {**state, "test_results": result, "phase": phases.TESTED}
    except Exception as exc:  # noqa: BLE001
        await emit(state, "tester.failed", "tester", payload={"error": str(exc)}, status="FAILED")
        persist_run(state["run_id"], phase=phases.FAILED, status="failed", error_message=str(exc))
        return {**state, "last_error": f"Tester failed: {exc}", "status": "failed", "phase": phases.FAILED}


async def reviewer_node(state: WorkflowState) -> WorkflowState:
    if _cancelled(state) or state.get("status") == "failed":
        return state
    persist_run(state["run_id"], phase=phases.REVIEWING, status="running")
    await emit(state, "reviewer.started", "reviewer", status="RUNNING")
    await emit(state, "review_started", "reviewer", status="RUNNING")
    try:
        result = reviewer_agent.run(state)
        _save_output(state["run_id"], "reviewer", state.get("iteration_count", 0), result)
        persist_run(state["run_id"], phase=phases.REVIEWED)
        payload = {"status": result.get("status"), "issues": result.get("issues")}
        st = "COMPLETED" if result.get("status") == "PASS" else "FAILED"
        await emit(state, "reviewer.completed", "reviewer", payload=payload, status=st)
        await emit(state, "review_completed", "reviewer", payload=payload, status=st)
        return {**state, "review_results": result, "phase": phases.REVIEWED}
    except Exception as exc:  # noqa: BLE001
        await emit(state, "reviewer.failed", "reviewer", payload={"error": str(exc)}, status="FAILED")
        persist_run(state["run_id"], phase=phases.FAILED, status="failed", error_message=str(exc))
        return {**state, "last_error": f"Reviewer failed: {exc}", "status": "failed", "phase": phases.FAILED}


async def evaluation_node(state: WorkflowState) -> WorkflowState:
    if _cancelled(state) or state.get("status") == "failed":
        return state
    persist_run(state["run_id"], phase=phases.EVALUATING, status="running")
    await emit(state, "evaluation.started", "evaluation", status="RUNNING")
    await emit(state, "evaluation_started", "evaluation", status="RUNNING")
    iteration = int(state.get("iteration_count") or 0) + 1
    on_disk = workspace_service.existing_files(state["project_id"])
    ctx = {
        "user_request": state.get("user_request"),
        "plan": state.get("plan"),
        "generated_files": on_disk or state.get("generated_files"),
        "workspace": str(workspace_service.project_dir(state["project_id"])),
        "test_results": state.get("test_results"),
        "review_results": state.get("review_results"),
        "demo_scenario": state.get("demo_scenario") or "",
        "iteration_count": state.get("iteration_count") or 0,
    }
    result = evaluation_harness.run(ctx)
    result["demo_scenario"] = state.get("demo_scenario") or ""
    from app.models.db import EvaluationResult

    db = get_db()
    try:
        db.add(
            EvaluationResult(
                run_id=state["run_id"],
                iteration=iteration,
                status=result["status"],
                score=result.get("score"),
                criteria=result.get("criteria") or [],
                failures=result.get("failures") or [],
                feedback=result.get("feedback") or [],
                demo_simulated=False,
            )
        )
        run = db.get(WorkflowRun, state["run_id"])
        if run:
            run.iteration_count = iteration
        db.commit()
    finally:
        db.close()
    await emit(state, "evaluation_completed", "evaluation", payload={"status": result["status"], "failures": result.get("failures"), "score": result.get("score")}, status=result["status"])
    if result["status"] == "PASS":
        persist_run(state["run_id"], phase=phases.EVALUATION_PASSED)
        await emit(state, "evaluation.passed", "evaluation", payload={"status": "PASS", "failures": result.get("failures")}, status="PASS")
        phase = phases.EVALUATION_PASSED
    else:
        persist_run(state["run_id"], phase=phases.EVALUATION_FAILED)
        await emit(state, "evaluation.failed", "evaluation", payload={"status": "FAIL", "failures": result.get("failures")}, status="FAIL")
        phase = phases.EVALUATION_FAILED
    return {**state, "evaluation_result": result, "iteration_count": iteration, "phase": phase}


async def feedback_node(state: WorkflowState) -> WorkflowState:
    evaluation = state.get("evaluation_result") or {}
    fb = build_feedback(
        evaluation,
        state.get("test_results"),
        state.get("review_results"),
        demo_scenario=str(state.get("demo_scenario") or ""),
    )
    persist_run(state["run_id"], phase=phases.FEEDBACK_GENERATED)
    await emit(state, "feedback.created", "evaluation", payload=fb, status="COMPLETED")
    await emit(state, "feedback_generated", "evaluation", payload=fb, status="COMPLETED")
    memory_service.store_memory(
        f"Evaluation feedback: {fb}",
        project_id=state["project_id"],
        session_id=state.get("session_id", ""),
        agent="evaluation",
        memory_type="failure",
    )
    persist_run(state["run_id"], phase=phases.REEXECUTING)
    await emit(state, "reexecution.started", "system", payload={"target": fb["reexecution_target"], "iteration": state.get("iteration_count")}, status="RUNNING")
    await emit(state, "reexecution_started", "system", payload={"target": fb["reexecution_target"], "iteration": state.get("iteration_count")}, status="RUNNING")
    return {**state, "feedback": fb, "reexecution_target": fb["reexecution_target"], "skip_to": fb["reexecution_target"], "phase": phases.REEXECUTING}


async def await_approval_node(state: WorkflowState) -> WorkflowState:
    plan = state.get("plan") or {}
    snapshot = {
        "user_request": state.get("user_request"),
        "project_id": state.get("project_id"),
        "session_id": state.get("session_id"),
        "run_id": state.get("run_id"),
        "requirements": state.get("requirements"),
        "technology_preferences": state.get("technology_preferences"),
        "evaluation_criteria": state.get("evaluation_criteria"),
        "retrieved_memory": state.get("retrieved_memory"),
        "plan": plan,
        "iteration_count": state.get("iteration_count") or 0,
        "max_iterations": state.get("max_iterations"),
        "demo_mode": state.get("demo_mode"),
        "demo_scenario": state.get("demo_scenario"),
        "plan_approved": False,
    }
    persist_run(
        state["run_id"],
        status="awaiting_plan_approval",
        phase=phases.AWAITING_PLAN_APPROVAL,
        plan=plan,
        plan_approved=False,
        graph_snapshot=snapshot,
        completed_at=None,
    )
    payload = {"plan": plan, "phase": phases.AWAITING_PLAN_APPROVAL}
    await emit(state, "plan.awaiting_approval", "planner", payload=payload, status="WAITING")
    return {**state, "status": "awaiting_plan_approval", "phase": phases.AWAITING_PLAN_APPROVAL, "plan_approved": False}
