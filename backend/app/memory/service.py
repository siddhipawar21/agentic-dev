from __future__ import annotations

from typing import Any

from app.config import get_settings
from app.memory.episodic import episodic_memory
from app.memory.semantic import semantic_memory
from app.utils.security import redact_sensitive


class MemoryService:
    """Dual-layer retrieval: SQLite episodic + ChromaDB semantic.

    Agents must use this service rather than touching database internals.
    """

    def __init__(self) -> None:
        self.episodic = episodic_memory
        self.semantic = semantic_memory

    def store_memory(self, content: str, **kwargs: Any) -> str:
        if get_settings().memory_storage_mode == "cloud":
            raise RuntimeError("Cloud memory mode is not enabled in this academic deployment.")
        return self.semantic.store_memory(redact_sensitive(content), **kwargs)

    def retrieve_memory(self, memory_id: str) -> dict[str, Any] | None:
        return semantic_memory.retrieve_memory(memory_id)

    def search_semantic_memory(self, query: str, **kwargs: Any) -> list[dict[str, Any]]:
        return semantic_memory.search_semantic_memory(query, **kwargs)

    def delete_memory(self, memory_id: str) -> bool:
        return semantic_memory.delete_memory(memory_id)

    def retrieve_for_agents(
        self,
        *,
        project_id: str,
        user_request: str,
        session_id: str = "",
    ) -> dict[str, Any]:
        errors: list[str] = []
        try:
            episodic = episodic_memory.recent_context(project_id, limit=15)
        except Exception as exc:  # noqa: BLE001
            episodic = []
            errors.append(f"episodic retrieval failed: {exc}")
        try:
            semantic = semantic_memory.search_semantic_memory(
                user_request or "software development plan architecture tests",
                project_id=project_id,
                n_results=6,
            )
        except Exception as exc:  # noqa: BLE001
            semantic = []
            errors.append(f"semantic retrieval failed: {exc}")
        semantic = [
            item
            for item in semantic
            if not isinstance(item, dict)
            or str((item.get("metadata") or {}).get("project_id") or project_id) == project_id
        ]
        return {
            "episodic": episodic,
            "semantic": semantic,
            "errors": [redact_sensitive(item) for item in errors],
        }

    def project_memory_view(self, project_id: str) -> dict[str, Any]:
        return {
            "episodic_events": [
                {
                    "id": e.id,
                    "agent": e.agent,
                    "event": e.event,
                    "status": e.status,
                    "timestamp": e.timestamp.isoformat(),
                    "iteration": e.iteration,
                    "payload": e.payload,
                    "session_id": e.session_id,
                    "run_id": e.run_id,
                }
                for e in episodic_memory.list_events(project_id=project_id, limit=100)
            ],
            "sessions": [
                {
                    "id": s.id,
                    "user_request": s.user_request,
                    "created_at": s.created_at.isoformat(),
                }
                for s in episodic_memory.sessions_for_project(project_id)
            ],
            "semantic": semantic_memory.list_by_project(project_id),
        }


memory_service = MemoryService()
EpisodicMemoryStore = episodic_memory
SemanticMemoryStore = semantic_memory
