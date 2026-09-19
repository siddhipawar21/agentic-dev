"""LangGraph package. Orchestrator is imported lazily to avoid agent circular imports."""

from typing import Any

__all__ = ["orchestrator"]


def __getattr__(name: str) -> Any:
    if name == "orchestrator":
        from app.graph.orchestrator import orchestrator

        return orchestrator
    raise AttributeError(name)
