from fastapi import APIRouter, HTTPException

from app.memory.service import memory_service
from app.models.schemas import MemoryItemOut, MemorySearchRequest
from app.services.workflow import get_project

router = APIRouter(tags=["memory"])


@router.get("/api/memory/{project_id}")
def get_memory(project_id: str) -> dict:
    if not get_project(project_id):
        raise HTTPException(404, "Project not found")
    return memory_service.project_memory_view(project_id)


@router.post("/api/memory/search", response_model=list[MemoryItemOut])
def search_memory(body: MemorySearchRequest) -> list[MemoryItemOut]:
    items = memory_service.search_semantic_memory(
        body.query,
        project_id=body.project_id,
        session_id=body.session_id,
        agent=body.agent,
        memory_type=body.memory_type,
        n_results=body.n_results,
    )
    return [MemoryItemOut(**item) for item in items]
