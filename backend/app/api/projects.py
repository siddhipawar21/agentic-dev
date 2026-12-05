from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse

from app.auth.access import actor_id, owned_project
from app.models.db import utcnow
from app.models.schemas import ContinueProjectRequest, ProjectCreate, ProjectOut, ProjectUpdate
from app.services.projects import (
    archive_project,
    compare_runs,
    continue_project,
    delete_project,
    duplicate_project,
    restore_project,
    update_project,
)
from app.services.workflow import create_project, list_projects, list_runs_for_project
from app.services.workspace import workspace_service
from app.utils.paths import PathTraversalError

router = APIRouter(prefix="/api/projects", tags=["projects"])


def _out(p) -> ProjectOut:
    runs = list_runs_for_project(p.id)
    latest = runs[0] if runs else None
    try:
        file_count = workspace_service.count_files(p.id)
    except Exception:
        file_count = 0
    return ProjectOut(
        id=p.id,
        name=p.name,
        description=p.description,
        requirements=p.requirements,
        technology_preferences=p.technology_preferences,
        repository=p.repository,
        evaluation_criteria=p.evaluation_criteria,
        max_iterations=p.max_iterations,
        created_at=p.created_at or utcnow(),
        updated_at=getattr(p, "updated_at", None),
        archived_at=getattr(p, "archived_at", None),
        pinned=bool(getattr(p, "pinned", False)),
        source_project_id=getattr(p, "source_project_id", "") or "",
        file_count=file_count,
        run_count=len(runs),
        latest_run_id=latest.id if latest else "",
        latest_run_status=latest.status if latest else "",
        latest_run_phase=getattr(latest, "phase", "") if latest else "",
    )


@router.post("", response_model=ProjectOut)
def post_project(request: Request, body: ProjectCreate) -> ProjectOut:
    payload = body.model_dump()
    payload["owner_id"] = actor_id(request) or ""
    project = create_project(payload)
    return _out(project)


@router.get("", response_model=list[ProjectOut])
def get_projects(request: Request) -> list[ProjectOut]:
    return [_out(p) for p in list_projects(actor_id(request))]


@router.get("/{project_id}", response_model=ProjectOut)
def get_one(request: Request, project_id: str) -> ProjectOut:
    return _out(owned_project(request, project_id))


@router.get("/{project_id}/files")
def list_files(request: Request, project_id: str) -> dict:
    owned_project(request, project_id)
    return {"files": workspace_service.list_tree(project_id)}


@router.get("/{project_id}/files/content")
def file_content(request: Request, project_id: str, path: str) -> dict:
    owned_project(request, project_id)
    try:
        content = workspace_service.read_file(project_id, path)
    except PathTraversalError:
        raise HTTPException(400, "Invalid path")
    except FileNotFoundError:
        raise HTTPException(404, "File not found")
    except ValueError as exc:
        raise HTTPException(400, str(exc))
    return {"path": path, "content": content}


@router.patch("/{project_id}", response_model=ProjectOut)
def patch_project(request: Request, project_id: str, body: ProjectUpdate) -> ProjectOut:
    owned_project(request, project_id)
    try:
        project = update_project(project_id, body.model_dump(exclude_unset=True))
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    return _out(project)


@router.post("/{project_id}/archive", response_model=ProjectOut)
def post_archive(request: Request, project_id: str) -> ProjectOut:
    owned_project(request, project_id)
    return _out(archive_project(project_id))


@router.post("/{project_id}/restore", response_model=ProjectOut)
def post_restore(request: Request, project_id: str) -> ProjectOut:
    owned_project(request, project_id)
    return _out(restore_project(project_id))


@router.post("/{project_id}/duplicate", response_model=ProjectOut)
def post_duplicate(request: Request, project_id: str) -> ProjectOut:
    owned_project(request, project_id)
    try:
        project = duplicate_project(project_id, actor_id(request) or "")
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    return _out(project)


@router.post("/{project_id}/continue")
async def post_continue(request: Request, project_id: str, body: ContinueProjectRequest):
    from app.api.workflow import _run_out

    owned_project(request, project_id)
    try:
        run = await continue_project(project_id, body.user_request, body.requirement_kind)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    except PermissionError as exc:
        raise HTTPException(409, str(exc)) from exc
    return _run_out(run)


@router.get("/{project_id}/compare")
def get_compare(request: Request, project_id: str, left: str, right: str) -> dict:
    owned_project(request, project_id)
    try:
        return compare_runs(project_id, left, right)
    except ValueError as exc:
        raise HTTPException(404, str(exc)) from exc


@router.delete("/{project_id}")
def remove_project(request: Request, project_id: str, confirm: str = "") -> dict:
    owned_project(request, project_id)
    if confirm != "delete":
        raise HTTPException(
            400,
            "Deletion requires confirm=delete. This permanently removes the project, its runs, and its generated files.",
        )
    try:
        delete_project(project_id)
    except PermissionError as exc:
        raise HTTPException(409, str(exc)) from exc
    return {"deleted": True, "project_id": project_id}


@router.get("/{project_id}/download")
def download(request: Request, project_id: str):
    owned_project(request, project_id)
    if not workspace_service.has_source_files(project_id):
        raise HTTPException(404, "No generated files exist on disk for this project")
    dest = workspace_service.project_dir(project_id).parent / f"{project_id}.zip"
    workspace_service.zip_project(project_id, dest)
    return FileResponse(dest, filename=f"{project_id}.zip", media_type="application/zip")
