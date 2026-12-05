from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable

from app.agents.coder import CoderAgent
from app.agents.planner import PlannerAgent, plan_is_complete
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
from app.services.execution import current_worker_generation, stop_reason
from app.services.workspace import workspace_service
from app.utils.security import redact_sensitive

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
    run_id = state.get("run_id") if isinstance(state, dict) else None
    if not run_id:
        return False
    db = get_db()
    try:
        run = db.get(WorkflowRun, run_id)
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


class StageTimeout(TimeoutError):
    def __init__(self, stage: str) -> None:
        self.stage = stage
        super().__init__(f"The {stage} stage timed out before it finished.")


def persist_run(run_id: str, **fields: Any) -> None:
    """Persist a run update.

    Terminal runs stay terminal unless ``allow_resume`` is set by an explicit
    retry or resume. A cancellation request also blocks a later write from
    moving the run back to ``running``.
    """
    allow_resume = bool(fields.pop("allow_resume", False))
    db = get_db()
    try:
        run = db.get(WorkflowRun, run_id)
        if not run:
            return
        expected = current_worker_generation(run_id)
        if expected is not None and int(getattr(run, "worker_generation", 0) or 0) != int(expected):
            logger.info(
                "ignored stale workflow write run_id=%s expected_generation=%s stored_generation=%s",
                run_id,
                expected,
                getattr(run, "worker_generation", 0),
            )
            return
        new_status = fields.get("status")
        if run.status in phases.TERMINAL_STATUSES and not allow_resume:
            return
        if new_status and not phases.transition_allowed(run.status, str(new_status), explicit_resume=allow_resume):
            fields.pop("status", None)
            fields.pop("phase", None)
        elif run.cancel_requested and new_status == "running" and not allow_resume:
            fields.pop("status", None)
            if fields.get("phase") not in {phases.CANCELLING, phases.CANCELLED}:
                fields["phase"] = phases.CANCELLING
        if not fields:
            return
        now = datetime.now(timezone.utc)
        if hasattr(run, "updated_at"):
            run.updated_at = now
        if any(key in fields for key in ("phase", "status", "current_operation", "latest_diagnostic", "error_message")):
            if hasattr(run, "last_progress_at"):
                run.last_progress_at = now
            if hasattr(run, "last_heartbeat_at"):
                run.last_heartbeat_at = now
        for key, value in fields.items():
            if hasattr(run, key):
                setattr(run, key, value)
        if run.status in phases.TERMINAL_STATUSES and run.completed_at is None:
            run.completed_at = now
        db.commit()
    finally:
        db.close()


def _agent_context(state: WorkflowState) -> dict[str, Any]:
    from app.services.execution import stop_requested

    enriched = dict(state)

    def should_stop() -> bool:
        run_id = str(state.get("run_id") or "")
        return bool(run_id and (stop_requested(run_id) or _cancelled(state)))

    enriched["should_stop"] = should_stop
    return enriched


async def run_agent_blocking(state: WorkflowState, stage: str, fn: Callable[..., Any]) -> Any:
    """Run a synchronous agent with a stage deadline and a live heartbeat."""
    from app.config import get_settings

    timeout = int(get_settings().agent_stage_timeout)
    deadline = datetime.now(timezone.utc) + timedelta(seconds=timeout)
    persist_run(
        state["run_id"],
        current_operation=f"Running {stage}",
        timeout_deadline=deadline,
        latest_diagnostic=f"Running {stage}.",
    )
    from app.services.execution import current_worker_generation, touch_run_heartbeat

    identity = None
    generation = current_worker_generation(str(state.get("run_id") or ""))
    if generation is not None:
        identity = (str(state.get("run_id") or ""), generation)
    stop_beat = asyncio.Event()

    async def _beat() -> None:
        while not stop_beat.is_set():
            touch_run_heartbeat(identity)
            try:
                await asyncio.wait_for(stop_beat.wait(), timeout=10)
            except TimeoutError:
                continue

    beater = asyncio.create_task(_beat())
    try:
        return await asyncio.wait_for(asyncio.to_thread(fn, _agent_context(state)), timeout=timeout)
    except asyncio.TimeoutError as exc:
        from app.services.execution import request_stop

        request_stop(str(state.get("run_id") or ""), "timeout")
        persist_run(
            state["run_id"],
            status="timed_out",
            phase=phases.TIMED_OUT,
            error_message=f"The {stage} stage timed out after {timeout} seconds.",
            current_operation=f"{stage} timed out",
            latest_diagnostic=(
                f"The {stage} stage exceeded its {timeout}s deadline. "
                "An in-flight provider request is abandoned when it returns, and no further stage will start."
            ),
        )
        raise StageTimeout(stage) from exc
    finally:
        stop_beat.set()
        beater.cancel()


