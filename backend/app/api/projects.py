from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse

from app.models.db import utcnow
from app.models.schemas import ProjectCreate, ProjectOut
from app.services.workflow import create_project, get_project, list_projects
from app.services.workspace import workspace_service
from app.utils.paths import PathTraversalError

router = APIRouter(prefix="/api/projects", tags=["projects"])


def _out(p) -> ProjectOut:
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
    )


@router.post("", response_model=ProjectOut)
def post_project(body: ProjectCreate) -> ProjectOut:
    project = create_project(body.model_dump())
    return _out(project)


@router.get("", response_model=list[ProjectOut])
def get_projects() -> list[ProjectOut]:
    return [_out(p) for p in list_projects()]


@router.get("/{project_id}", response_model=ProjectOut)
def get_one(project_id: str) -> ProjectOut:
    project = get_project(project_id)
    if not project:
        raise HTTPException(404, "Project not found")
    return _out(project)


@router.get("/{project_id}/files")
def list_files(project_id: str) -> dict:
    if not get_project(project_id):
        raise HTTPException(404, "Project not found")
    return {"files": workspace_service.list_tree(project_id)}


@router.get("/{project_id}/files/content")
def file_content(project_id: str, path: str) -> dict:
    if not get_project(project_id):
        raise HTTPException(404, "Project not found")
    try:
        content = workspace_service.read_file(project_id, path)
    except PathTraversalError:
        raise HTTPException(400, "Invalid path")
    except FileNotFoundError:
        raise HTTPException(404, "File not found")
    except ValueError as exc:
        raise HTTPException(400, str(exc))
    return {"path": path, "content": content}


@router.get("/{project_id}/download")
def download(project_id: str):
    if not get_project(project_id):
        raise HTTPException(404, "Project not found")
    if not workspace_service.has_source_files(project_id):
        raise HTTPException(404, "No generated files exist on disk for this project")
    dest = workspace_service.project_dir(project_id).parent / f"{project_id}.zip"
    workspace_service.zip_project(project_id, dest)
    return FileResponse(dest, filename=f"{project_id}.zip", media_type="application/zip")
