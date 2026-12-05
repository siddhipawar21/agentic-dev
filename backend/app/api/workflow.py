import asyncio
import json
from datetime import timezone

from fastapi import APIRouter, HTTPException, Request
from sse_starlette.sse import EventSourceResponse

from app.models.db import utcnow
from app.models.schemas import AgentEventOut, PlanModifyRequest, PlanRejectRequest, PlanRequest, WorkflowRunOut, WorkflowRunRequest
from app.services.events import event_bus
from app.auth.access import actor_id, owned_project, owned_run
from app.services.workflow import (
    agent_execution_stats,
    approve_plan,
    get_run,
    list_runs,
    list_runs_for_project,
    modify_plan,
    reject_plan,
    request_cancel,
    retry_failed_stage,
    run_events,
    run_outputs,
    start_workflow,
)

router = APIRouter(tags=["workflow"])


def _cancellation_state(run) -> str:
    if getattr(run, "phase", "") == "CANCELLING":
        return "in_progress"
    if run.status == "cancelled":
        return "cancelled"
    if run.cancel_requested:
        return "requested"
    if run.status in {"completed", "failed", "timed_out", "interrupted"}:
        return "not_supported"
    return "idle"


def _as_utc(value):
    if value is None:
        return None
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _run_out(r) -> WorkflowRunOut:
    from app.services.execution import is_active

    return WorkflowRunOut(
        id=r.id,
        project_id=r.project_id,
        session_id=r.session_id,
        status=r.status,
        phase=getattr(r, "phase", None) or "RECEIVED",
        plan=getattr(r, "plan", None),
        plan_approved=bool(getattr(r, "plan_approved", False)),
        demo_mode=r.demo_mode,
        demo_scenario=getattr(r, "demo_scenario", "") or "",
        iteration_count=r.iteration_count,
        max_iterations=r.max_iterations,
        error_message=r.error_message or "",
        final_output=r.final_output,
        preview=getattr(r, "preview", None),
        started_at=_as_utc(r.started_at),
        completed_at=_as_utc(r.completed_at),
        created_at=_as_utc(r.created_at) or utcnow(),
        cancel_requested=bool(getattr(r, "cancel_requested", False)),
        current_operation=getattr(r, "current_operation", "") or "",
        latest_diagnostic=getattr(r, "latest_diagnostic", "") or "",
        last_progress_at=_as_utc(getattr(r, "last_progress_at", None)),
        last_heartbeat_at=_as_utc(getattr(r, "last_heartbeat_at", None)),
        timeout_deadline=_as_utc(getattr(r, "timeout_deadline", None)),
        updated_at=_as_utc(getattr(r, "updated_at", None)),
        stage_attempt=int(getattr(r, "stage_attempt", 0) or 0),
        worker_generation=int(getattr(r, "worker_generation", 0) or 0),
        worker_active=bool(is_active(r.id)),
    )


@router.post("/api/workflow/plan")
def post_plan(request: Request, body: PlanRequest) -> dict:
    from app.agents.planner import PlannerAgent
    from app.config import get_settings

    project = owned_project(request, body.project_id)
    user_request = (body.user_request or project.requirements or project.description or project.name).strip()
    if not get_settings().provider_ready:
        raise HTTPException(400, "The model provider has no API key. The plan was not simulated.")
    plan = PlannerAgent().run(
        {
            "user_request": user_request,
            "project_name": project.name,
            "description": project.description,
            "project_id": project.id,
            "session_id": "",
            "requirements": project.requirements,
            "technology_preferences": project.technology_preferences,
            "evaluation_criteria": project.evaluation_criteria,
        }
    )
    return {
        "plan": plan,
        "provider": plan.get("llm_provider") or get_settings().llm_provider,
        "model": plan.get("llm_model") or (plan.get("usage") or {}).get("model") or get_settings().model_name,
        "identity": ["PLAN", "EXECUTE", "VERIFY", "IMPROVE", "PREVIEW"],
        "note": "This endpoint previews a plan without a workflow run. Use POST /api/workflow/run for the approval gate.",
    }


