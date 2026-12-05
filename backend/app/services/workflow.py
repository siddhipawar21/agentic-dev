from __future__ import annotations

import asyncio
import logging
import re
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import func, select

from app.config import get_settings
from app.memory.episodic import episodic_memory
from app.models.db import AgentEvent, AgentOutput, DevSession, EvaluationResult, Project, WorkflowRun, get_db
from app.services.events import event_bus
from app.graph import phases

logger = logging.getLogger(__name__)


def stats() -> dict[str, int]:
    db = get_db()
    try:
        projects = db.scalar(select(func.count()).select_from(Project)) or 0
        active = db.scalar(select(func.count()).select_from(WorkflowRun).where(WorkflowRun.status.in_(["queued", "running", "awaiting_plan_approval"]))) or 0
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


def resolve_user_request(
    project: Any,
    session_id: str = "",
    user_request: str = "",
    state: dict[str, Any] | None = None,
) -> str:
    """Safely resolve the user request from explicit argument, state, session, or project requirements."""
    if user_request and str(user_request).strip():
        return str(user_request).strip()
    if state and isinstance(state, dict) and state.get("user_request"):
        return str(state["user_request"]).strip()
    if session_id:
        try:
            sess = get_session(session_id)
            if sess and getattr(sess, "user_request", None):
                return str(sess.user_request).strip()
        except Exception:
            pass
    if hasattr(project, "requirements") and project.requirements:
        return str(project.requirements).strip()
    if hasattr(project, "description") and project.description:
        return str(project.description).strip()
    if hasattr(project, "name") and project.name:
        return str(project.name).strip()
    return ""


def create_project(data: dict[str, Any]) -> Project:
    db = get_db()
    try:
        project = Project(
            id=str(uuid.uuid4()),
            name=data["name"],
            description=data.get("description") or "",
            requirements=data.get("requirements") or data.get("user_request") or "",
            technology_preferences=data.get("technology_preferences") or "",
            repository=data.get("repository") or "",
            evaluation_criteria=data.get("evaluation_criteria") or "",
            max_iterations=int(data.get("max_iterations") or get_settings().max_iterations),
            owner_id=str(data.get("owner_id") or ""),
        )
        db.add(project)
        db.commit()
        db.refresh(project)
        return project
    finally:
        db.close()


def list_projects(owner_id: str | None = None) -> list[Project]:
    db = get_db()
    try:
        stmt = select(Project).order_by(Project.created_at.desc())
        if owner_id:
            stmt = stmt.where(Project.owner_id == owner_id)
        return list(db.scalars(stmt))
    finally:
        db.close()


def get_project(project_id: str) -> Project | None:
    db = get_db()
    try:
        return db.get(Project, project_id)
    finally:
        db.close()


def list_runs(owner_id: str | None = None) -> list[WorkflowRun]:
    db = get_db()
    try:
        stmt = select(WorkflowRun).order_by(WorkflowRun.created_at.desc())
        if owner_id:
            stmt = stmt.join(Project, WorkflowRun.project_id == Project.id).where(Project.owner_id == owner_id)
        return list(db.scalars(stmt))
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
    """Ask a live workflow to stop.

    A queued run, or one waiting for approval with no worker, becomes
    CANCELLED immediately. A running worker stays in CANCELLING until that
    worker stops writing files and records the terminal state itself.
    """
    from app.services.execution import is_active, request_stop

    db = get_db()
    try:
        run = db.get(WorkflowRun, run_id)
        if not run:
            return None
        now = datetime.now(timezone.utc)
        run.cancel_requested = True
        run.updated_at = now
        if run.status in phases.TERMINAL_STATUSES:
            run.latest_diagnostic = "Cancellation was not applied because the workflow is already finished."
        elif run.status in {"queued", "awaiting_plan_approval"} and not is_active(run_id):
            run.status = "cancelled"
            run.phase = phases.CANCELLED
            run.completed_at = now
            run.current_operation = "Cancelled"
            run.latest_diagnostic = "Cancelled before the next agent started. Saved project files were kept."
            run.last_progress_at = now
        else:
            request_stop(run_id, "cancel")
            run.phase = phases.CANCELLING
            run.current_operation = "Cancellation requested. Stopping after the current step."
            run.latest_diagnostic = (
                "Cancellation is in progress. An in-flight model request cannot always be aborted instantly; "
                "no further files or agents will start after it returns."
            )
            run.last_progress_at = now
        db.commit()
        db.refresh(run)
        episodic_memory.record_event(
            run_id=run.id,
            session_id=run.session_id,
            project_id=run.project_id,
            agent="system",
            event="workflow.cancel_requested",
            status=run.status,
            payload={"phase": run.phase, "diagnostic": run.latest_diagnostic},
        )
        return run
    finally:
        db.close()