def _timeout_result(state: WorkflowState, exc: StageTimeout) -> WorkflowState:
    message = redact_sensitive(str(exc))
    return {
        **state,
        "last_error": message,
        "status": "timed_out",
        "phase": phases.TIMED_OUT,
        "cancelled": False,
    }


async def retrieve_memory_node(state: WorkflowState) -> WorkflowState:
    if state.get("status") in {"failed", "timed_out", "interrupted"}:
        return state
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
        plan = await run_agent_blocking(state, "planner", planner_agent.run)
        if not plan_is_complete(plan):
            raise RuntimeError("Planner did not return a complete plan. Coding was not started.")
        _save_output(state["run_id"], "planner", state.get("iteration_count", 0), plan)
        persist_run(state["run_id"], plan=plan, phase=phases.PLANNING)
        payload = {"project_goal": plan.get("project_goal"), "demo_simulated": plan.get("demo_simulated"), "apis": plan.get("apis"), "files": plan.get("files")}
        await emit(state, "planner.completed", "planner", payload=payload, status="COMPLETED")
        await emit(state, "planner_completed", "planner", payload=payload, status="COMPLETED")
        return {**state, "plan": plan, "last_error": "", "phase": phases.PLANNING}
    except StageTimeout as exc:
        await emit(state, "planner.timed_out", "planner", payload={"error": str(exc)}, status="FAILED")
        return _timeout_result(state, exc)
    except Exception as exc:  # noqa: BLE001
        if stop_reason(str(state.get("run_id") or "")) == "cancel" or _cancelled(state):
            message = "The workflow was cancelled. Saved files were kept."
            persist_run(
                state["run_id"],
                status="cancelled",
                phase=phases.CANCELLED,
                error_message=message,
                current_operation="Cancelled",
                latest_diagnostic=message,
            )
            return {**state, "cancelled": True, "status": "cancelled", "phase": phases.CANCELLED, "last_error": message}
        message = redact_sensitive(str(exc))
        diagnostic = exc.usage if isinstance(getattr(exc, "usage", None), dict) else {}
        safe_diagnostic = {
            key: value
            for key, value in diagnostic.items()
            if key in {
                "exception_type",
                "cause_type",
                "http_status",
                "transient",
                "retry_attempted",
                "connection_detail",
                "stage",
                "attempt",
                "provider",
                "model",
                "output_budget",
                "finish_reason",
                "completion_tokens",
                "reasoning_effort",
                "safe_message",
            }
        }
        log_event(
            logger,
            "planner.failed",
            run_id=state.get("run_id"),
            project_id=state.get("project_id"),
            agent="planner",
            status="FAILED",
            exception_type=str(safe_diagnostic.get("exception_type") or type(exc).__name__),
            cause_type=safe_diagnostic.get("cause_type") or "",
            http_status=safe_diagnostic.get("http_status"),
            transient=safe_diagnostic.get("transient"),
            retry_attempted=safe_diagnostic.get("retry_attempted"),
            connection_detail=safe_diagnostic.get("connection_detail") or "",
            stage=safe_diagnostic.get("stage") or "planner",
            attempt=safe_diagnostic.get("attempt"),
            provider=safe_diagnostic.get("provider") or "",
            model=safe_diagnostic.get("model") or "",
        )
        persist_run(
            state["run_id"],
            phase=phases.FAILED,
            status="failed",
            error_message=message,
            current_operation="Planner failed",
            latest_diagnostic=message,
        )
        await emit(state, "planner.failed", "planner", payload={"error": message, "diagnostics": safe_diagnostic}, status="FAILED")
        return {**state, "last_error": f"Planner failed: {message}", "status": "failed", "phase": phases.FAILED}