@router.get("/api/projects/{project_id}/runs", response_model=list[WorkflowRunOut])
def project_runs(request: Request, project_id: str) -> list[WorkflowRunOut]:
    owned_project(request, project_id)
    return [_run_out(r) for r in list_runs_for_project(project_id)]


@router.post("/api/workflow/run", response_model=WorkflowRunOut)
async def post_run(request: Request, body: WorkflowRunRequest) -> WorkflowRunOut:
    project = owned_project(request, body.project_id)
    try:
        run = await start_workflow(
            project,
            body.user_request,
            body.max_iterations,
        )
    except PermissionError as exc:
        raise HTTPException(409, str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    return _run_out(run)


@router.get("/api/workflow", response_model=list[WorkflowRunOut])
def get_runs(request: Request) -> list[WorkflowRunOut]:
    return [_run_out(r) for r in list_runs(actor_id(request))]


@router.get("/api/workflow/{run_id}", response_model=WorkflowRunOut)
def get_one_run(request: Request, run_id: str) -> WorkflowRunOut:
    return _run_out(owned_run(request, run_id))


@router.get("/api/workflow/{run_id}/status")
def get_status(request: Request, run_id: str) -> dict:
    from app.services.execution import is_active

    run = owned_run(request, run_id)
    return {
        "run_id": run.id,
        "status": run.status,
        "phase": getattr(run, "phase", None),
        "plan_approved": bool(getattr(run, "plan_approved", False)),
        "iteration_count": run.iteration_count,
        "max_iterations": run.max_iterations,
        "demo_mode": run.demo_mode,
        "demo_scenario": getattr(run, "demo_scenario", "") or "",
        "error_message": run.error_message,
        "success": (run.final_output or {}).get("success") if run.final_output else None,
        "cancel_requested": bool(run.cancel_requested),
        "current_operation": run.current_operation or "",
        "latest_diagnostic": run.latest_diagnostic or "",
        "last_progress_at": run.last_progress_at.isoformat() if run.last_progress_at else None,
        "last_heartbeat_at": run.last_heartbeat_at.isoformat() if getattr(run, "last_heartbeat_at", None) else None,
        "timeout_deadline": run.timeout_deadline.isoformat() if getattr(run, "timeout_deadline", None) else None,
        "started_at": run.started_at.isoformat() if run.started_at else None,
        "stage_attempt": int(run.stage_attempt or 0),
        "worker_generation": int(getattr(run, "worker_generation", 0) or 0),
        "worker_active": bool(is_active(run.id)),
        "cancellation_state": _cancellation_state(run),
    }


@router.get("/api/workflow/{run_id}/plan")
def get_plan(request: Request, run_id: str) -> dict:
    run = owned_run(request, run_id)
    return {
        "run_id": run.id,
        "project_id": run.project_id,
        "status": run.status,
        "phase": run.phase,
        "plan_approved": bool(run.plan_approved),
        "plan": run.plan or {},
    }


@router.post("/api/workflow/{run_id}/plan/approve", response_model=WorkflowRunOut)
async def post_approve(request: Request, run_id: str) -> WorkflowRunOut:
    owned_run(request, run_id)
    try:
        run = await approve_plan(run_id)
    except ValueError:
        raise HTTPException(404, "Run not found") from None
    except PermissionError as exc:
        raise HTTPException(409, str(exc)) from exc
    return _run_out(run)


@router.post("/api/workflow/{run_id}/plan/reject", response_model=WorkflowRunOut)
def post_reject(request: Request, run_id: str, body: PlanRejectRequest | None = None) -> WorkflowRunOut:
    owned_run(request, run_id)
    try:
        run = reject_plan(run_id, (body.reason if body else "") or "")
    except ValueError:
        raise HTTPException(404, "Run not found") from None
    except PermissionError as exc:
        raise HTTPException(409, str(exc)) from exc
    return _run_out(run)


@router.post("/api/workflow/{run_id}/plan/modify")
def post_modify(request: Request, run_id: str, body: PlanModifyRequest) -> dict:
    owned_run(request, run_id)
    try:
        plan = modify_plan(run_id, body.instructions)
    except ValueError:
        raise HTTPException(404, "Run not found") from None
    except PermissionError as exc:
        raise HTTPException(409, str(exc)) from exc
    run = get_run(run_id)
    return {
        "run_id": run_id,
        "status": run.status if run else "awaiting_plan_approval",
        "phase": run.phase if run else "AWAITING_PLAN_APPROVAL",
        "plan_approved": False,
        "plan": plan,
    }


@router.get("/api/workflow/{run_id}/events", response_model=list[AgentEventOut])
def get_events(request: Request, run_id: str, limit: int = 200, offset: int = 0) -> list[AgentEventOut]:
    owned_run(request, run_id)
    limit = min(max(limit, 1), 200)
    offset = max(offset, 0)
    return [
        AgentEventOut(
            id=e.id,
            run_id=e.run_id,
            session_id=e.session_id,
            project_id=e.project_id,
            agent=e.agent,
            event=e.event,
            status=e.status,
            iteration=e.iteration,
            payload=e.payload,
            timestamp=e.timestamp,
        )
        for e in run_events(run_id, limit=limit, offset=offset)
    ]


@router.get("/api/workflow/{run_id}/outputs")
def get_outputs(request: Request, run_id: str) -> dict:
    from app.agents.coder_coordinator import load_persisted_task_state

    run = owned_run(request, run_id)
    coder_state = load_persisted_task_state(run.project_id)
    return {
        "outputs": [
            {"agent": o.agent, "iteration": o.iteration, "output": o.output, "created_at": o.created_at.isoformat()}
            for o in run_outputs(run_id)
        ],
        "coder_worker_summary": coder_state.get("summary") if isinstance(coder_state, dict) else None,
    }


@router.get("/api/workflow/{run_id}/files")
def get_files(request: Request, run_id: str) -> dict:
    from app.services.workspace import workspace_service

    run = owned_run(request, run_id)
    return {"project_id": run.project_id, "files": workspace_service.list_files(run.project_id) if hasattr(workspace_service, "list_files") else [{"path": p, "type": "file"} for p in workspace_service.existing_files(run.project_id)]}


@router.get("/api/workflow/{run_id}/logs")
def get_logs(request: Request, run_id: str) -> dict:
    from app.runtime.service import runtime_service

    run = owned_run(request, run_id)
    events = [
        {"event": e.event, "agent": e.agent, "status": e.status, "timestamp": e.timestamp.isoformat(), "payload": e.payload}
        for e in run_events(run_id, limit=200)
    ]
    return {"run_id": run_id, "events": events, "runtime": runtime_service.logs(run.project_id)}


def _preview_payload(run) -> dict:
    from app.runtime.service import runtime_service

    status = runtime_service.status(run.project_id)
    return {
        "run_id": run.id,
        "project_id": run.project_id,
        "phase": run.phase,
        "workflow_status": run.status,
        **status,
    }


@router.get("/api/workflow/{run_id}/preview")
def get_preview(request: Request, run_id: str) -> dict:
    run = owned_run(request, run_id)
    return _preview_payload(run)


@router.get("/api/workflow/{run_id}/preview/status")
def get_preview_status(request: Request, run_id: str) -> dict:
    return get_preview(request, run_id)


@router.post("/api/workflow/{run_id}/preview/start")
def preview_start(request: Request, run_id: str) -> dict:
    from app.runtime.service import runtime_service

    run = owned_run(request, run_id)
    try:
        runtime_service.start(run.project_id, force=False, run_id=run.id)
    except FileNotFoundError as exc:
        raise HTTPException(404, str(exc)) from exc
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(400, str(exc)) from exc
    return _preview_payload(get_run(run_id))


@router.post("/api/workflow/{run_id}/preview/restart")
def preview_restart(request: Request, run_id: str) -> dict:
    from app.runtime.service import runtime_service

    run = owned_run(request, run_id)
    runtime_service.restart(run.project_id)
    return _preview_payload(get_run(run_id))


@router.post("/api/workflow/{run_id}/preview/stop")
def preview_stop(request: Request, run_id: str) -> dict:
    from app.runtime.service import runtime_service

    run = owned_run(request, run_id)
    runtime_service.stop(run.project_id)
    return _preview_payload(get_run(run_id))


@router.get("/api/workflow/{run_id}/diagnose")
def diagnose(request: Request, run_id: str) -> dict:
    from app.services.diagnosis import diagnose_run

    owned_run(request, run_id)
    payload = diagnose_run(run_id)
    if not payload.get("available"):
        raise HTTPException(404, payload.get("detail") or "Run not found")
    return payload


@router.post("/api/workflow/{run_id}/retry")
async def retry(request: Request, run_id: str, body: dict | None = None) -> WorkflowRunOut:
    owned_run(request, run_id)
    stage = (body or {}).get("stage") if isinstance(body, dict) else None
    try:
        run = await retry_failed_stage(run_id, stage)
    except ValueError:
        raise HTTPException(404, "Run not found") from None
    except PermissionError as exc:
        raise HTTPException(409, str(exc)) from exc
    return _run_out(run)


@router.post("/api/workflow/{run_id}/resume", response_model=WorkflowRunOut)
async def resume(request: Request, run_id: str) -> WorkflowRunOut:
    run = owned_run(request, run_id)
    if run.status != "interrupted":
        raise HTTPException(409, "Resume is available when a run was interrupted and can continue from saved work.")
    return await retry(request, run_id, {"stage": None})


@router.post("/api/workflow/{run_id}/cancel")
def cancel(request: Request, run_id: str) -> dict:
    owned_run(request, run_id)
    run = request_cancel(run_id)
    if not run:
        raise HTTPException(404, "Run not found")
    return {
        "run_id": run.id,
        "status": run.status,
        "phase": run.phase,
        "cancel_requested": True,
        "cancellation_state": _cancellation_state(run),
        "current_operation": run.current_operation or "",
        "latest_diagnostic": run.latest_diagnostic or "",
    }


@router.get("/api/agents/stats")
def agents_stats() -> dict:
    return agent_execution_stats()


@router.get("/api/workflow/{run_id}/artifact")
def artifact(request: Request, run_id: str):
    from fastapi.responses import FileResponse

    from app.memory.episodic import episodic_memory
    from app.services.workspace import workspace_service

    run = owned_run(request, run_id)
    evals = episodic_memory.evaluations_for_run(run_id)
    latest = evals[-1] if evals else None
    success = bool((run.final_output or {}).get("success"))
    if run.status != "completed" or latest is None or latest.status != "PASS" or not success:
        raise HTTPException(409, "Archive is available only after a successful evaluation and healthy preview")
    if not workspace_service.has_source_files(run.project_id):
        raise HTTPException(404, "No generated files exist on disk")
    dest = workspace_service.project_dir(run.project_id).parent / f"{run.project_id}.zip"
    workspace_service.zip_project(run.project_id, dest)
    return FileResponse(dest, filename=f"project-{run.project_id}.zip", media_type="application/zip")


@router.get("/api/workflow/{run_id}/stream")
async def stream(request: Request, run_id: str):
    initial_run = owned_run(request, run_id)

    async def gen():
        q = await event_bus.subscribe(run_id)
        try:
            yield {
                "event": "ready",
                "data": json.dumps(
                    {
                        "run_id": run_id,
                        "status": initial_run.status,
                        "phase": getattr(initial_run, "phase", None),
                    },
                    default=str,
                ),
            }
            if initial_run.status in {"completed", "failed", "cancelled", "timed_out", "interrupted"}:
                return
            while True:
                if await request.is_disconnected():
                    break
                try:
                    item = await asyncio.wait_for(q.get(), timeout=5)
                    yield {"event": "workflow", "data": json.dumps(item, default=str)}
                    if item.get("event") in {"workflow.completed", "workflow_completed", "workflow.failed", "workflow_failed"}:
                        run = get_run(run_id)
                        if run and run.status in {"completed", "failed", "cancelled", "timed_out", "interrupted"}:
                            break
                except asyncio.TimeoutError:
                    yield {"event": "ping", "data": "{}"}
                    run = get_run(run_id)
                    if run and run.status in {"completed", "failed", "cancelled", "timed_out", "interrupted"}:
                        break
        finally:
            await event_bus.unsubscribe(run_id, q)

    return EventSourceResponse(gen())