def recover_interrupted_runs() -> int:
    """Mark runs left active by a previous process as interrupted.

    A recent heartbeat is left alone. Another process, including a dev-server
    reload, shares this database and must not cancel a live model call.
    This does not restart runs. The user can resume a supported stage.
    """
    from app.services.execution import is_active

    settings = get_settings()
    grace = timedelta(seconds=int(settings.stale_run_seconds))
    db = get_db()
    changed = 0
    try:
        rows = list(
            db.scalars(
                select(WorkflowRun).where(WorkflowRun.status.in_(["queued", "running"]))
            )
        )
        now = datetime.now(timezone.utc)
        for run in rows:
            if is_active(run.id):
                continue
            stamp = run.last_heartbeat_at or run.last_progress_at or run.updated_at or run.started_at or run.created_at
            if stamp is not None and now - _as_utc(stamp) < grace:
                continue
            run.status = "interrupted"
            run.phase = phases.INTERRUPTED
            run.completed_at = run.completed_at or now
            run.updated_at = now
            run.last_progress_at = now
            run.current_operation = "Interrupted"
            message = "The backend restarted or the worker disappeared before this run finished. Saved files were kept."
            recorded = (run.error_message or "").strip()
            if recorded:
                run.latest_diagnostic = f"{message} Last recorded error: {recorded}"[:2000]
            else:
                run.latest_diagnostic = message
                run.error_message = message
            changed += 1
            episodic_memory.record_event(
                run_id=run.id,
                session_id=run.session_id,
                project_id=run.project_id,
                agent="system",
                event="workflow.interrupted",
                status="interrupted",
                payload={"diagnostic": message},
            )
        if changed:
            db.commit()
        return changed
    finally:
        db.close()


def recover_stale_runs() -> int:
    """Fail closed when a run has no live worker and no recent heartbeat."""
    from app.services.execution import is_active

    settings = get_settings()
    grace = timedelta(seconds=int(settings.stale_run_seconds))
    now = datetime.now(timezone.utc)
    db = get_db()
    changed = 0
    try:
        rows = list(db.scalars(select(WorkflowRun).where(WorkflowRun.status.in_(["queued", "running"]))))
        for run in rows:
            if is_active(run.id):
                deadline = run.timeout_deadline
                if deadline is not None and _as_utc(deadline) < now:
                    run.status = "timed_out"
                    run.phase = phases.TIMED_OUT
                    run.completed_at = now
                    run.updated_at = now
                    run.last_progress_at = now
                    run.current_operation = "Timed out"
                    run.latest_diagnostic = "The stage deadline passed while a worker was still recorded. Further agents will not start."
                    run.error_message = run.error_message or run.latest_diagnostic
                    changed += 1
                continue
            stamp = run.last_heartbeat_at or run.last_progress_at or run.updated_at
            if stamp is not None and now - _as_utc(stamp) < grace:
                continue
            latest_event = db.scalar(select(func.max(AgentEvent.timestamp)).where(AgentEvent.run_id == run.id))
            if latest_event is not None and now - _as_utc(latest_event) < grace:
                continue
            started = run.started_at or run.created_at
            if stamp is None and latest_event is None and started is not None and now - _as_utc(started) < grace:
                continue
            run.status = "interrupted"
            run.phase = phases.INTERRUPTED
            run.completed_at = now
            run.updated_at = now
            run.last_progress_at = now
            run.current_operation = "Interrupted"
            note = "No live worker or recent heartbeat was found for this run. It was not restarted automatically."
            recorded = (run.error_message or "").strip()
            if recorded and note not in recorded:
                run.latest_diagnostic = f"{note} Last recorded error: {recorded}"[:2000]
            else:
                run.latest_diagnostic = note
                if not recorded:
                    run.error_message = note
            changed += 1
        if changed:
            db.commit()
        return changed
    finally:
        db.close()


def _as_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


async def watch_runs() -> None:
    while True:
        await asyncio.sleep(15)
        try:
            recover_stale_runs()
        except Exception:
            logger.exception("workflow watchdog failed")


def _project_runs_in(project_id: str, statuses: set[str]) -> list[WorkflowRun]:
    db = get_db()
    try:
        return list(
            db.scalars(
                select(WorkflowRun)
                .where(WorkflowRun.project_id == project_id, WorkflowRun.status.in_(tuple(statuses)))
                .order_by(WorkflowRun.created_at.desc())
            )
        )
    finally:
        db.close()


def _record_finished_run(
    run_id: str,
    *,
    status: str,
    phase: str,
    final: dict,
    preview: dict | None,
    iteration: int,
    error: str,
    success: bool,
) -> None:
    """Store the graph result, including after a watchdog marked the run interrupted.

    The watchdog and the worker can race. A finishing worker of the same
    generation replaces that generic interrupt with the evaluation outcome.
    A cancelled run stays cancelled.
    """
    from app.services.execution import current_worker_generation

    db = get_db()
    try:
        run = db.get(WorkflowRun, run_id)
        if not run or run.cancel_requested or run.status == "cancelled":
            return
        expected = current_worker_generation(run_id)
        if expected is not None and int(getattr(run, "worker_generation", 0) or 0) != int(expected):
            return
        if run.status in phases.TERMINAL_STATUSES and run.status not in {"interrupted", "failed", "timed_out"}:
            return
        now = datetime.now(timezone.utc)
        run.status = status
        run.phase = phase
        run.final_output = final
        run.preview = preview
        if iteration:
            run.iteration_count = iteration
        run.completed_at = now
        run.updated_at = now
        run.last_progress_at = now
        if success:
            run.current_operation = "Completed"
            run.error_message = ""
            run.latest_diagnostic = "The workflow finished."
        else:
            run.current_operation = _stopping_operation(error, phase, final)
            if error:
                run.error_message = error[:2000]
                run.latest_diagnostic = error[:2000]
        db.commit()
    finally:
        db.close()


