from __future__ import annotations

import logging
import uuid
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import func, select

from app.config import get_settings
from app.graph.scenarios import normalize_scenario, seed_memory_scenario
from app.memory.episodic import episodic_memory
from app.models.db import AgentEvent, AgentOutput, DevSession, EvaluationResult, Project, WorkflowRun, get_db
from app.services.events import event_bus

logger = logging.getLogger(__name__)


def stats() -> dict[str, int]:
    db = get_db()
    try:
        projects = db.scalar(select(func.count()).select_from(Project)) or 0
        active = db.scalar(select(func.count()).select_from(WorkflowRun).where(WorkflowRun.status.in_(["queued", "running"]))) or 0
        evals = db.scalar(select(func.count()).select_from(EvaluationResult).where(EvaluationResult.status == "PASS")) or 0
        events = db.scalar(select(func.count()).select_from(AgentEvent)) or 0
        from app.models.db import MemoryMetadata

        memories = db.scalar(select(func.count()).select_from(MemoryMetadata)) or 0
        return {
            "projects": int(projects),
            "active_runs": int(active),
            "successful_evaluations": int(evals),
            "agent_executions": int(events),
            "memory_entries": int(memories),
        }
    finally:
        db.close()


def create_project(data: dict[str, Any]) -> Project:
    db = get_db()
    try:
        project = Project(
            id=str(uuid.uuid4()),
            name=data["name"],
            description=data.get("description") or "",
            requirements=data.get("requirements") or "",
            technology_preferences=data.get("technology_preferences") or "",
            repository=data.get("repository") or "",
            evaluation_criteria=data.get("evaluation_criteria") or "",
            max_iterations=int(data.get("max_iterations") or get_settings().max_iterations),
        )
        db.add(project)
        db.commit()
        db.refresh(project)
        return project
    finally:
        db.close()


def list_projects() -> list[Project]:
    db = get_db()
    try:
        return list(db.scalars(select(Project).order_by(Project.created_at.desc())))
    finally:
        db.close()


def get_project(project_id: str) -> Project | None:
    db = get_db()
    try:
        return db.get(Project, project_id)
    finally:
        db.close()


def list_runs() -> list[WorkflowRun]:
    db = get_db()
    try:
        return list(db.scalars(select(WorkflowRun).order_by(WorkflowRun.created_at.desc())))
    finally:
        db.close()


def list_runs_for_project(project_id: str) -> list[WorkflowRun]:
    db = get_db()
    try:
        return list(
            db.scalars(
                select(WorkflowRun).where(WorkflowRun.project_id == project_id).order_by(WorkflowRun.created_at.desc())
            )
        )
    finally:
        db.close()


def get_run(run_id: str) -> WorkflowRun | None:
    db = get_db()
    try:
        return db.get(WorkflowRun, run_id)
    finally:
        db.close()


def run_events(run_id: str, limit: int = 200, offset: int = 0) -> list[AgentEvent]:
    db = get_db()
    try:
        stmt = (
            select(AgentEvent)
            .where(AgentEvent.run_id == run_id)
            .order_by(AgentEvent.id.asc())
            .offset(offset)
            .limit(limit)
        )
        return list(db.scalars(stmt))
    finally:
        db.close()


def run_outputs(run_id: str) -> list[AgentOutput]:
    db = get_db()
    try:
        return list(db.scalars(select(AgentOutput).where(AgentOutput.run_id == run_id).order_by(AgentOutput.id.asc())))
    finally:
        db.close()


def request_cancel(run_id: str) -> WorkflowRun | None:
    db = get_db()
    try:
        run = db.get(WorkflowRun, run_id)
        if not run:
            return None
        run.cancel_requested = True
        if run.status in {"queued", "running"}:
            run.status = "cancelled"
        db.commit()
        db.refresh(run)
        return run
    finally:
        db.close()


async def start_workflow(
    project: Project,
    user_request: str | None,
    max_iterations: int | None,
    demo_scenario: str | None = None,
) -> WorkflowRun:
    settings = get_settings()
    scenario = normalize_scenario(demo_scenario)
    db = get_db()
    try:
        session = DevSession(
            id=str(uuid.uuid4()),
            project_id=project.id,
            user_request=(user_request or project.requirements or project.description or project.name).strip(),
        )
        run = WorkflowRun(
            id=str(uuid.uuid4()),
            project_id=project.id,
            session_id=session.id,
            status="queued",
            demo_mode=settings.effective_demo_mode or bool(scenario),
            demo_scenario=scenario,
            max_iterations=max_iterations or project.max_iterations or settings.max_iterations,
        )
        db.add(session)
        db.add(run)
        db.commit()
        db.refresh(run)
        run_id = run.id
        session_id = session.id
        request_text = session.user_request
        max_iters = run.max_iterations
    finally:
        db.close()

    if scenario == "memory_retrieval":
        seed_memory_scenario(project.id, session_id, request_text)

    import asyncio

    asyncio.create_task(_execute_run(run_id, session_id, project, request_text, scenario, max_iters))
    return get_run(run_id)  # type: ignore[return-value]