def _stopped(state: WorkflowState) -> WorkflowState | None:
    if state.get("status") in {"failed", "timed_out", "cancelled", "interrupted"}:
        return state
    if _cancelled(state):
        persist_run(
            state["run_id"],
            status="cancelled",
            phase=phases.CANCELLED,
            current_operation="Cancelled",
            latest_diagnostic="Cancellation completed before the next agent started. Saved files were kept.",
        )
        return {**state, "cancelled": True, "status": "cancelled", "phase": phases.CANCELLED}
    return None


async def coder_node(state: WorkflowState) -> WorkflowState:
    stopped = _stopped(state)
    if stopped is not None:
        return stopped
    persist_run(state["run_id"], phase=phases.CODING, status="running", current_operation="Running coder")
    await emit(state, "coder.started", "coder", status="RUNNING")
    await emit(state, "coder_started", "coder", status="RUNNING")
    try:
        result = await run_agent_blocking(state, "coder", coder_agent.run)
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
            "syntax_errors": result.get("syntax_errors"),
            "repair_attempts": result.get("repair_attempts"),
            "generation_status": result.get("generation_status"),
            "generation_mode": result.get("generation_mode"),
            "diagnostics": result.get("diagnostics"),
            "worker_summary": result.get("worker_summary"),
            "task_manifest": result.get("task_manifest"),
            "demo_simulated": result.get("demo_simulated"),
        }
        ok = result.get("generation_status") == "ok"
        log_event(
            logger,
            "coder.finished",
            run_id=state.get("run_id"),
            project_id=state.get("project_id"),
            agent="coder",
            status="COMPLETED" if ok else "FAILED",
            generation_mode=result.get("generation_mode"),
            generation_status=result.get("generation_status"),
            diagnostics=result.get("diagnostics") or {},
        )
        stopped = bool(result.get("stopped") or _cancelled(state))
        if stopped:
            persist_run(
                state["run_id"],
                phase=phases.CANCELLED,
                status="cancelled",
                error_message="The workflow was cancelled. Saved files were kept.",
                current_operation="Cancelled",
                latest_diagnostic="Cancellation completed. No further files or agents were started.",
            )
            await emit(state, "coder.cancelled", "coder", payload=payload, status="CANCELLED")
            return {
                **state,
                "coder_result": result,
                "generated_files": result.get("generated_files") or [],
                "cancelled": True,
                "status": "cancelled",
                "phase": phases.CANCELLED,
            }
        await emit(state, "coder.completed", "coder", payload=payload, status="COMPLETED" if ok else "FAILED")
        await emit(state, "coder_completed", "coder", payload=payload, status="COMPLETED" if ok else "FAILED")
        if not ok:
            await emit(state, "coder.failed", "coder", payload=payload, status="FAILED")
        if ok:
            # Progressive Live Preview: Start preview early (~4 min target) so user can interact during background testing
            preview_meta: dict[str, Any] = {}
            try:
                from app.runtime.service import runtime_service
                from app.services.database_manager import database_manager
                from app.services.dependency_manager import dependency_manager
                from app.services.workspace import workspace_service

                proj_dir = workspace_service.project_dir(state["project_id"])
                if proj_dir.is_dir():
                    dependency_manager.ensure_project_dependencies(proj_dir)
                    database_manager.initialize_project_database(proj_dir)
                    preview_res = runtime_service.start(state["project_id"], force=False, run_id=state["run_id"])
                    if isinstance(preview_res, dict) and preview_res.get("port"):
                        preview_url = preview_res.get("preview_url") or preview_res.get("url") or f"http://127.0.0.1:{preview_res.get('port')}"
                        preview_meta = {
                            "preview_url": preview_url,
                            "preview_port": preview_res.get("port"),
                            "preview_status": "ready",
                        }
                        await emit(
                            state,
                            "preview.available",
                            "system",
                            payload={"url": preview_url, "port": preview_res.get("port"), "progressive": True},
                            status="COMPLETED",
                        )
            except Exception as exc:
                logger.warning("Progressive preview start encountered non-fatal error: %s", exc)

            persist_run(state["run_id"], phase=phases.CODE_GENERATED, status="running")
            return {
                **state,
                "coder_result": result,
                "generated_files": result.get("generated_files") or [],
                "phase": phases.CODE_GENERATED,
                **preview_meta,
            }
        message = "; ".join(str(item) for item in (result.get("errors") or ["Coder did not finish the required files."]))
        full = f"Coder failed: {redact_sensitive(message)}"
        persist_run(
            state["run_id"],
            phase=phases.FAILED,
            status="failed",
            error_message=full,
            current_operation="Coder failed",
            latest_diagnostic=full,
        )
        return {
            **state,
            "coder_result": result,
            "generated_files": result.get("generated_files") or [],
            "last_error": f"Coder failed: {redact_sensitive(message)}",
            "status": "failed",
            "phase": phases.FAILED,
        }
    except StageTimeout as exc:
        preserved = workspace_service.existing_files(state["project_id"])
        await emit(
            state,
            "coder.timed_out",
            "coder",
            payload={"error": str(exc), "files_on_disk": preserved},
            status="FAILED",
        )
        return _timeout_result(state, exc)
    except Exception as exc:  # noqa: BLE001
        import traceback
        tb = traceback.format_exc()
        failing_file = ""
        failing_line = 0
        if exc.__traceback__:
            tb_frames = traceback.extract_tb(exc.__traceback__)
            if tb_frames:
                last_frame = tb_frames[-1]
                failing_file = last_frame.filename
                failing_line = last_frame.lineno
        err_type = type(exc).__name__
        message = redact_sensitive(str(exc))
        file_loc = f" in {Path(failing_file).name}:{failing_line}" if failing_file else ""
        detail = f"{err_type}: {message}{file_loc}"
        full_error = f"{detail}\n{tb}"
        diagnostic = getattr(exc, "usage", None) if isinstance(exc, BaseException) else None
        diag_payload = dict(diagnostic) if isinstance(diagnostic, dict) else {}
        diag_payload["error_type"] = err_type
        diag_payload["message"] = message
        diag_payload["traceback"] = tb
        diag_payload["failing_file"] = failing_file
        diag_payload["failing_line"] = failing_line
        await emit(
            state,
            "coder.failed",
            "coder",
            payload={"error": detail, "diagnostics": diag_payload, "traceback": tb, "failing_file": failing_file, "failing_line": failing_line},
            status="FAILED",
        )
        log_event(
            logger,
            "coder.failed",
            run_id=state.get("run_id"),
            project_id=state.get("project_id"),
            agent="coder",
            status="FAILED",
            exception_type=err_type,
            error=detail,
            diagnostics=diag_payload,
        )
        errs = list(state.get("errors") or [])
        errs.append(f"Coder failed: {detail}")
        persist_run(state["run_id"], phase=phases.FAILED, status="failed", error_message=f"Coder failed: {detail}", current_operation="Coder failed", latest_diagnostic=full_error)
        return {
            **state,
            "last_error": f"Coder failed: {detail}",
            "errors": errs,
            "latest_diagnostic": diag_payload,
            "status": "failed",
            "phase": phases.FAILED,
        }


