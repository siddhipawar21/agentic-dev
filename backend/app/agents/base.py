from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any

from app.memory.service import MemoryService, memory_service


class BaseAgent(ABC):
    name: str = "agent"

    def __init__(self, memory: MemoryService | None = None) -> None:
        self.memory = memory or memory_service

    def relevant_memory(self, project_id: str, query: str, session_id: str = "") -> dict[str, Any]:
        return self.memory.retrieve_for_agents(
            project_id=project_id,
            user_request=query,
            session_id=session_id,
        )

    @abstractmethod
    def run(self, context: dict[str, Any]) -> dict[str, Any]:
        raise NotImplementedError