def _stopping_operation(error: str, phase: str, final: dict) -> str:
    """Name the stage that stopped the run, not an earlier evaluation result."""
    text = (error or "").strip().lower()
    if text.startswith("coder failed"):
        return "Coder failed"
    if text.startswith("planner failed"):
        return "Planner failed"
    if text.startswith("tester failed"):
        return "Tester failed"
    evaluation = final.get("evaluation") if isinstance(final, dict) else None
    if isinstance(evaluation, dict) and evaluation.get("status") == "FAIL":
        return "Evaluation failed"
    return phase.replace("_", " ").title()


def _seal_terminal(run_id: str, status: str, phase: str, message: str) -> None:
    from app.services.execution import current_worker_generation

    db = get_db()
    try:
        run = db.get(WorkflowRun, run_id)
        if not run or run.status in phases.TERMINAL_STATUSES:
            return
        expected = current_worker_generation(run_id)
        if expected is not None and int(getattr(run, "worker_generation", 0) or 0) != int(expected):
            return
        now = datetime.now(timezone.utc)
        run.status = status
        run.phase = phase
        run.completed_at = now
        run.updated_at = now
        run.last_progress_at = now
        run.current_operation = phase.replace("_", " ").title()
        run.latest_diagnostic = message
        if message and not run.error_message:
            run.error_message = message
        db.commit()
    finally:
        db.close()


