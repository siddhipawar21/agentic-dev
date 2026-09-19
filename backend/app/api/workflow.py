import asyncio
import json

from fastapi import APIRouter, HTTPException
from sse_starlette.sse import EventSourceResponse

from app.models.db import utcnow
from app.models.schemas import AgentEventOut, PlanRequest, WorkflowRunOut, WorkflowRunRequest
from app.services.events import event_bus
from app.services.workflow import (
    get_project,
    get_run,
    list_runs,
    list_runs_for_project,
    request_cancel,
    run_events,
    run_outputs,
    start_workflow,
)

router = APIRouter(tags=["workflow"])


def _run_out(r) -> WorkflowRunOut:
    return WorkflowRunOut(
        id=r.id,
        project_id=r.project_id,
        session_id=r.session_id,
        status=r.status,
        demo_mode=r.demo_mode,
        demo_scenario=getattr(r, "demo_scenario", "") or "",
        iteration_count=r.iteration_count,
        max_iterations=r.max_iterations,
        error_message=r.error_message or "",
        final_output=r.final_output,
        started_at=r.started_at,
        completed_at=r.completed_at,
        created_at=r.created_at or utcnow(),
    )


@router.post("/api/workflow/plan")
def post_plan(body: PlanRequest) -> dict:
    from app.agents.planner import PlannerAgent
    from app.graph.scenarios import normalize_scenario
    from app.config import get_settings

    project = get_project(body.project_id)
    if not project:
        raise HTTPException(404, "Project not found")
    scenario = normalize_scenario(body.demo_scenario)
    request = (body.user_request or project.requirements or project.description or project.name).strip()
    plan = PlannerAgent().run(
        {
            "user_request": request,
            "project_id": project.id,
            "session_id": "",
            "requirements": project.requirements,
            "technology_preferences": project.technology_preferences,
            "evaluation_criteria": project.evaluation_criteria,
            "demo_scenario": scenario,
        }
    )
    return {
        "plan": plan,
        "demo_mode": get_settings().effective_demo_mode or bool(scenario),
        "demo_scenario": scenario,
        "identity": ["PLAN", "EXECUTE", "VERIFY", "IMPROVE", "PREVIEW"],
    }


@router.get("/api/projects/{project_id}/runs", response_model=list[WorkflowRunOut])
def project_runs(project_id: str) -> list[WorkflowRunOut]:
    if not get_project(project_id):
        raise HTTPException(404, "Project not found")
    return [_run_out(r) for r in list_runs_for_project(project_id)]


@router.post("/api/workflow/run", response_model=WorkflowRunOut)
async def post_run(body: WorkflowRunRequest) -> WorkflowRunOut:
    project = get_project(body.project_id)
    if not project:
        raise HTTPException(404, "Project not found")
    run = await start_workflow(project, body.user_request, body.max_iterations, body.demo_scenario)
    return _run_out(run)


@router.get("/api/workflow", response_model=list[WorkflowRunOut])
def get_runs() -> list[WorkflowRunOut]:
    return [_run_out(r) for r in list_runs()]


@router.get("/api/workflow/{run_id}", response_model=WorkflowRunOut)
def get_one_run(run_id: str) -> WorkflowRunOut:
    run = get_run(run_id)
    if not run:
        raise HTTPException(404, "Run not found")
    return _run_out(run)


@router.get("/api/workflow/{run_id}/status")
def get_status(run_id: str) -> dict:
    run = get_run(run_id)
    if not run:
        raise HTTPException(404, "Run not found")
    return {
        "run_id": run.id,
        "status": run.status,
        "iteration_count": run.iteration_count,
        "max_iterations": run.max_iterations,
        "demo_mode": run.demo_mode,
        "demo_scenario": getattr(run, "demo_scenario", "") or "",
        "error_message": run.error_message,
    }


@router.get("/api/workflow/{run_id}/events", response_model=list[AgentEventOut])
def get_events(run_id: str, limit: int = 200, offset: int = 0) -> list[AgentEventOut]:
    if not get_run(run_id):
        raise HTTPException(404, "Run not found")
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
def get_outputs(run_id: str) -> dict:
    if not get_run(run_id):
        raise HTTPException(404, "Run not found")
    return {
        "outputs": [
            {"agent": o.agent, "iteration": o.iteration, "output": o.output, "created_at": o.created_at.isoformat()}
            for o in run_outputs(run_id)
        ]
    }


@router.post("/api/workflow/{run_id}/cancel")
def cancel(run_id: str) -> dict:
    run = request_cancel(run_id)
    if not run:
        raise HTTPException(404, "Run not found")
    return {"run_id": run.id, "status": run.status, "cancel_requested": True}


@router.get("/api/workflow/{run_id}/artifact")
def artifact(run_id: str):
    from fastapi.responses import FileResponse

    from app.memory.episodic import episodic_memory
    from app.services.workspace import workspace_service

    run = get_run(run_id)
    if not run:
        raise HTTPException(404, "Run not found")
    evals = episodic_memory.evaluations_for_run(run_id)
    latest = evals[-1] if evals else None
    if run.status != "completed" or latest is None or latest.status != "PASS":
        raise HTTPException(409, "Archive is available only after a successful evaluation")
    if not workspace_service.has_source_files(run.project_id):
        raise HTTPException(404, "No generated files exist on disk")
    dest = workspace_service.project_dir(run.project_id).parent / f"{run.project_id}.zip"
    workspace_service.zip_project(run.project_id, dest)
    return FileResponse(dest, filename=f"project-{run.project_id}.zip", media_type="application/zip")


@router.get("/api/workflow/{run_id}/stream")
async def stream(run_id: str):
    if not get_run(run_id):
        raise HTTPException(404, "Run not found")

    async def gen():
        q = await event_bus.subscribe(run_id)
        try:
            while True:
                try:
                    item = await asyncio.wait_for(q.get(), timeout=15)
                    yield {"event": "workflow", "data": json.dumps(item, default=str)}
                    if item.get("event") in {"workflow_completed", "workflow_failed"}:
                        break
                except asyncio.TimeoutError:
                    yield {"event": "ping", "data": "{}"}
                    run = get_run(run_id)
                    if run and run.status in {"completed", "failed", "cancelled"}:
                        break
        finally:
            await event_bus.unsubscribe(run_id, q)

    return EventSourceResponse(gen())