async def tester_node(state: WorkflowState) -> WorkflowState:
    stopped = _stopped(state)
    if stopped is not None:
        return stopped
    persist_run(state["run_id"], phase=phases.TESTING, status="running")
    await emit(state, "tester.started", "tester", status="RUNNING")
    await emit(state, "tester_started", "tester", status="RUNNING")
    await emit(state, "test.started", "tester", status="RUNNING")
    try:
        result = await run_agent_blocking(state, "tester", tester_agent.run)
        _save_output(state["run_id"], "tester", state.get("iteration_count", 0), result)
        persist_run(state["run_id"], phase=phases.TESTED)
        payload = {
            "status": result.get("status"),
            "tests_run": result.get("tests_run"),
            "tests_passed": result.get("tests_passed"),
            "tests_failed": result.get("tests_failed"),
            "executed": result.get("executed"),
            "reached_execution": result.get("reached_execution"),
            "failure_class": result.get("failure_class"),
            "errors": result.get("errors"),
        }
        st = "COMPLETED" if result.get("status") == "PASS" else "FAILED"
        await emit(state, "test.completed", "tester", payload=payload, status=st)
        await emit(state, "test_completed", "tester", payload=payload, status=st)
        if result.get("status") != "PASS":
            await emit(state, "tester.failed", "tester", payload=payload, status="FAILED")
            await emit(state, "test.failed", "tester", payload=payload, status="FAILED")
        return {**state, "test_results": result, "phase": phases.TESTED}
    except StageTimeout as exc:
        await emit(state, "tester.timed_out", "tester", payload={"error": str(exc)}, status="FAILED")
        return _timeout_result(state, exc)
    except Exception as exc:  # noqa: BLE001
        message = redact_sensitive(str(exc))
        await emit(state, "tester.failed", "tester", payload={"error": message}, status="FAILED")
        persist_run(state["run_id"], phase=phases.FAILED, status="failed", error_message=message)
        return {**state, "last_error": f"Tester failed: {message}", "status": "failed", "phase": phases.FAILED}


