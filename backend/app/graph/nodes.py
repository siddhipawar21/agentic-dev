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


async def retrieve_memory_node(state: WorkflowState) -> WorkflowState:
    if _cancelled(state):
        return {**state, "cancelled": True, "status": "cancelled"}
    await emit(state, "memory_retrieved", "memory", status="RUNNING")
    mem = memory_service.retrieve_for_agents(
        project_id=state["project_id"],
        user_request=state.get("user_request", ""),
        session_id=state.get("session_id", ""),
    )
    await emit(
        state,
        "memory_retrieved",
        "memory",
        payload={
            "counts": {"episodic": len(mem.get("episodic") or []), "semantic": len(mem.get("semantic") or [])},
            "semantic_preview": [
                {
                    "content": (item.get("content") if isinstance(item, dict) else str(item))[:240],
                    "relevance": item.get("relevance") if isinstance(item, dict) else None,
                    "memory_type": (item.get("metadata") or {}).get("memory_type") if isinstance(item, dict) else None,
                }
                for item in (mem.get("semantic") or [])[:6]
            ],
            "demo_simulated": bool(state.get("demo_scenario")),
        },
        status="COMPLETED",
    )
    return {**state, "retrieved_memory": mem}


async def planner_node(state: WorkflowState) -> WorkflowState:
    if _cancelled(state):
        return {**state, "cancelled": True, "status": "cancelled"}
    await emit(state, "planner_started", "planner", status="RUNNING")
    try:
        plan = planner_agent.run(state)
        _save_output(state["run_id"], "planner", state.get("iteration_count", 0), plan)
        await emit(state, "planner_completed", "planner", payload={"project_goal": plan.get("project_goal"), "demo_simulated": plan.get("demo_simulated")}, status="COMPLETED")
        return {**state, "plan": plan, "last_error": ""}
    except Exception as exc:  # noqa: BLE001
        await emit(state, "planner_failed", "planner", payload={"error": str(exc)}, status="FAILED")
        return {**state, "last_error": f"Planner failed: {exc}", "status": "failed"}


async def coder_node(state: WorkflowState) -> WorkflowState:
    if _cancelled(state) or state.get("status") == "failed":
        return state
    await emit(state, "coder_started", "coder", status="RUNNING")
    try:
        result = coder_agent.run(state)
        _save_output(state["run_id"], "coder", state.get("iteration_count", 0), result)
        for f in result.get("generated_files") or []:
            await emit(state, "file_created", "coder", payload={"path": f, "on_disk": True}, status="COMPLETED")
        await emit(
            state,
            "coder_completed",
            "coder",
            payload={
                "files": result.get("generated_files"),
                "files_created": result.get("files_created"),
                "files_on_disk": result.get("files_on_disk"),
                "demo_simulated": result.get("demo_simulated"),
            },
            status="COMPLETED" if result.get("files_created") else "FAILED",
        )
        return {**state, "coder_result": result, "generated_files": result.get("generated_files") or []}
    except Exception as exc:  # noqa: BLE001
        await emit(state, "coder_failed", "coder", payload={"error": str(exc)}, status="FAILED")
        return {**state, "last_error": f"Coder failed: {exc}", "status": "failed"}


async def tester_node(state: WorkflowState) -> WorkflowState:
    if _cancelled(state) or state.get("status") == "failed":
        return state
    await emit(state, "tester_started", "tester", status="RUNNING")
    try:
        result = tester_agent.run(state)
        _save_output(state["run_id"], "tester", state.get("iteration_count", 0), result)
        await emit(
            state,
            "test_completed",
            "tester",
            payload={
                "status": result.get("status"),
                "tests_run": result.get("tests_run"),
                "tests_passed": result.get("tests_passed"),
                "tests_failed": result.get("tests_failed"),
                "executed": result.get("executed"),
                "errors": result.get("errors"),
            },
            status="COMPLETED" if result.get("status") == "PASS" else "FAILED",
        )
        return {**state, "test_results": result}
    except Exception as exc:  # noqa: BLE001
        await emit(state, "tester_failed", "tester", payload={"error": str(exc)}, status="FAILED")
        return {**state, "last_error": f"Tester failed: {exc}", "status": "failed"}


async def reviewer_node(state: WorkflowState) -> WorkflowState:
    if _cancelled(state) or state.get("status") == "failed":
        return state
    await emit(state, "review_started", "reviewer", status="RUNNING")
    try:
        result = reviewer_agent.run(state)
        _save_output(state["run_id"], "reviewer", state.get("iteration_count", 0), result)
        await emit(state, "review_completed", "reviewer", payload={"status": result.get("status"), "issues": result.get("issues")}, status="COMPLETED" if result.get("status") == "PASS" else "FAILED")
        return {**state, "review_results": result}
    except Exception as exc:  # noqa: BLE001
        await emit(state, "reviewer_failed", "reviewer", payload={"error": str(exc)}, status="FAILED")
        return {**state, "last_error": f"Reviewer failed: {exc}", "status": "failed"}


async def evaluation_node(state: WorkflowState) -> WorkflowState:
    if _cancelled(state) or state.get("status") == "failed":
        return state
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
    return {**state, "evaluation_result": result, "iteration_count": iteration}


async def feedback_node(state: WorkflowState) -> WorkflowState:
    evaluation = state.get("evaluation_result") or {}
    fb = build_feedback(
        evaluation,
        state.get("test_results"),
        state.get("review_results"),
        demo_scenario=str(state.get("demo_scenario") or ""),
    )
    await emit(state, "feedback_generated", "evaluation", payload=fb, status="COMPLETED")
    memory_service.store_memory(
        f"Evaluation feedback: {fb}",
        project_id=state["project_id"],
        session_id=state.get("session_id", ""),
        agent="evaluation",
        memory_type="failure",
    )
    await emit(state, "reexecution_started", "system", payload={"target": fb["reexecution_target"], "iteration": state.get("iteration_count")}, status="RUNNING")
    return {**state, "feedback": fb, "reexecution_target": fb["reexecution_target"], "skip_to": fb["reexecution_target"]}
