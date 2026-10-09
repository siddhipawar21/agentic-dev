from fastapi import APIRouter, Request

from app.auth.access import actor_id, owned_project
from app.memory.service import memory_service
from app.models.schemas import MemoryItemOut, MemorySearchRequest
from app.services.workflow import list_projects

router = APIRouter(tags=["memory"])


@router.get("/api/memory/{project_id}")
def get_memory(request: Request, project_id: str) -> dict:
    owned_project(request, project_id)
    return memory_service.project_memory_view(project_id)


@router.post("/api/memory/search", response_model=list[MemoryItemOut])
def search_memory(request: Request, body: MemorySearchRequest) -> list[MemoryItemOut]:
    project_id = body.project_id
    owner = actor_id(request)
    if project_id:
        owned_project(request, project_id)
    elif owner:
        owned = list_projects(owner)
        if not owned:
            return []
        project_id = owned[0].id
    items = memory_service.search_semantic_memory(
        body.query,
        project_id=project_id,
        session_id=body.session_id,
        agent=body.agent,
        memory_type=body.memory_type,
        n_results=body.n_results,
    )
    return [MemoryItemOut(**item) for item in items]