async def reviewer_node(state: WorkflowState) -> WorkflowState:
    stopped = _stopped(state)
    if stopped is not None:
        return stopped
    persist_run(state["run_id"], phase=phases.REVIEWING, status="running")
    await emit(state, "reviewer.started", "reviewer", status="RUNNING")
    await emit(state, "review_started", "reviewer", status="RUNNING")
    try:
        result = await run_agent_blocking(state, "reviewer", reviewer_agent.run)
        _save_output(state["run_id"], "reviewer", state.get("iteration_count", 0), result)
        persist_run(state["run_id"], phase=phases.REVIEWED)
        payload = {"status": result.get("status"), "issues": result.get("issues")}
        st = "COMPLETED" if result.get("status") == "PASS" else "FAILED"
        await emit(state, "reviewer.completed", "reviewer", payload=payload, status=st)
        await emit(state, "review_completed", "reviewer", payload=payload, status=st)
        if result.get("status") != "PASS":
            await emit(state, "reviewer.failed", "reviewer", payload=payload, status="FAILED")
            await emit(state, "review.failed", "reviewer", payload=payload, status="FAILED")
        return {**state, "review_results": result, "phase": phases.REVIEWED}
    except StageTimeout as exc:
        await emit(state, "reviewer.timed_out", "reviewer", payload={"error": str(exc)}, status="FAILED")
        return _timeout_result(state, exc)
    except Exception as exc:  # noqa: BLE001
        message = redact_sensitive(str(exc))
        await emit(state, "reviewer.failed", "reviewer", payload={"error": message}, status="FAILED")
        persist_run(state["run_id"], phase=phases.FAILED, status="failed", error_message=message)
        return {**state, "last_error": f"Reviewer failed: {message}", "status": "failed", "phase": phases.FAILED}