async def _execute_run(
    run_id: str,
    session_id: str,
    project: Project,
    user_request: str,
    demo_scenario: str = "",
    max_iterations: int | None = None,
) -> None:
    settings = get_settings()
    db = get_db()
    try:
        run = db.get(WorkflowRun, run_id)
        if run:
            run.status = "running"
            run.started_at = datetime.now(timezone.utc)
            db.commit()
    finally:
        db.close()

    initial = {
        "user_request": user_request,
        "project_id": project.id,
        "session_id": session_id,
        "run_id": run_id,
        "requirements": project.requirements,
        "technology_preferences": project.technology_preferences,
        "evaluation_criteria": project.evaluation_criteria,
        "iteration_count": 0,
        "max_iterations": max_iterations or project.max_iterations or settings.max_iterations,
        "demo_mode": settings.effective_demo_mode or bool(demo_scenario),
        "demo_scenario": demo_scenario,
        "status": "running",
        "skip_to": "planner",
        "reexecution_target": "planner",
    }
    await event_bus.publish(
        run_id,
        {
            "event": "workflow_started",
            "agent": "system",
            "status": "RUNNING",
            "iteration": 0,
            "run_id": run_id,
            "project_id": project.id,
            "session_id": session_id,
            "payload": {"demo_mode": settings.effective_demo_mode or bool(demo_scenario), "demo_scenario": demo_scenario},
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "demo_mode": settings.effective_demo_mode or bool(demo_scenario),
            "demo_scenario": demo_scenario,
            "demo_simulated": bool(demo_scenario),
        },
    )
    episodic_memory.record_event(
        run_id=run_id,
        session_id=session_id,
        project_id=project.id,
        agent="system",
        event="workflow_started",
        status="RUNNING",
    )
    try:
        from app.graph.orchestrator import orchestrator

        result = await orchestrator.ainvoke(initial)
        status = result.get("status") or "completed"
        preview = None
        eval_status = ((result.get("evaluation_result") or {}).get("status"))
        if status == "completed" and eval_status == "PASS":
            try:
                from app.runtime.service import runtime_service

                preview = runtime_service.start(project.id)
            except Exception as exc:  # noqa: BLE001
                logger.warning("preview start failed: %s", exc)
                preview = {"state": "FAILED", "error": str(exc), "demo_simulated": False}
        db = get_db()
        try:
            run = db.get(WorkflowRun, run_id)
            if run:
                run.status = status
                final = result.get("final_output") or {}
                if preview:
                    final = {**final, "runtime": {k: preview.get(k) for k in ("state", "port", "health", "preview_url", "isolation", "error", "app_type")}}
                run.final_output = final
                run.iteration_count = int(result.get("iteration_count") or run.iteration_count)
                run.completed_at = datetime.now(timezone.utc)
                if result.get("last_error"):
                    run.error_message = str(result["last_error"])
                db.commit()
        finally:
            db.close()
        await event_bus.publish(
            run_id,
            {
                "event": "workflow_completed",
                "agent": "system",
                "status": status.upper() if isinstance(status, str) else "COMPLETED",
                "iteration": result.get("iteration_count"),
                "run_id": run_id,
                "project_id": project.id,
                "session_id": session_id,
                "payload": result.get("final_output") or {},
                "timestamp": datetime.now(timezone.utc).isoformat(),
                "demo_mode": settings.effective_demo_mode or bool(demo_scenario),
                "demo_scenario": demo_scenario,
                "demo_simulated": bool(demo_scenario),
            },
        )
        episodic_memory.record_event(
            run_id=run_id,
            session_id=session_id,
            project_id=project.id,
            agent="system",
            event="workflow_completed",
            status=str(status),
            payload=result.get("final_output"),
        )
    except Exception as exc:  # noqa: BLE001
        logger.exception("workflow failed")
        db = get_db()
        try:
            run = db.get(WorkflowRun, run_id)
            if run:
                run.status = "failed"
                run.error_message = str(exc)
                run.completed_at = datetime.now(timezone.utc)
                db.commit()
        finally:
            db.close()
        await event_bus.publish(
            run_id,
            {
                "event": "workflow_failed",
                "agent": "system",
                "status": "FAILED",
                "run_id": run_id,
                "project_id": project.id,
                "session_id": session_id,
                "payload": {"error": "Workflow failed. See developer logs for details."},
                "timestamp": datetime.now(timezone.utc).isoformat(),
                "demo_mode": settings.effective_demo_mode or bool(demo_scenario),
                "demo_scenario": demo_scenario,
                "demo_simulated": bool(demo_scenario),
            },
        )
