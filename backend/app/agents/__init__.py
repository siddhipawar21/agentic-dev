"""Lazy exports.

Importing one agent module must not import the others. The package previously
loaded the coder, and through it Chroma, while a caller only needed the LLM client.
"""

from __future__ import annotations

__all__ = ["PlannerAgent", "CoderAgent", "TesterAgent", "ReviewerAgent"]


def __getattr__(name: str):
    if name == "PlannerAgent":
        from app.agents.planner import PlannerAgent

        return PlannerAgent
    if name == "CoderAgent":
        from app.agents.coder import CoderAgent

        return CoderAgent
    if name == "TesterAgent":
        from app.agents.tester import TesterAgent

        return TesterAgent
    if name == "ReviewerAgent":
        from app.agents.reviewer import ReviewerAgent

        return ReviewerAgent
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