async def evaluation_node(state: WorkflowState) -> WorkflowState:
    stopped = _stopped(state)
    if stopped is not None:
        return stopped
    limit = int(state.get("max_iterations") or 3)
    current = int(state.get("iteration_count") or 0)
    if current >= limit:
        message = (
            f"Repair iteration {current} of {limit} is already at the configured limit. "
            "Evaluation was not started again. Saved files were kept."
        )
        persist_run(
            state["run_id"],
            status="failed",
            phase=phases.FAILED,
            current_operation="Repair limit reached",
            error_message=message,
            latest_diagnostic=message,
        )
        await emit(state, "evaluation.failed", "evaluation", payload={"error": message, "iteration_count": current}, status="FAIL")
        return {**state, "status": "failed", "phase": phases.FAILED, "last_error": message, "iteration_count": current}
    persist_run(state["run_id"], phase=phases.EVALUATING, status="running")
    await emit(state, "evaluation.started", "evaluation", status="RUNNING")
    await emit(state, "evaluation_started", "evaluation", status="RUNNING")
    iteration = current + 1
    on_disk = workspace_service.existing_files(state["project_id"])
    ctx = {
        "user_request": state.get("user_request"),
        "plan": state.get("plan"),
        "generated_files": on_disk or state.get("generated_files"),
        "workspace": str(workspace_service.project_dir(state["project_id"])),
        "test_results": state.get("test_results"),
        "review_results": state.get("review_results"),
        "generation_status": (state.get("coder_result") or {}).get("generation_status"),
        "missing_required_files": (state.get("coder_result") or {}).get("missing_required_files") or [],
        "demo_scenario": state.get("demo_scenario") or "",
        "iteration_count": state.get("iteration_count") or 0,
    }
    try:
        result = await run_agent_blocking(state, "evaluation", lambda _context: evaluation_harness.run(ctx))
    except StageTimeout as exc:
        await emit(state, "evaluation.timed_out", "evaluation", payload={"error": str(exc)}, status="FAILED")
        return _timeout_result(state, exc)
    except Exception as exc:  # noqa: BLE001
        message = redact_sensitive(str(exc))
        await emit(state, "evaluation.failed", "evaluation", payload={"error": message}, status="FAILED")
        persist_run(
            state["run_id"],
            phase=phases.EVALUATION_FAILED,
            status="failed",
            error_message=f"Evaluation failed: {message}",
            current_operation="Evaluation failed",
            latest_diagnostic=f"Evaluation failed: {message}",
        )
        return {**state, "last_error": f"Evaluation failed: {message}", "status": "failed", "phase": phases.EVALUATION_FAILED}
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
    from app.evaluation.feedback import evaluation_failure_text

    if result["status"] == "PASS":
        persist_run(state["run_id"], phase=phases.EVALUATION_PASSED, current_operation="Evaluation passed", error_message="")
        await emit(state, "evaluation.passed", "evaluation", payload={"status": "PASS", "failures": result.get("failures")}, status="PASS")
        phase = phases.EVALUATION_PASSED
        failure_text = ""
    else:
        failure_text = evaluation_failure_text(result)
        persist_run(
            state["run_id"],
            phase=phases.EVALUATION_FAILED,
            current_operation="Evaluation failed",
            error_message=failure_text,
            latest_diagnostic=failure_text,
        )
        await emit(state, "evaluation.failed", "evaluation", payload={"status": "FAIL", "failures": result.get("failures")}, status="FAIL")
        phase = phases.EVALUATION_FAILED
    next_state = {**state, "evaluation_result": result, "iteration_count": iteration, "phase": phase}
    if failure_text:
        next_state["last_error"] = failure_text
    return next_state