async def start_workflow(
    project: Project,
    user_request: str | None,
    max_iterations: int | None,
    demo_scenario: str | None = None,
    execution_mode: str | None = None,
) -> WorkflowRun:
    del demo_scenario
    settings = get_settings()
    request_text = (user_request or project.requirements or project.description or project.name).strip()
    chosen_mode = (execution_mode or "").strip().lower()
    if chosen_mode == "demo":
        raise ValueError("Demo mode has been removed. Configure the model provider and submit the project again.")
    if not settings.provider_ready:
        raise ValueError(
            f"The model provider {settings.llm_provider or 'unconfigured'} has no API key. "
            "Add the provider key on the server. The workflow was not started and was not simulated."
        )
    scenario = ""
    use_demo = False
    for existing in _project_runs_in(project.id, phases.ACTIVE_RUN_STATUSES):
        session = get_session(existing.session_id)
        if (
            session
            and session.user_request.strip() == request_text
            and bool(existing.demo_mode) == use_demo
        ):
            return existing
        raise PermissionError(
            "A workflow is already active for this project. Approve, cancel, or wait for that run before starting another."
        )
    active = stats().get("active_runs") or 0
    if int(active) >= int(settings.max_concurrent_runs):
        raise PermissionError(
            f"Concurrent run limit reached ({settings.max_concurrent_runs}). Wait for an active run to finish or cancel it."
        )
    db = get_db()
    try:
        session = DevSession(
            id=str(uuid.uuid4()),
            project_id=project.id,
            user_request=request_text,
        )
        run = WorkflowRun(
            id=str(uuid.uuid4()),
            project_id=project.id,
            session_id=session.id,
            status="queued",
            phase=phases.RECEIVED,
            plan_approved=False,
            demo_mode=use_demo,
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

    import asyncio

    asyncio.create_task(
        _execute_run(
            run_id,
            session_id,
            project,
            request_text,
            scenario,
            max_iters,
            execution_mode="real",
        )
    )
    return get_run(run_id)  # type: ignore[return-value]


async def _execute_run(
    run_id: str,
    session_id: str,
    project: Project,
    user_request: str,
    demo_scenario: str = "",
    max_iterations: int | None = None,
    extra_state: dict[str, Any] | None = None,
    execution_mode: str | None = None,
) -> None:
    from app.services.execution import (
        bind_run,
        bind_execution_mode,
        bind_worker_generation,
        clear_stop,
        request_stop,
        reset_execution_mode,
        reset_worker_generation,
        stop_reason,
        unbind_run,
    )

    settings = get_settings()
    extra = extra_state or {}
    bind_run(run_id)
    mode = "real"
    del execution_mode
    mode_token = bind_execution_mode(mode)
    generation = 0
    db = get_db()
    try:
        run = db.get(WorkflowRun, run_id)
        if run and (run.cancel_requested or stop_reason(run_id) == "cancel" or run.status in phases.TERMINAL_STATUSES):
            if run.status not in phases.TERMINAL_STATUSES and (run.cancel_requested or stop_reason(run_id) == "cancel"):
                run.status = "cancelled"
                run.phase = phases.CANCELLED
                run.completed_at = datetime.now(timezone.utc)
                run.current_operation = "Cancelled"
                run.latest_diagnostic = "Cancelled before this attempt started. Saved files were kept."
                run.error_message = run.error_message or run.latest_diagnostic
                db.commit()
            unbind_run(run_id)
            return
        if run and not run.cancel_requested:
            clear_stop(run_id)
        if run:
            generation = int(getattr(run, "worker_generation", 0) or 0) + 1
            run.worker_generation = generation
            run.status = "running"
            run.phase = extra.get("phase") or phases.RECEIVED
            run.last_heartbeat_at = datetime.now(timezone.utc)
            run.last_progress_at = run.last_heartbeat_at
            if run.started_at is None:
                run.started_at = datetime.now(timezone.utc)
            run.completed_at = None
            if "plan_approved" in extra:
                plan_approved = bool(extra.get("plan_approved"))
                run.plan_approved = plan_approved
            else:
                plan_approved = bool(run.plan_approved)
            db.commit()
            stored_plan = run.plan
            stored_iteration = run.iteration_count
        else:
            stored_plan = extra.get("plan")
            stored_iteration = extra.get("iteration_count") or 0
            plan_approved = bool(extra.get("plan_approved"))
    finally:
        db.close()

    initial = {
        "user_request": user_request,
        "project_name": project.name,
        "description": project.description,
        "project_id": project.id,
        "session_id": session_id,
        "run_id": run_id,
        "requirements": project.requirements,
        "technology_preferences": project.technology_preferences,
        "evaluation_criteria": project.evaluation_criteria,
        "iteration_count": extra.get("iteration_count", stored_iteration),
        "max_iterations": max_iterations or project.max_iterations or settings.max_iterations,
        "demo_mode": mode == "demo",
        "demo_scenario": demo_scenario,
        "status": "running",
        "skip_to": extra.get("skip_to") or "planner",
        "reexecution_target": extra.get("reexecution_target") or "planner",
        "plan_approved": plan_approved,
        "plan": extra.get("plan") or stored_plan or {},
        "retrieved_memory": extra.get("retrieved_memory") or {},
        "phase": extra.get("phase") or phases.RECEIVED,
    }
    if extra.get("coder_result"):
        initial["coder_result"] = extra["coder_result"]
    if extra.get("generated_files"):
        initial["generated_files"] = extra["generated_files"]
    if extra.get("test_results"):
        initial["test_results"] = extra["test_results"]
    if extra.get("review_results"):
        initial["review_results"] = extra["review_results"]
    if extra.get("feedback"):
        initial["feedback"] = extra["feedback"]

    started_event = extra.get("skip_to") != "coder"
    if started_event:
        for name in ("workflow.started", "workflow_started"):
            await event_bus.publish(
                run_id,
                {
                    "event": name,
                    "agent": "system",
                    "status": "RUNNING",
                    "iteration": initial["iteration_count"],
                    "run_id": run_id,
                    "project_id": project.id,
                    "session_id": session_id,
                    "payload": {"demo_mode": mode == "demo", "demo_scenario": demo_scenario, "phase": initial["phase"]},
                    "timestamp": datetime.now(timezone.utc).isoformat(),
                    "demo_mode": mode == "demo",
                    "demo_scenario": demo_scenario,
                    "demo_simulated": bool(demo_scenario),
                },
            )
        episodic_memory.record_event(
            run_id=run_id,
            session_id=session_id,
            project_id=project.id,
            agent="system",
            event="workflow.started",
            status="RUNNING",
        )
    generation_token = None
    provider_token = None
    try:
        if generation:
            generation_token = bind_worker_generation(run_id, generation)
        from app.agents.llm import bind_provider_attempt_scope, reset_provider_attempt_scope
        from app.graph.orchestrator import orchestrator

        logger.info("workflow invoke run_id=%s skip_to=%s plan_approved=%s", run_id, initial.get("skip_to"), initial.get("plan_approved"))
        provider_token = bind_provider_attempt_scope()
        try:
            recursion_limit = max(100, (int(initial.get("max_iterations") or 10) * 8) + 20)
            result = await asyncio.wait_for(
                orchestrator.ainvoke(initial, config={"recursion_limit": recursion_limit}),
                timeout=float(settings.workflow_timeout),
            )
        except TimeoutError:
            request_stop(run_id, "timeout")
            message = "The workflow timed out while waiting for the model provider or a stage to finish. Previously saved files are preserved."
            _seal_terminal(run_id, "timed_out", phases.TIMED_OUT, message)
            episodic_memory.record_event(
                run_id=run_id,
                session_id=session_id,
                project_id=project.id,
                agent="system",
                event="workflow.timed_out",
                status="timed_out",
                payload={"diagnostic": message},
            )
            return
        status = result.get("status") or "completed"
        reason = stop_reason(run_id)
        if status == "awaiting_plan_approval" and reason != "cancel":
            logger.info("workflow paused for plan approval run_id=%s", run_id)
            return
        if reason == "cancel" or result.get("cancelled") or status == "cancelled":
            _seal_terminal(
                run_id,
                "cancelled",
                phases.CANCELLED,
                "The workflow was cancelled. Saved work is preserved.",
            )
            episodic_memory.record_event(
                run_id=run_id,
                session_id=session_id,
                project_id=project.id,
                agent="system",
                event="workflow.cancelled",
                status="cancelled",
                payload={"diagnostic": "Cancelled. No further agents were started."},
            )
            return
        if status in {"timed_out", "interrupted"} or reason == "timeout":
            phase = phases.TIMED_OUT if status != "interrupted" and reason != "interrupted" else phases.INTERRUPTED
            terminal_status = "interrupted" if phase == phases.INTERRUPTED else "timed_out"
            message = str(result.get("last_error") or "The workflow stopped before it could finish. Saved files were kept.")
            _seal_terminal(run_id, terminal_status, phase, message)
            return

        preview = None
        eval_status = (result.get("evaluation_result") or {}).get("status")
        if status == "evaluation_passed" and eval_status == "PASS":
            from app.graph.nodes import persist_run

            persist_run(run_id, phase=phases.STARTING_PREVIEW, status="running")
            await event_bus.publish(
                run_id,
                {
                    "event": "preview.starting",
                    "agent": "system",
                    "status": "RUNNING",
                    "run_id": run_id,
                    "project_id": project.id,
                    "session_id": session_id,
                    "payload": {},
                    "timestamp": datetime.now(timezone.utc).isoformat(),
                    "demo_mode": mode == "demo",
                    "demo_scenario": demo_scenario,
                    "demo_simulated": False,
                },
            )
            try:
                from app.runtime.service import runtime_service

                preview = runtime_service.start(project.id, force=False, run_id=run_id)
            except Exception as exc:  # noqa: BLE001
                logger.warning("preview start failed run_id=%s: %s", run_id, exc)
                preview = {"state": "FAILED", "lifecycle": "FAILED", "health": "unhealthy", "error": str(exc), "demo_simulated": False}

        tests = result.get("test_results") or {}
        review = result.get("review_results") or {}
        evaluation = result.get("evaluation_result") or {}
        coder = result.get("coder_result") or {}
        from app.services.workspace import workspace_service

        on_disk = workspace_service.existing_files(project.id)
        user_req = resolve_user_request(project, session_id=session_id, user_request=user_request, state=result).lower()
        plan_obj = result.get("plan") or {}
        plan_text = str(plan_obj).lower()
        frontend_keywords = (
            "dashboard", "frontend", "web app", "web application", "ui",
            "user interface", "portal", "command center", "fullstack", "full-stack"
        )
        has_frontend_in_files = any(
            str(p).startswith("frontend/") or str(p).endswith((".html", ".tsx", ".jsx"))
            for p in on_disk
        )
        matched_user = [tok for tok in frontend_keywords if re.search(r"\b" + re.escape(tok) + r"\b", user_req)]
        project_type = plan_obj.get("project_type") or ""
        frontend_pages = (plan_obj.get("frontend") or {}).get("pages") or []
        requires_frontend = (
            project_type in ("fullstack", "frontend_only")
            or bool(frontend_pages)
            or bool(matched_user)
            or has_frontend_in_files
        ) and not any(
            re.search(r"\b" + re.escape(tok) + r"\b", user_req)
            for tok in ("backend-only", "backend only", "cli only", "library only", "no frontend", "headless", "rest api only")
        )

        frontend_ok = True
        if requires_frontend:
            frontend_ok = bool(
                preview
                and preview.get("has_frontend")
                and preview.get("frontend_status") == "healthy"
            )

        flags = {
            "plan_approved": True,
            "files_created": bool(on_disk),
            "tests_passed": (
                tests.get("status") == "PASS"
                and bool(tests.get("executed"))
                and tests.get("reached_execution") is not False
                and int(tests.get("tests_run") or 0) > 0
                and int(tests.get("tests_failed") or 0) == 0
                and str(tests.get("failure_class") or "passed") == "passed"
            ),
            "review_passed": review.get("status") == "PASS",
            "evaluation_passed": evaluation.get("status") == "PASS",
            "generation_complete": coder.get("generation_status") != "failed" and not coder.get("missing_required_files"),
            "preview_healthy": bool(preview and preview.get("health") == "healthy"),
            "frontend_healthy": frontend_ok,
        }
        success = all(flags.values())
        if success:
            status = "completed"
            phase = phases.COMPLETED
            demo_label = "RUN SUCCESSFUL"
            preview_event = "preview.healthy"
        else:
            demo_label = None
            if evaluation.get("status") == "PASS" and (not flags["preview_healthy"] or not flags["frontend_healthy"]):
                status = "failed"
                phase = phases.FAILED
                demo_label = "RUN PARTIALLY COMPLETED (FRONTEND UNAVAILABLE)" if not flags["frontend_healthy"] else "RUN PARTIALLY COMPLETED"
                preview_event = "preview.failed"
            elif status in {"evaluation_passed", "completed"}:
                status = "failed" if not success else "completed"
                phase = phases.FAILED if not success else phases.COMPLETED
                preview_event = "preview.failed" if preview else "workflow.completed"
            else:
                phase = phases.FAILED if status == "failed" else phases.CANCELLED if status == "cancelled" else phases.FAILED
                preview_event = "preview.failed" if preview and preview.get("health") != "healthy" else "workflow.completed"

        if preview:
            await event_bus.publish(
                run_id,
                {
                    "event": preview_event,
                    "agent": "system",
                    "status": "COMPLETED" if flags["preview_healthy"] else "FAILED",
                    "run_id": run_id,
                    "project_id": project.id,
                    "session_id": session_id,
                    "payload": {
                        "health": preview.get("health"),
                        "port": preview.get("port"),
                        "error": preview.get("error"),
                        "failure_category": preview.get("failure_category"),
                        "pid": preview.get("pid"),
                    },
                    "timestamp": datetime.now(timezone.utc).isoformat(),
                    "demo_mode": mode == "demo",
                    "demo_scenario": demo_scenario,
                    "demo_simulated": False,
                },
            )

        final = result.get("final_output") or {}
        if preview:
            final = {
                **final,
                "runtime": {
                    k: preview.get(k)
                    for k in ("state", "lifecycle", "port", "pid", "health", "preview_url", "isolation", "error", "failure_category", "app_type", "execution_mode")
                },
            }
        preview_err = None
        if not flags["preview_healthy"]:
            preview_err = (preview or {}).get("error") or (None if not preview else "Application could not be started.")
        elif not flags["frontend_healthy"]:
            preview_err = "The frontend did not become ready or was not generated for this web application."

        final = {
            **final,
            "success": success,
            "success_flags": flags,
            "demo_success": None,
            "result_label": demo_label,
            "preview_error": preview_err,
        }
        if (not flags["preview_healthy"] or not flags["frontend_healthy"]) and evaluation.get("status") == "PASS":
            final["partial"] = True
            final["preview_error"] = preview_err

        recorded_error = str(result.get("last_error") or final.get("last_error") or final.get("stop_reason") or "")
        if not recorded_error and not success and evaluation.get("status") == "FAIL":
            from app.evaluation.feedback import evaluation_failure_text

            recorded_error = evaluation_failure_text(evaluation)
        if not success and final.get("preview_error") and evaluation.get("status") == "PASS":
            recorded_error = recorded_error or str(final["preview_error"])
        _record_finished_run(
            run_id,
            status=status,
            phase=phase,
            final=final,
            preview=preview,
            iteration=int(result.get("iteration_count") or 0),
            error=recorded_error,
            success=success,
        )
        await event_bus.publish(
            run_id,
            {
                "event": "workflow.completed" if status == "completed" else "workflow.failed",
                "agent": "system",
                "status": status.upper() if isinstance(status, str) else "COMPLETED",
                "iteration": result.get("iteration_count"),
                "run_id": run_id,
                "project_id": project.id,
                "session_id": session_id,
                "payload": final,
                "timestamp": datetime.now(timezone.utc).isoformat(),
                "demo_mode": mode == "demo",
                "demo_scenario": demo_scenario,
                "demo_simulated": bool(demo_scenario),
            },
        )
        if status == "completed":
            await event_bus.publish(
                run_id,
                {
                    "event": "workflow_completed",
                    "agent": "system",
                    "status": "COMPLETED",
                    "iteration": result.get("iteration_count"),
                    "run_id": run_id,
                    "project_id": project.id,
                    "session_id": session_id,
                    "payload": final,
                    "timestamp": datetime.now(timezone.utc).isoformat(),
                    "demo_mode": mode == "demo",
                    "demo_scenario": demo_scenario,
                    "demo_simulated": bool(demo_scenario),
                },
            )
        episodic_memory.record_event(
            run_id=run_id,
            session_id=session_id,
            project_id=project.id,
            agent="system",
            event="workflow.completed" if status == "completed" else "workflow.failed",
            status=str(status),
            payload=final,
        )
    except asyncio.CancelledError:
        reason = stop_reason(run_id)
        if reason == "cancel":
            _seal_terminal(run_id, "cancelled", phases.CANCELLED, "The workflow was cancelled. Saved work is preserved.")
        elif reason == "timeout":
            _seal_terminal(run_id, "timed_out", phases.TIMED_OUT, "The workflow timed out. Saved files were kept.")
        else:
            _seal_terminal(
                run_id,
                "interrupted",
                phases.INTERRUPTED,
                "The workflow worker was interrupted. Saved files were kept.",
            )
        raise
    except Exception as exc:  # noqa: BLE001
        logger.exception("workflow failed")
        db = get_db()
        try:
            run = db.get(WorkflowRun, run_id)
            if run and run.status not in phases.TERMINAL_STATUSES:
                run.status = "failed"
                run.phase = phases.FAILED
                run.error_message = str(exc)
                run.completed_at = datetime.now(timezone.utc)
                db.commit()
        finally:
            db.close()
        await event_bus.publish(
            run_id,
            {
                "event": "workflow.failed",
                "agent": "system",
                "status": "FAILED",
                "run_id": run_id,
                "project_id": project.id,
                "session_id": session_id,
                "payload": {"error": "Workflow failed. See developer logs for details."},
                "timestamp": datetime.now(timezone.utc).isoformat(),
                "demo_mode": mode == "demo",
                "demo_scenario": demo_scenario,
                "demo_simulated": bool(demo_scenario),
            },
        )
    finally:
        if provider_token is not None:
            reset_provider_attempt_scope(provider_token)
        if generation_token is not None:
            reset_worker_generation(generation_token)
        reset_execution_mode(mode_token)
        unbind_run(run_id)


def get_session(session_id: str) -> DevSession | None:
    db = get_db()
    try:
        return db.get(DevSession, session_id)
    finally:
        db.close()


def run_plan(run_id: str) -> dict[str, Any] | None:
    run = get_run(run_id)
    if not run:
        return None
    return run.plan


async def approve_plan(run_id: str) -> WorkflowRun:
    run = get_run(run_id)
    if not run:
        raise ValueError("not_found")
    if run.status != "awaiting_plan_approval":
        raise PermissionError("Run is not awaiting plan approval")
    project = get_project(run.project_id)
    session = get_session(run.session_id)
    if not project or not session:
        raise ValueError("not_found")
    snapshot = run.graph_snapshot or {}
    db = get_db()
    try:
        row = db.get(WorkflowRun, run_id)
        if row:
            row.plan_approved = True
            row.phase = phases.PLAN_APPROVED
            row.status = "running"
            db.commit()
    finally:
        db.close()
    from app.graph.nodes import persist_run

    persist_run(run_id, plan_approved=True, phase=phases.PLAN_APPROVED, status="running")
    await event_bus.publish(
        run_id,
        {
            "event": "plan.approved",
            "agent": "system",
            "status": "COMPLETED",
            "run_id": run_id,
            "project_id": run.project_id,
            "session_id": run.session_id,
            "payload": {"phase": phases.PLAN_APPROVED},
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "demo_mode": run.demo_mode,
            "demo_scenario": run.demo_scenario,
            "demo_simulated": bool(run.demo_scenario),
        },
    )
    episodic_memory.record_event(
        run_id=run_id,
        session_id=run.session_id,
        project_id=run.project_id,
        agent="system",
        event="plan.approved",
        status="COMPLETED",
    )
    import asyncio

    asyncio.create_task(
        _execute_run(
            run_id,
            run.session_id,
            project,
            session.user_request,
            run.demo_scenario,
            run.max_iterations,
            execution_mode="real",
            extra_state={
                "skip_to": "coder",
                "plan_approved": True,
                "plan": run.plan or snapshot.get("plan") or {},
                "retrieved_memory": snapshot.get("retrieved_memory") or {},
                "iteration_count": run.iteration_count,
                "phase": phases.PLAN_APPROVED,
            },
        )
    )
    return get_run(run_id)  # type: ignore[return-value]


def reject_plan(run_id: str, reason: str = "") -> WorkflowRun:
    run = get_run(run_id)
    if not run:
        raise ValueError("not_found")
    if run.status != "awaiting_plan_approval":
        raise PermissionError("Run is not awaiting plan approval")
    db = get_db()
    try:
        row = db.get(WorkflowRun, run_id)
        if row:
            row.status = "cancelled"
            row.phase = phases.CANCELLED
            row.error_message = reason or "Plan rejected by user"
            row.completed_at = datetime.now(timezone.utc)
            db.commit()
            db.refresh(row)
            return row
        raise ValueError("not_found")
    finally:
        db.close()


def modify_plan(run_id: str, instructions: str) -> dict[str, Any]:
    run = get_run(run_id)
    if not run:
        raise ValueError("not_found")
    if run.status != "awaiting_plan_approval":
        raise PermissionError("Run is not awaiting plan approval")
    project = get_project(run.project_id)
    session = get_session(run.session_id)
    if not project or not session:
        raise ValueError("not_found")
    from app.agents.planner import PlannerAgent
    from app.graph.nodes import persist_run

    persist_run(run_id, phase=phases.PLANNING, status="awaiting_plan_approval")
    plan = PlannerAgent().run(
        {
            "user_request": session.user_request,
            "project_name": project.name,
            "description": project.description,
            "project_id": project.id,
            "session_id": session.id,
            "requirements": project.requirements,
            "technology_preferences": project.technology_preferences,
            "evaluation_criteria": project.evaluation_criteria,
            "demo_scenario": run.demo_scenario,
            "feedback": {"user_modifications": instructions, "previous_plan": run.plan},
        }
    )
    snapshot = run.graph_snapshot or {}
    snapshot["plan"] = plan
    persist_run(
        run_id,
        plan=plan,
        plan_approved=False,
        phase=phases.AWAITING_PLAN_APPROVAL,
        status="awaiting_plan_approval",
        graph_snapshot=snapshot,
    )
    episodic_memory.record_event(
        run_id=run_id,
        session_id=run.session_id,
        project_id=run.project_id,
        agent="planner",
        event="plan.modified",
        status="COMPLETED",
        payload={"instructions": instructions, "project_goal": plan.get("project_goal")},
    )
    return plan


def agent_execution_stats() -> dict[str, Any]:
    db = get_db()
    try:
        outputs = list(db.scalars(select(AgentOutput).order_by(AgentOutput.id.desc()).limit(400)))
        runs = list(db.scalars(select(WorkflowRun).order_by(WorkflowRun.created_at.desc()).limit(50)))
    finally:
        db.close()
    by_agent: dict[str, list] = {"planner": [], "coder": [], "tester": [], "reviewer": []}
    for row in outputs:
        if row.agent in by_agent:
            by_agent[row.agent].append(row)
    def _planner():
        items = by_agent["planner"]
        last = items[0] if items else None
        approved = sum(1 for r in runs if r.plan_approved)
        awaiting = sum(1 for r in runs if r.status == "awaiting_plan_approval")
        return {
            "last_run": last.run_id if last else None,
            "plans_generated": len(items),
            "approved_runs": approved,
            "awaiting_approval": awaiting,
            "approval_status": "awaiting" if awaiting else ("approved" if approved else "none"),
        }

    def _coder():
        items = by_agent["coder"]
        files = 0
        failures = 0
        for row in items:
            files += len(row.output.get("generated_files") or row.output.get("files_created") or [])
            if row.output.get("wrote_files") is False or row.output.get("errors"):
                failures += 1
        return {"runs": len(items), "files_generated": files, "failures": failures, "last_run": items[0].run_id if items else None}

    def _tester():
        items = by_agent["tester"]
        executed = sum(int((row.output or {}).get("tests_run") or 0) for row in items)
        passed = sum(1 for row in items if (row.output or {}).get("status") == "PASS")
        failed = sum(1 for row in items if (row.output or {}).get("status") == "FAIL")
        return {"runs": len(items), "tests_executed": executed, "pass": passed, "fail": failed, "last_run": items[0].run_id if items else None}

    def _reviewer():
        items = by_agent["reviewer"]
        issues = 0
        for row in items:
            issues += len((row.output or {}).get("issues") or [])
        completed = len(items)
        return {"reviews_completed": completed, "issues_found": issues, "last_run": items[0].run_id if items else None}

    return {"planner": _planner(), "coder": _coder(), "tester": _tester(), "reviewer": _reviewer()}


def resume_target(phase: str, stage: str | None, *, plan_approved: bool, has_plan: bool) -> str:
    """Choose the node a retry continues from.

    An interrupted or timed-out run that already has a plan continues at the
    coder. Sending it back to the planner repeats a completed stage and clears
    the approval.
    """
    target = (stage or "").strip().lower()
    phase_name = (phase or "").upper()
    if not target:
        if "TEST" in phase_name:
            target = "tester"
        elif "REVIEW" in phase_name:
            target = "reviewer"
        elif "EVAL" in phase_name or "FEEDBACK" in phase_name or "CODE" in phase_name or "PREVIEW" in phase_name:
            target = "coder"
        elif plan_approved or has_plan:
            target = "coder"
        else:
            target = "planner"
    if target not in {"planner", "coder", "tester", "reviewer"}:
        return "coder"
    return target


async def retry_failed_stage(run_id: str, stage: str | None = None) -> WorkflowRun:
    from app.services.execution import clear_stop, is_active

    run = get_run(run_id)
    if not run:
        raise ValueError("Run not found")
    if is_active(run_id) or run.status in {"queued", "running", "awaiting_plan_approval"}:
        raise PermissionError("This run is still active. Cancel it before starting another attempt.")
    if int(run.iteration_count or 0) >= int(run.max_iterations or 1):
        raise PermissionError(
            f"Repair iteration {run.iteration_count} of {run.max_iterations} is already at the configured limit. "
            "This run will not start another coder, tester, or evaluation pass. Saved files were kept. "
            "Continue the project if a new run is required."
        )
    if run.status not in phases.RESUMABLE_STATUSES:
        raise PermissionError(
            "Retry and resume are available after a failed, timed out, or interrupted run. "
            "A completed or cancelled run stays closed; continue the project to create a new iteration."
        )
    project = get_project(run.project_id)
    if not project:
        raise ValueError("Project not found")
    phase = (run.phase or "").upper()
    target = resume_target(phase, stage, plan_approved=bool(run.plan_approved), has_plan=bool(run.plan))
    if target not in {"planner", "coder", "tester", "reviewer"}:
        target = "coder"
    extra = {
        "skip_to": target,
        "reexecution_target": target,
        "plan_approved": target != "planner",
        "plan": run.plan or {},
        "iteration_count": run.iteration_count,
        "phase": phases.REEXECUTING,
    }
    request_text = ""
    db = get_db()
    try:
        sess = db.get(DevSession, run.session_id)
        request_text = sess.user_request if sess else (project.requirements or project.name)
        run_row = db.get(WorkflowRun, run_id)
        if run_row:
            if not phases.transition_allowed(run_row.status, "running", explicit_resume=True):
                raise PermissionError("This run cannot return to running.")
            clear_stop(run_id)
            run_row.status = "running"
            run_row.phase = phases.REEXECUTING
            run_row.last_heartbeat_at = datetime.now(timezone.utc)
            run_row.last_progress_at = run_row.last_heartbeat_at
            run_row.cancel_requested = False
            run_row.error_message = ""
            run_row.completed_at = None
            run_row.current_operation = f"Resuming from {target}"
            run_row.latest_diagnostic = (
                f"Explicit retry started from the saved project at repair iteration {run_row.iteration_count} of {run_row.max_iterations}."
            )
            db.commit()
            episodic_memory.record_event(
                run_id=run_id,
                session_id=run.session_id,
                project_id=run.project_id,
                agent="system",
                event="workflow.resumed",
                status="RUNNING",
                iteration=int(run_row.iteration_count or 0),
                payload={
                    "target": target,
                    "iteration_count": int(run_row.iteration_count or 0),
                    "max_iterations": int(run_row.max_iterations or 0),
                },
            )
    finally:
        db.close()
    import asyncio

    asyncio.create_task(
        _execute_run(
            run.id,
            run.session_id,
            project,
            request_text,
            run.demo_scenario or "",
            run.max_iterations,
            extra,
            execution_mode="real",
        )
    )
    return get_run(run_id)  # type: ignore[return-value]
