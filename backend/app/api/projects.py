from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse

from app.auth.access import actor_id, owned_project
from app.models.db import utcnow
from app.models.schemas import ProjectCreate, ProjectOut
from app.services.workflow import create_project, list_projects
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


@router.post("/demo/student-api", response_model=ProjectOut)
def demo_student_api(request: Request) -> ProjectOut:
    project = create_project(
        {
            "owner_id": actor_id(request) or "",
            "name": "Student Management API",
            "description": "Built-in demonstration: CRUD students with validation, tests, and a live FastAPI preview.",
            "requirements": "Create, list, get, update, and delete students with input validation, pytest, and README.",
            "technology_preferences": "Python, FastAPI, pytest",
            "evaluation_criteria": "Tests must execute and pass. README required. API must serve /students.",
            "max_iterations": 3,
            "user_request": (
                "Build a Student Management REST API with create, list, get, update, and delete student endpoints, "
                "input validation, pytest coverage, and a README."
            ),
        }
    )
    return _out(project)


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


@router.get("/{project_id}/download")
def download(request: Request, project_id: str):
    owned_project(request, project_id)
    if not workspace_service.has_source_files(project_id):
        raise HTTPException(404, "No generated files exist on disk for this project")
    dest = workspace_service.project_dir(project_id).parent / f"{project_id}.zip"
    workspace_service.zip_project(project_id, dest)
    return FileResponse(dest, filename=f"{project_id}.zip", media_type="application/zip")