async def feedback_node(state: WorkflowState) -> WorkflowState:
    evaluation = state.get("evaluation_result") or {}
    fb = build_feedback(
        evaluation,
        state.get("test_results"),
        state.get("review_results"),
        demo_scenario=str(state.get("demo_scenario") or ""),
    )
    signature = _failure_signature(state, fb)
    previous = str(state.get("last_failure_signature") or "")
    identical = int(state.get("identical_failure_count") or 0)
    identical = identical + 1 if signature and signature == previous else 1
    from app.evaluation.feedback import evaluation_can_repair, evaluation_failure_text

    message = evaluation_failure_text(state.get("evaluation_result"))

    # Strategy Escalation:
    # If a failure occurred or repeated, execute deterministic platform repairs once per unique signature
    escalated_changes: list[str] = []
    attempted_escalations = list(state.get("attempted_escalations") or [])
    if identical >= 1 and signature not in attempted_escalations:
        attempted_escalations.append(signature)
        from app.services.precheck import apply_static_import_repairs
        from app.services.database_manager import database_manager
        from app.services.workspace import workspace_service

        proj_dir = workspace_service.project_dir(state["project_id"])
        if proj_dir.is_dir():
            repairs = apply_static_import_repairs(proj_dir)
            changed_files = list(repairs.get("changed") or [])
            escalated_changes.extend(changed_files)
            db_res = database_manager.initialize_project_database(proj_dir)
            if changed_files and db_res.get("ok"):
                escalated_changes.append("database.db")

            if escalated_changes:
                identical = 0
                fb["reexecution_target"] = "tester"
                fb["summary"] = f"Deterministic repairs applied: {', '.join(escalated_changes[:4])}"
                try:
                    from app.runtime.service import runtime_service
                    runtime_service.restart(state["project_id"])
                except Exception:
                    pass
            else:
                fb["reexecution_target"] = "coder"

    repeated = identical >= 2
    actionable = evaluation_can_repair(state.get("evaluation_result")) and bool(fb.get("details") or fb.get("summary"))
    if repeated or not actionable:
        reason = message or "Evaluation failed without an actionable repair."
        if repeated:
            reason = f"Stopped after the same failure repeated. {reason}"[:2000]
        persist_run(
            state["run_id"],
            status="failed",
            phase=phases.FAILED,
            current_operation="Evaluation failed",
            error_message=reason,
            latest_diagnostic=reason,
        )
        await emit(state, "feedback.created", "evaluation", payload=fb, status="COMPLETED")
        await emit(state, "feedback_generated", "evaluation", payload=fb, status="COMPLETED")
        return {
            **state,
            "feedback": fb,
            "status": "failed",
            "phase": phases.FAILED,
            "last_error": reason,
            "last_failure_signature": signature,
            "identical_failure_count": identical,
        }
    persist_run(
        state["run_id"],
        phase=phases.FEEDBACK_GENERATED,
        current_operation=f"Repairing via {fb['reexecution_target']}",
        latest_diagnostic=message or str(fb.get("summary") or "Evaluation failed"),
    )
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
    history = list(state.get("repair_history") or [])
    history.append(
        {
            "iteration": int(state.get("iteration_count") or 1),
            "target": fb["reexecution_target"],
            "failure_class": fb.get("failure_class"),
            "summary": fb.get("summary"),
            "affected_files": list(fb.get("affected_files") or []),
        }
    )
    return {
        **state,
        "feedback": fb,
        "reexecution_target": fb["reexecution_target"],
        "skip_to": fb["reexecution_target"],
        "phase": phases.REEXECUTING,
        "last_failure_signature": signature,
        "identical_failure_count": identical,
        "attempted_escalations": attempted_escalations,
        "repair_history": history,
    }


def _failure_signature(state: WorkflowState, feedback: dict[str, Any]) -> str:
    import hashlib

    tests = state.get("test_results") or {}
    coder = state.get("coder_result") or {}
    parts = [
        str(tests.get("failure_class") or ""),
        str(feedback.get("reason") or ""),
        str(feedback.get("summary") or ""),
        *[str(item) for item in (coder.get("syntax_errors") or [])],
        *[str(item) for item in (tests.get("errors") or [])],
    ]
    raw = "|".join(parts)[:2000]
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


async def await_approval_node(state: WorkflowState) -> WorkflowState:
    plan = state.get("plan") or {}
    snapshot = {
        "user_request": state.get("user_request"),
        "project_name": state.get("project_name"),
        "description": state.get("description"),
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
        current_operation="Waiting for plan approval",
        latest_diagnostic="The planner paused for approval. Coding has not started.",
        timeout_deadline=None,
    )
    payload = {"plan": plan, "phase": phases.AWAITING_PLAN_APPROVAL}
    await emit(state, "plan.awaiting_approval", "planner", payload=payload, status="WAITING")
    return {**state, "status": "awaiting_plan_approval", "phase": phases.AWAITING_PLAN_APPROVAL, "plan_approved": False}
